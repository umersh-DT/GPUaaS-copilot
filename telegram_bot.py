"""Private Telegram Bot v2 for GPU Sales Copilot (Deal-Desk Partner on Mobile)."""
from __future__ import annotations

import asyncio
import html
import io
import logging
import re
from datetime import datetime
from pathlib import Path
from docx import Document
from pypdf import PdfReader
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from core.agent import (
    PURCHASE_INTAKE_FORM,
    RENTAL_INTAKE_FORM,
    analyze_and_draft_reply,
    chat_with_assistant,
    generate_master_report,
    generate_weekly_linkedin_posts,
    ingest_whatsapp_update,
    review_document,
    sync_webmail_to_tracker,
)
from core.config import load_config
from core.excel_tracker import export_to_excel
from core.db import (
    find_deals,
    get_missing_fields,
    get_sync_line_count,
    init_db,
    list_deals,
    list_emails,
    list_timeline_notes,
    log_interaction,
    save_linkedin_posts,
    set_sync_line_count,
)
from core.mail_client import fetch_imap_emails

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("gpu-sales-telegram")

USER_CHAT_HISTORY: dict[int, list[dict[str, str]]] = {}


def _is_authorized(user_id: int) -> bool:
    cfg = load_config()
    if not cfg.telegram_allowed_user_ids:
        return True
    return user_id in cfg.telegram_allowed_user_ids


async def _reject_if_unauthorized(update: Update) -> bool:
    user = update.effective_user
    if not user:
        return True
    if not _is_authorized(user.id):
        logger.warning("Blocked unauthorized Telegram user_id=%s", user.id)
        if update.message:
            await update.message.reply_text("⛔ Unauthorized. This is a private personal assistant.")
        return True
    return False


def _md_to_telegram_html(text: str) -> str:
    """Convert common Markdown (**bold**, `code`, ### headers, - bullets) into clean Telegram HTML."""
    escaped = html.escape(text)
    # Remove markdown horizontal rules
    escaped = re.sub(r"^\s*---+\s*$", "", escaped, flags=re.MULTILINE)
    # Convert ### Heading -> bold line
    escaped = re.sub(r"^#{1,6}\s+(.+)$", r"<b>\1</b>", escaped, flags=re.MULTILINE)
    # Convert **bold** -> <b>bold</b>
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    # Convert *italic* -> <i>italic</i> (not matching leading bullets)
    escaped = re.sub(r"(?<!\w)\*([^\*\n]+?)\*(?!\w)", r"<i>\1</i>", escaped)
    # Convert `inline code` -> <code>inline code</code>
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    # Convert leading "- " or "* " bullets to clean "• "
    escaped = re.sub(r"^(\s*)[-*]\s+", r"\1• ", escaped, flags=re.MULTILINE)
    # Collapse excessive blank lines
    escaped = re.sub(r"\n{3,}", "\n\n", escaped)
    return escaped.strip()


async def _send_long(update: Update, text: str, raw: bool = False) -> None:
    """Send clean formatted Telegram HTML (or raw plain text for copy-ready drafts)."""
    if not update.message or not text:
        return
    chunk_size = 3800
    for i in range(0, len(text), chunk_size):
        chunk = text[i : i + chunk_size]
        if raw:
            await update.message.reply_text(chunk)
            continue
        formatted = _md_to_telegram_html(chunk)
        try:
            await update.message.reply_text(formatted, parse_mode=ParseMode.HTML)
        except Exception:
            # Safe fallback: strip raw markdown markers if HTML parsing ever fails
            clean_plain = chunk.replace("**", "").replace("`", "")
            await update.message.reply_text(clean_plain)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    cfg = load_config()
    uid = update.effective_user.id if update.effective_user else "unknown"
    msg = (
        f"⚡ GPU Deal-Desk Copilot Ready ({cfg.user_name} / {cfg.company_name})\n"
        f"Your Telegram User ID: {uid}\n\n"
        "Chat with me naturally anytime (I'll answer ONLY what you ask), or use quick commands:\n"
        "/gaps [name] — See ONLY missing info per client (e.g. /gaps sahal)\n"
        "/log <update> — 2-sec quick update from WhatsApp/calls\n"
        "/syncmail — Pull latest hive-hash emails & auto-update Excel tracker\n"
        "/client <name> — Full dossier (e.g. /client sebastian)\n"
        "/report — Compact Deal-Desk Status Report\n"
        "/intake rental | purchase — Copy-ready Vetting Form\n"
        "/reply wa <msg> — Tactical check + copy-ready reply\n"
        "/emails — Latest hive-hash emails\n"
        "/posts [topic] — 3 LinkedIn posts\n"
        "/clear — Reset chat memory\n\n"
        "📲 Tip: Forward a WhatsApp exported .txt group chat to auto-sync new updates, or forward a .pdf/.docx NDA for instant risk review!"
    )
    await _send_long(update, msg)


