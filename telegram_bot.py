"""Private Telegram Bot for GPU Sales Copilot (Free long-polling via @BotFather)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from core.agent import (
    analyze_and_draft_reply,
    chat_with_assistant,
    generate_weekly_linkedin_posts,
)
from core.config import load_config
from core.db import (
    init_db,
    list_deals,
    list_emails,
    log_interaction,
    save_linkedin_posts,
)
from core.mail_client import fetch_imap_emails

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("gpu-sales-telegram")

# In-memory recent chat history per user_id
USER_CHAT_HISTORY: dict[int, list[dict[str, str]]] = {}


def _is_authorized(user_id: int) -> bool:
    cfg = load_config()
    if not cfg.telegram_allowed_user_ids:
        # Allow during initial setup so user can see their ID via /start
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


async def _send_long(update: Update, text: str) -> None:
    """Split messages cleanly under Telegram's 4096-char limit."""
    if not update.message:
        return
    chunk_size = 3900
    for i in range(0, len(text), chunk_size):
        await update.message.reply_text(text[i : i + chunk_size])


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    cfg = load_config()
    uid = update.effective_user.id if update.effective_user else "unknown"
    lock_note = (
        ""
        if cfg.telegram_allowed_user_ids
        else f"\n⚠️ Security tip: Add TELEGRAM_ALLOWED_USER_IDS={uid} to your .env so ONLY you can use this bot.\n"
    )
    msg = (
        f"⚡ GPU Sales Copilot Ready ({cfg.user_name} / {cfg.company_name})\n"
        f"Your Telegram User ID: {uid}\n"
        f"{lock_note}\n"
        "You can chat with me naturally anytime, e.g.:\n"
        "• \"What's the current status of Alex's deal?\"\n"
        "• \"What's our rate for 8x H200 SXM?\"\n"
        "• \"Write a short WhatsApp follow-up to Marcus about the NDA\"\n\n"
        "Quick Commands:\n"
        "/deals — View active Upstream & Downstream deals\n"
        "/emails — Sync & view recent hive-hash emails\n"
        "/reply <wa|li|email> <message> — Analyze client msg & get copy-ready reply\n"
        "/posts [topic] — Generate 3 LinkedIn lead-gen posts\n"
        "/clear — Reset chat memory"
    )
    await _send_long(update, msg)


async def cmd_deals(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    deals = list_deals()
    if not deals:
        await update.message.reply_text("No deals logged yet.")
        return

    up = [d for d in deals if d["side"] == "upstream"]
    down = [d for d in deals if d["side"] == "downstream"]

    lines = ["🔵 UPSTREAM (Suppliers):"]
    if not up:
        lines.append("  (none)")
    for d in up:
        lines.append(
            f"• [{d['stage']}] {d['contact_name']} ({d['company'] or '-'}) — "
            f"{d['gpu_model']} x {d['quantity']} | {d['price_info']} | {d['region']}"
        )

    lines.append("\n🟢 DOWNSTREAM (Buyers):")
    if not down:
        lines.append("  (none)")
    for d in down:
        lines.append(
            f"• [{d['stage']}] {d['contact_name']} ({d['company'] or '-'}) — "
            f"{d['gpu_model']} x {d['quantity']} | {d['price_info']} | {d['region']}"
        )

    await _send_long(update, "\n".join(lines))


async def cmd_emails(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    cfg = load_config()
    await update.message.reply_text("🔄 Checking webmail...")

    fetched, err = await asyncio.to_thread(fetch_imap_emails, cfg, 5)
    emails = fetched if fetched else list_emails(limit=5)

    lines: list[str] = []
    if err:
        lines.append(f"ℹ️ {err}\nShowing cached/demo emails instead:\n")

    if not emails:
        lines.append("No emails found yet.")
    else:
        for idx, e in enumerate(emails[:5], start=1):
            tag = "[DEMO] " if e.get("is_demo") else ""
            lines.append(
                f"{idx}. {tag}{e['subject']}\n"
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
            "Usage:\n/reply wa <paste client's WhatsApp message>\n"
            "/reply li <paste client's LinkedIn message>\n"
            "/reply email <paste client's email>"
        )
        return

    ch_map = {"wa": "whatsapp", "whatsapp": "whatsapp", "li": "linkedin", "linkedin": "linkedin", "email": "email"}
    channel = ch_map.get(raw_args[1].lower(), "whatsapp")
    client_msg = raw_args[2].strip()

    await update.message.reply_text(f"✨ Analyzing {channel} message & drafting human reply...")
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
        )
        log_interaction(
            channel=channel,
            sender=res.get("contact_name", ""),
            side=res.get("side", "unknown"),
            original_message=client_msg,
            analysis=res,
            draft_reply=res.get("draft_reply", ""),
        )
        brief = (
            f"📌 Side: {str(res.get('side', 'other')).upper()} | {res.get('deal_type', '')} | Stage: {res.get('suggested_stage', '')}\n"
            f"📝 Summary: {res.get('summary', '')}\n"
            f"📋 SOP Next Step: {res.get('sop_guidance', '')}\n"
            f"🔗 Match Context: {res.get('matching_context', 'None')}\n\n"
            "👇 Copy-ready reply sent in the next message:"
        )
        await _send_long(update, brief)
        # Send draft alone in its own message so user can long-press & copy cleanly on mobile!
        await _send_long(update, res.get("draft_reply", "(No draft generated)"))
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
        await update.message.reply_text(f"✅ Generated {len(posts)} posts (saved to dashboard too). Each post is sent separately below for easy copying:")
        for idx, p in enumerate(posts, start=1):
            await _send_long(update, f"--- Post {idx}: {p['angle']} ---")
            await _send_long(update, p["content"])
    except Exception as exc:
        await update.message.reply_text(f"❌ Error: {exc}")


async def cmd_clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _reject_if_unauthorized(update):
        return
    if update.effective_user:
        USER_CHAT_HISTORY.pop(update.effective_user.id, None)
    await update.message.reply_text("🧹 Chat memory cleared.")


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
        print(
            "\n[!] TELEGRAM_BOT_TOKEN is not set yet.\n"
            "1. Open Telegram and message @BotFather -> /newbot\n"
            "2. Copy the bot token into Settings in the Web Dashboard (or your .env file)\n"
            "3. Run this script again.\n"
        )
        return

    print("🤖 GPU Sales Copilot Telegram Bot is running (Press Ctrl+C to stop)...")
    if not cfg.telegram_allowed_user_ids:
        print("⚠️  TELEGRAM_ALLOWED_USER_IDS is empty. Send /start to your bot to see your numeric User ID and lock it down!")

    app = Application.builder().token(cfg.telegram_bot_token).build()
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("deals", cmd_deals))
    app.add_handler(CommandHandler("emails", cmd_emails))
    app.add_handler(CommandHandler("reply", cmd_reply))
    app.add_handler(CommandHandler("posts", cmd_posts))
    app.add_handler(CommandHandler("clear", cmd_clear))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_chat))

    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