async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    await update.message.reply_text("📊 Compiling Executive Deal-Desk Status Report...")
    cfg = load_config()
    try:
        report = await asyncio.to_thread(generate_master_report, cfg)
        await _send_long(update, report)
    except Exception as exc:
        await update.message.reply_text(f"❌ Error: {exc}")


async def cmd_client(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    query = " ".join(context.args).strip() if context.args else ""
    if not query:
        await update.message.reply_text("Usage: /client <name or company>\nExample: /client sebastian")
        return

    matches = find_deals(query)
    if not matches:
        await update.message.reply_text(f"No dossier found matching '{query}'. Try /deals to see all.")
        return

    blocks: list[str] = []
    for d in matches[:3]:
        notes = list_timeline_notes(int(d["id"]), limit=4)
        notes_str = "\n".join(f"  • [{n['created_at']}] {n['note']}" for n in notes) or "  (no timeline notes yet)"
        blocks.append(
            f"📌 {d['contact_name']} ({d['company'] or '-'}) — {d['side'].upper()}\n"
            f"Vetting: {d.get('vetting_status', '-')}\n"
            f"NDA: {d.get('nda_status', '-')} | Stage: {d['stage']}\n"
            f"GPU: {d['gpu_model'] or '-'} x {d['quantity'] or '-'}\n"
            f"Price: {d['price_info'] or '-'} | Comm: {d.get('commission_pct') or '-'}\n"
            f"Region: {d['region'] or '-'} | Timeline: {d['timeline'] or '-'}\n"
            f"⚠️ Blockers: {d.get('blockers') or 'None'}\n"
            f"➡️ Next Action: {d.get('next_action') or '-'}\n"
            f"Summary: {d['summary'] or '-'}\n"
            f"Recent Timeline:\n{notes_str}"
        )
    await _send_long(update, "\n\n---\n\n".join(blocks))


async def cmd_intake(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    kind = (context.args[0].lower() if context.args else "").strip()
    if kind in ("rental", "gpuaas", "rent"):
        await _send_long(update, RENTAL_INTAKE_FORM, raw=True)
    elif kind in ("purchase", "hardware", "buy", "hw"):
        await _send_long(update, PURCHASE_INTAKE_FORM, raw=True)
    else:
        await update.message.reply_text(
            "Choose which standard vetting intake form to copy:\n"
            "/intake rental — GPU Rental (GPUaaS) Intake Form\n"
            "/intake purchase — GPU Hardware Purchase Intake Form"
        )


async def cmd_gaps(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List ONLY missing info fields for one client or across all active clients."""
    if await _reject_if_unauthorized(update):
        return
    query = " ".join(context.args).strip() if context.args else ""
    deals = find_deals(query) if query else list_deals()
    if not deals:
        await update.message.reply_text(f"No dossier found matching '{query}'." if query else "No dossiers logged yet.")
        return

    lines: list[str] = ["🔍 **Missing Info (Gap Radar):**"]
    for d in deals:
        gaps = get_missing_fields(d)
        if not gaps:
            lines.append(f"• **{d['contact_name']}** ({d['company'] or '-'}): ✅ Complete")
        else:
            lines.append(f"• **{d['contact_name']}** ({d['company'] or '-'}): {', '.join(gaps)}")
    await _send_long(update, "\n".join(lines))


async def cmd_log(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """2-second quick update from WhatsApp/calls directly into Living Client Dossiers."""
    if await _reject_if_unauthorized(update):
        return
    raw_args = (update.message.text or "").split(maxsplit=1)
    if len(raw_args) < 2 or not raw_args[1].strip():
        await update.message.reply_text(
            "Usage: /log <paste WhatsApp update or quick note>\n"
            "Example: /log Pete said Dallas 32x B300 is sold out, WA 64x still open at 20% deposit"
        )
        return

    note_text = raw_args[1].strip()
    await update.message.reply_text("⚡ Updating dossiers...")
    cfg = load_config()
    try:
        res = await asyncio.to_thread(ingest_whatsapp_update, cfg, note_text, "Telegram /log")
        try:
            await asyncio.to_thread(export_to_excel)
        except PermissionError:
            pass
        lines = [f"✅ **Updated ({len(res['applied'])} dossier(s)) & synced Excel:**", res["short_summary"]]
        for item in res["applied"]:
            if item["remaining_gaps"]:
                lines.append(f"• Still missing for **{item['contact_name']}**: {', '.join(item['remaining_gaps'][:4])}")
        await _send_long(update, "\n".join(lines))
    except Exception as exc:
        await update.message.reply_text(f"❌ Error: {exc}")


async def cmd_syncmail(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pull latest hive-hash emails, add/update clients, and refresh Excel."""
    if await _reject_if_unauthorized(update):
        return
    await update.message.reply_text("📧 Syncing umer@hive-hash.com & updating Excel tracker...")
    cfg = load_config()
    try:
        res = await asyncio.to_thread(sync_webmail_to_tracker, cfg, 20, False)
        if not res["ok"]:
            await update.message.reply_text(f"❌ {res['error']}")
            return
        msg = (
            f"✅ **Webmail Sync Done** ({res['new_emails']} new email(s), {len(res['applied'])} client(s) updated & Excel refreshed):\n"
            f"{res['short_summary']}"
        )
        await _send_long(update, msg)
    except Exception as exc:
        await update.message.reply_text(f"❌ Error: {exc}")


async def cmd_deals(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    deals = list_deals()
    if not deals:
        await update.message.reply_text("No dossiers logged yet.")
        return

    up = [d for d in deals if d["side"] == "upstream"]
    down = [d for d in deals if d["side"] == "downstream"]

    lines = ["🔵 UPSTREAM PARTNERS:"]
    for d in up:
        lines.append(f"• {d['contact_name']} ({d['company'] or '-'}) — {d['gpu_model']} | {d['price_info']}")

    lines.append("\n🟢 DOWNSTREAM BUYERS & BROKERS:")
    for d in down:
        lines.append(
            f"• {d['contact_name']} ({d['company'] or '-'}) | Vetting: {d.get('vetting_status', '-')} | "
            f"NDA: {d.get('nda_status', '-')} | {d['gpu_model']}"
        )

    await _send_long(update, "\n".join(lines))


async def cmd_emails(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    cfg = load_config()
    await update.message.reply_text("🔄 Checking hive-hash webmail...")

    fetched, err = await asyncio.to_thread(fetch_imap_emails, cfg, 5)
    emails = fetched if fetched else list_emails(limit=5)

    lines: list[str] = []
    if err:
        lines.append(f"ℹ️ {err}\nShowing cached emails:\n")

    if not emails:
        lines.append("No emails found yet.")
    else:
        for idx, e in enumerate(emails[:5], start=1):
            lines.append(
                f"{idx}. {e['subject']}\n"
                f"   From: {e['sender']}\n"
                f"   Date: {e['date_str']}\n"
                f"   Snippet: {e['body'][:180].replace(chr(10), ' ')}...\n"
            )
    await _send_long(update, "\n".join(lines))


async def cmd_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    raw_args = (update.message.text or "").split(maxsplit=2)
    if len(raw_args) < 3:
        await update.message.reply_text(
            "Usage:\n/reply wa <paste WhatsApp msg>\n"
            "/reply li <paste LinkedIn msg>\n"
            "/reply email <paste email>"
        )
        return

    ch_map = {"wa": "whatsapp", "whatsapp": "whatsapp", "li": "linkedin", "linkedin": "linkedin", "email": "email"}
    channel = ch_map.get(raw_args[1].lower(), "whatsapp")
    client_msg = raw_args[2].strip()

    await update.message.reply_text(f"✨ Running Deal-Desk check on {channel} message...")
    cfg = load_config()
    try:
        res = await asyncio.to_thread(
            analyze_and_draft_reply,
            cfg,
            channel,
            "",
            "",
            client_msg,
            "auto",
            "",
            channel == "whatsapp",
        )
        log_interaction(
            channel=channel,
            sender=res.get("contact_name", ""),
            side=res.get("side", "unknown"),
            original_message=client_msg,
            analysis=res,
            draft_reply=res.get("draft_reply", ""),
        )

        action = str(res.get("tactical_action", "REPLY_NOW")).upper()
        action_icon = (
            "🚫 VETTING GATE" if action == "VETTING_GATE"
            else "⏸️ WAIT / CHECK UPSTREAM FIRST" if action == "WAIT_CHECK_UPSTREAM"
            else "⚠️ NDA / RISK GATE" if action == "NDA_RISK_GATE"
            else "✅ REPLY NOW"
        )
        brief = (
            f"{action_icon}\n{res.get('tactical_reason', '')}\n\n"
            f"📌 Side: {str(res.get('side', 'other')).upper()} | Vetting: {res.get('vetting_status', '-')} | NDA: {res.get('nda_status', '-')}\n"
            f"📝 Summary: {res.get('summary', '')}\n"
            f"💰 Math: {res.get('commercial_math', '-')}\n"
            f"🛡️ Risk: {res.get('risk_radar', '-')}"
        )
        await _send_long(update, brief)

        if (res.get("upstream_check_draft") or "").strip():
            await update.message.reply_text("🔵 Message to send Upstream (Pete/Muji) FIRST:")
            await _send_long(update, res["upstream_check_draft"], raw=True)

        bite_sized = [m.strip() for m in (res.get("bite_sized_messages") or []) if str(m).strip()]
        if channel == "whatsapp" and len(bite_sized) > 1:
            await update.message.reply_text("👇 Copy-ready bite-sized WhatsApp messages:")
            for msg in bite_sized:
                await _send_long(update, msg, raw=True)
        else:
            await update.message.reply_text("👇 Copy-ready reply:")
            await _send_long(update, res.get("draft_reply", "(No draft generated)"), raw=True)
    except Exception as exc:
        await update.message.reply_text(f"❌ Error: {exc}")


async def cmd_posts(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    topic = " ".join(context.args).strip() if context.args else ""
    await update.message.reply_text("🚀 Generating 3 LinkedIn lead-gen posts...")
    cfg = load_config()
    try:
        posts = await asyncio.to_thread(generate_weekly_linkedin_posts, cfg, 3, topic)
        week_label = datetime.now().strftime("Week of %Y-%m-%d")
        save_linkedin_posts(week_label, posts)
        await update.message.reply_text(f"✅ Generated {len(posts)} posts (each sent separately for easy copy):")
        for idx, p in enumerate(posts, start=1):
            await _send_long(update, f"**Post {idx}: {p['angle']}**")
            await _send_long(update, p["content"], raw=True)
    except Exception as exc:
        await update.message.reply_text(f"❌ Error: {exc}")


async def cmd_clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    if update.effective_user:
        USER_CHAT_HISTORY.pop(update.effective_user.id, None)
    await update.message.reply_text("🧹 Chat memory cleared.")


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Allow Umer to forward any .pdf or .docx NDA/Quote directly to Telegram for instant risk review."""
    if await _reject_if_unauthorized(update):
        return
    if not update.message or not update.message.document:
        return

    doc = update.message.document
    filename = doc.file_name or "uploaded_doc"
    ext = Path(filename).suffix.lower()
    if ext not in (".pdf", ".docx", ".txt"):
        await update.message.reply_text("📄 Please send a .pdf, .docx, or .txt document for NDA/Quote review.")
        return

    await update.message.reply_text(f"🔍 Reviewing `{filename}` against your Deal-Desk Playbook & NCNDA rules...")
    try:
        tg_file = await context.bot.get_file(doc.file_id)
        raw_bytes = bytes(await tg_file.download_as_bytearray())

        if ext == ".pdf":
            reader = PdfReader(io.BytesIO(raw_bytes))
            text = "\n\n".join(page.extract_text() or "" for page in reader.pages).strip()
        elif ext == ".docx":
            d = Document(io.BytesIO(raw_bytes))
            lines = [p.text.strip() for p in d.paragraphs if p.text.strip()]
            for table in d.tables:
                for row in table.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    if any(cells):
                        lines.append(" | ".join(cells))
            text = "\n".join(lines).strip()
        else:
            text = raw_bytes.decode("utf-8", errors="replace").strip()

        if not text:
            await update.message.reply_text("⚠️ Could not extract text (might be a scanned image PDF).")
            return

        cfg = load_config()
        # If it's a .txt file (WhatsApp exported group chat), run incremental WhatsApp sync!
        if ext == ".txt":
            all_lines = text.splitlines()
            source_key = f"wa_export:{filename.lower()}"
            prev_count = get_sync_line_count(source_key)
            new_lines = all_lines[prev_count:] if prev_count < len(all_lines) else all_lines[-60:]
            if not new_lines:
                await update.message.reply_text("✅ Already synced — no new lines since last export.")
                return
            chunk_text = "\n".join(new_lines[-250:])
            res = await asyncio.to_thread(ingest_whatsapp_update, cfg, chunk_text, f"WA Export: {filename}")
            set_sync_line_count(source_key, len(all_lines))
            out_lines = [
                f"📲 **Synced {len(new_lines)} new line(s) from {filename}**",
                res["short_summary"],
            ]
            for item in res["applied"]:
                if item["remaining_gaps"]:
                    out_lines.append(f"• Missing for **{item['contact_name']}**: {', '.join(item['remaining_gaps'][:4])}")
            await _send_long(update, "\n".join(out_lines))
            return

        caption = update.message.caption or ""
        rev = await asyncio.to_thread(review_document, cfg, filename, text, caption)

        verdict = str(rev.get("verdict", "NEEDS_REDLINES")).upper()
        icon = "✅ SAFE TO SIGN" if verdict == "SAFE_TO_SIGN" else "🚫 HIGH RISK" if verdict == "HIGH_RISK" else "⚠️ NEEDS REDLINES"
        flags = "\n".join(f"• {f}" for f in (rev.get("red_flags") or [])) or "• None"
        changes = "\n".join(f"• {c}" for c in (rev.get("recommended_changes") or [])) or "• None"

        summary_msg = (
            f"{icon} — {rev.get('doc_category', '')}\n"
            f"{rev.get('verdict_summary', '')}\n\n"
            f"🏢 Entity Check: {rev.get('entity_check', '-')}\n\n"
            f"🚩 Red Flags:\n{flags}\n\n"
            f"✏️ Recommended Changes:\n{changes}\n\n"
            "👇 Copy-ready reply sent next:"
        )
        await _send_long(update, summary_msg)
        if rev.get("reply_draft"):
            await _send_long(update, rev["reply_draft"], raw=True)
    except Exception as exc:
        await update.message.reply_text(f"❌ Error reviewing document: {exc}")


async def handle_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    if not update.message or not update.message.text or not update.effective_user:
        return

    uid = update.effective_user.id
    user_text = update.message.text.strip()
    history = USER_CHAT_HISTORY.setdefault(uid, [])

    cfg = load_config()
    try:
        reply = await asyncio.to_thread(chat_with_assistant, cfg, user_text, history)
        history.append({"role": "user", "content": user_text})
        history.append({"role": "assistant", "content": reply})
        USER_CHAT_HISTORY[uid] = history[-10:]
        await _send_long(update, reply)
    except Exception as exc:
        await update.message.reply_text(f"❌ Error: {exc}")


def main() -> None:
    init_db()
    cfg = load_config()
    if not cfg.telegram_bot_token:
        print("\n[!] TELEGRAM_BOT_TOKEN is not set yet. Add it in Settings or .env.\n")
        return

    print("🤖 GPU Deal-Desk Copilot Telegram Bot v2 is running (Press Ctrl+C to stop)...")
    app = Application.builder().token(cfg.telegram_bot_token).build()
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("gaps", cmd_gaps))
    app.add_handler(CommandHandler("log", cmd_log))
    app.add_handler(CommandHandler("syncmail", cmd_syncmail))
    app.add_handler(CommandHandler("report", cmd_report))
    app.add_handler(CommandHandler("client", cmd_client))
    app.add_handler(CommandHandler("intake", cmd_intake))
    app.add_handler(CommandHandler("deals", cmd_deals))
    app.add_handler(CommandHandler("emails", cmd_emails))
    app.add_handler(CommandHandler("reply", cmd_reply))
    app.add_handler(CommandHandler("posts", cmd_posts))
    app.add_handler(CommandHandler("clear", cmd_clear))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_chat))

    app.run_polling(allowed_updates=Update.ALL_TYPES, bootstrap_retries=-1)


if __name__ == "__main__":
    main()
