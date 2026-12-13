"""GPU Sales Copilot v2 — 6-Tab Local Deal-Desk Web Dashboard (Streamlit)."""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
import streamlit as st
from docx import Document
from pypdf import PdfReader

from core.agent import (
    PURCHASE_INTAKE_FORM,
    RENTAL_INTAKE_FORM,
    analyze_and_draft_reply,
    chat_with_assistant,
    generate_master_report,
    generate_weekly_linkedin_posts,
    ingest_whatsapp_update,
    refine_reply,
    review_document,
)
from core.config import load_config, save_env_values
from core.db import (
    DEAL_STAGES,
    NDA_STATUSES,
    VETTING_STATUSES,
    add_deal,
    add_timeline_note,
    clear_demo_emails,
    delete_deal,
    delete_linkedin_post,
    get_missing_fields,
    get_sync_line_count,
    init_db,
    list_deals,
    list_emails,
    list_linkedin_posts,
    list_timeline_notes,
    log_interaction,
    set_sync_line_count,
    update_deal,
    upsert_client_dossier,
)
from core.knowledge import (
    delete_knowledge_file,
    list_knowledge_files,
    read_knowledge_file,
    save_text_file,
    save_uploaded_bytes,
)
from core.mail_client import fetch_imap_emails, load_demo_emails

st.set_page_config(
    page_title="GPU Sales Copilot — Deal Desk",
    page_icon="⚡",
    layout="wide",
)

init_db()
config = load_config()


def _extract_uploaded_doc_text(filename: str, raw_bytes: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(raw_bytes))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages).strip()
    if ext == ".docx":
        doc = Document(io.BytesIO(raw_bytes))
        lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
        return "\n".join(lines).strip()
    return raw_bytes.decode("utf-8", errors="replace").strip()


def render_analysis_result(state_key: str, channel: str, original_message: str) -> None:
    """Clean, uncluttered Deal-Desk output: Action Banner + Copy-Ready Reply upfront; secondary intel collapsed."""
    result = st.session_state.get(state_key)
    if not result:
        return

    st.divider()

    # 1. Tactical Action Banner (Strategy First!)
    action = str(result.get("tactical_action", "REPLY_NOW")).upper()
    reason = result.get("tactical_reason", "")
    if action == "VETTING_GATE":
        st.error(f"🚫 **VETTING GATE — DO NOT INTRODUCE TO UPSTREAM YET** · {reason}")
    elif action == "WAIT_CHECK_UPSTREAM":
        st.warning(f"⏸️ **WAIT — CHECK UPSTREAM FIRST** · {reason}")
    elif action == "NDA_RISK_GATE":
        st.warning(f"⚠️ **NDA / KYC GATE FIRST** · {reason}")
    else:
        st.success(f"✅ **REPLY NOW** · {reason}")

    # Compact status line instead of bulky metric cards
    side = str(result.get("side", "other")).lower()
    st.caption(
        f"**Side:** {side.upper()}  ·  **Vetting:** {result.get('vetting_status', '-')}  ·  "
        f"**NDA:** {result.get('nda_status', '-')}  ·  **Stage:** {result.get('suggested_stage', '-')}"
    )

    missing = result.get("missing_vetting_fields") or []
    if missing:
        st.caption("**Missing Info:** " + ", ".join(missing))

    # Optional Upstream Check Message (only if WAIT_CHECK_UPSTREAM)
    upstream_draft = (result.get("upstream_check_draft") or "").strip()
    if upstream_draft:
        st.markdown("**🔵 Send Upstream (Pete / Muji) First:**")
        st.code(upstream_draft, language=None)

    # Bite-sized WhatsApp messages OR full copy-ready reply
    bite_sized = [m.strip() for m in (result.get("bite_sized_messages") or []) if str(m).strip()]
    draft_text = result.get("draft_reply", "")
    if channel.lower() == "whatsapp" and len(bite_sized) > 1:
        st.markdown("**💬 Copy-Ready WhatsApp Messages:**")
        for idx, msg in enumerate(bite_sized, start=1):
            st.caption(f"Msg {idx}/{len(bite_sized)}")
            st.code(msg, language=None)
    else:
        st.markdown("**✉️ Copy-Ready Reply:**")
        st.code(draft_text, language=None)

    # Primary action button + Secondary details tucked cleanly into collapsed expander
    ac1, ac2 = st.columns([1.8, 3.2])
    note_preview = result.get("dossier_update_note") or result.get("summary") or ""
    with ac1:
        if st.button("💾 Approve & Update Dossier", key=f"btn_save_deal_{state_key}", use_container_width=True):
            deal_side = side if side in ("upstream", "downstream") else "downstream"
            proposal = {
                "side": deal_side,
                "contact_name": result.get("contact_name") or "Unknown Contact",
                "company": result.get("company") or "",
                "email_or_contact": result.get("email_or_contact") or "",
                "channel": channel.lower(),
                "deal_type": result.get("deal_type") or "GPUaaS",
                "gpu_model": result.get("gpu_model") or "",
                "quantity": result.get("quantity") or "",
                "price_info": result.get("price_info") or "",
                "commission_pct": result.get("commission_pct") or "",
                "region": result.get("region") or "",
                "timeline": result.get("timeline") or "",
                "country_reg": result.get("country_reg") or "",
                "preferred_sites": result.get("preferred_sites") or "",
                "contract_term": result.get("contract_term") or "",
                "rfs_date": result.get("rfs_date") or "",
                "network_req": result.get("network_req") or "",
                "intended_use": result.get("intended_use") or "",
                "kyc_status": result.get("kyc_status") or "",
                "stage": result.get("suggested_stage") or "New Lead",
                "vetting_status": result.get("vetting_status") or ("Upstream Partner" if deal_side == "upstream" else "Unvetted / New Inquiry"),
                "nda_status": result.get("nda_status") or "Not Started",
                "blockers": result.get("blockers") or "",
                "next_action": result.get("next_action") or "",
                "summary": result.get("summary") or "",
                "raw_notes": original_message[:1000],
            }
            deal_id, created = upsert_client_dossier(proposal, timeline_note=f"[{channel.upper()}] {note_preview}")
            verb = "Created" if created else "Updated"
            st.toast(f"{verb} Dossier #{deal_id} ({proposal['contact_name']})!")

    with st.expander("🔍 Details, Margin Math, Risk Radar & Refine"):
        st.markdown(f"**Summary:** {result.get('summary', '')}")
        if result.get("commercial_math"):
            st.markdown(f"**💰 Margin Math:** {result['commercial_math']}")
        if result.get("risk_radar"):
            st.markdown(f"**🛡️ Risk Radar:** {result['risk_radar']}")
        if result.get("sop_guidance"):
            st.markdown(f"**📋 SOP Next Step:** {result['sop_guidance']}")
        if result.get("matching_context"):
            st.markdown(f"**🔗 Upstream/Downstream Match:** {result['matching_context']}")

        col_ref1, col_ref2 = st.columns([4, 1])
        with col_ref1:
            feedback = st.text_input(
                "Tweak draft:",
                placeholder='e.g. "Make it shorter" or "Add 5% commission"',
                key=f"feedback_{state_key}",
                label_visibility="collapsed",
            )
        with col_ref2:
            if st.button("Refine", key=f"btn_refine_{state_key}", use_container_width=True) and feedback.strip():
                with st.spinner("Refining..."):
                    try:
                        updated = refine_reply(
                            config=config,
                            channel=channel,
                            original_message=original_message,
                            current_draft=draft_text,
                            user_feedback=feedback.strip(),
                        )
                        result["draft_reply"] = updated
                        result["bite_sized_messages"] = []
                        st.session_state[state_key] = result
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))


# ================= SIDEBAR =================
with st.sidebar:
    st.title("⚡ GPU Deal Desk")
    st.caption(f"{config.user_name} • {config.company_name}")

    gemini_ok = bool(config.gemini_api_key and config.gemini_api_key != "your_gemini_api_key_here")
    imap_ok = bool(config.imap_host and config.imap_user and config.imap_password)
    tg_ok = bool(config.telegram_bot_token)

    st.markdown(f"- **Gemini AI:** {'✅ Connected' if gemini_ok else '⚠️ API key needed'}")
    st.markdown(f"- **Webmail IMAP:** {'✅ Configured' if imap_ok else '⚪ Demo / Not set'}")
    st.markdown(f"- **Telegram Bot:** {'✅ Configured' if tg_ok else '⚪ Not set'}")

    with st.expander("📋 Quick-Copy Vetting Intake Forms"):
        st.caption("**GPU Rental Intake Form (GPUaaS):**")
        st.code(RENTAL_INTAKE_FORM, language=None)
        st.caption("**GPU Hardware Purchase Intake Form:**")
        st.code(PURCHASE_INTAKE_FORM, language=None)

    with st.expander("⚙️ Settings (.env)", expanded=not gemini_ok):
        with st.form("settings_form"):
            s_user = st.text_input("Your Name", value=config.user_name)
            s_company = st.text_input("Company Name", value=config.company_name)
            s_gemini = st.text_input(
                "Gemini API Key (Free)",
                value="" if config.gemini_api_key == "your_gemini_api_key_here" else config.gemini_api_key,
                type="password",
            )
            s_model = st.text_input("Gemini Model", value=config.gemini_model)

            st.markdown("**Webmail (hive-hash IMAP)**")
            s_host = st.text_input("IMAP Host", value=config.imap_host)
            s_port = st.text_input("IMAP Port", value=str(config.imap_port))
            s_imap_user = st.text_input("Email Address", value=config.imap_user)
            s_imap_pass = st.text_input("Email Password / App Password", value=config.imap_password, type="password")

            st.markdown("**Private Telegram Bot**")
            s_tg_token = st.text_input("Telegram Bot Token", value=config.telegram_bot_token, type="password")
            s_tg_ids = st.text_input(
                "Allowed Telegram User ID(s)",
                value=",".join(str(i) for i in config.telegram_allowed_user_ids),
            )

            if st.form_submit_button("Save Settings", use_container_width=True):
                save_env_values(
                    {
                        "USER_NAME": s_user.strip(),
                        "COMPANY_NAME": s_company.strip(),
                        "GEMINI_API_KEY": s_gemini.strip(),
                        "GEMINI_MODEL": s_model.strip() or "gemini-2.5-flash",
                        "IMAP_HOST": s_host.strip(),
                        "IMAP_PORT": s_port.strip() or "993",
                        "IMAP_USER": s_imap_user.strip(),
                        "IMAP_PASSWORD": s_imap_pass.strip(),
                        "TELEGRAM_BOT_TOKEN": s_tg_token.strip(),
                        "TELEGRAM_ALLOWED_USER_IDS": s_tg_ids.strip(),
                    }
                )
                st.success("Saved to local .env!")
                st.rerun()

# ================= MAIN TABS =================
tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(
    [
        "📧 Email Inbox",
        "💬 WhatsApp / LinkedIn",
        "🤝 Client Dossiers & Reports",
        "📄 NDA & Quote Reviewer",
        "📣 Weekly LinkedIn Posts",
        "📚 Knowledge Base",
    ]
)

# ---------------- TAB 1: EMAIL INBOX ----------------
with tab1:
    st.subheader("Webmail Inbox (`umer@hive-hash.com` — Read-Only Sync)")
    b1, b2, b3, _ = st.columns([1.5, 1.5, 1.3, 3])
    with b1:
        if st.button("🔄 Sync hive-hash Email", use_container_width=True):
            with st.spinner("Connecting to IMAP (read-only)..."):
                fetched, err = fetch_imap_emails(config, limit=15)
                if err:
                    st.error(err)
                else:
                    st.success(f"Synced {len(fetched)} recent emails.")
                    st.rerun()
    with b2:
        if st.button("🧪 Load Sample Emails", use_container_width=True):
            load_demo_emails()
            st.success("Loaded 3 sample emails.")
            st.rerun()
    with b3:
        if st.button("🗑️ Clear Sample Emails", use_container_width=True):
            clear_demo_emails()
            st.rerun()

    emails = list_emails(limit=30)
    if not emails:
        st.info("No emails loaded yet. Click **Sync hive-hash Email** or **Load Sample Emails**.")
    else:
        left, right = st.columns([1.2, 2.2])
        with left:
            labels = [
                f"{'[DEMO] ' if e['is_demo'] else ''}{e['subject'][:48]} — {e['sender'].split('<')[0].strip()[:24]}"
                for e in emails
            ]
            selected_idx = st.radio("Select an email:", range(len(emails)), format_func=lambda i: labels[i])

        selected_email = emails[selected_idx]
        with right:
            st.markdown(f"### {selected_email['subject']}")
            st.caption(f"**From:** {selected_email['sender']}  |  **Date:** {selected_email['date_str']}")
            st.text_area("Email Content", value=selected_email["body"], height=180, disabled=True)

            email_instruction = st.text_input(
                "Optional instruction for this reply:",
                placeholder='e.g. "Send the Rental Intake Form first" or "Add 5% commission and ask for NDA"',
                key=f"inst_email_{selected_email['uid']}",
            )
            if st.button("✨ Run Deal-Desk Analysis & Draft Reply", key=f"draft_email_{selected_email['uid']}", type="primary"):
                with st.spinner("Checking Vetting Gate, Playbook, Price Lists & Client Dossiers..."):
                    try:
                        res = analyze_and_draft_reply(
                            config=config,
                            channel="email",
                            sender=selected_email["sender"],
                            subject=selected_email["subject"],
                            message_text=selected_email["body"],
                            side_hint="auto",
                            custom_instruction=email_instruction,
                            bite_sized_whatsapp=False,
                        )
                        st.session_state["email_analysis"] = res
                        log_interaction(
                            channel="email",
                            sender=selected_email["sender"],
                            side=res.get("side", "unknown"),
                            original_message=f"{selected_email['subject']}\n{selected_email['body']}",
                            analysis=res,
                            draft_reply=res.get("draft_reply", ""),
                        )
                    except Exception as exc:
                        st.error(str(exc))

            render_analysis_result(
                state_key="email_analysis",
                channel="email",
                original_message=f"Subject: {selected_email['subject']}\n\n{selected_email['body']}",
            )

# ---------------- TAB 2: WHATSAPP / LINKEDIN ----------------
with tab2:
    st.subheader("WhatsApp & LinkedIn Deal-Desk Reply Helper")
    st.caption("Paste any WhatsApp chat or LinkedIn DM below. Enforces your Vetting Gate, checks margins & risk, and writes natural bite-sized replies.")

    c1, c2, c3, c4 = st.columns([1.2, 1.5, 1.8, 1.5])
    with c1:
        wa_channel = st.selectbox("Channel", ["WhatsApp", "LinkedIn"])
    with c2:
        wa_side = st.selectbox("Client Side", ["Auto-detect", "Downstream (Buyer / Broker)", "Upstream (Supplier)"])
    with c3:
        wa_sender = st.text_input("Client Name / Company (optional)", placeholder="e.g. Sebastian @ io.net or New Broker")
    with c4:
        st.write("")
        bite_sized_toggle = st.checkbox("Bite-sized WA msgs", value=(wa_channel == "WhatsApp"))

    wa_msg = st.text_area(
        "Paste client message or conversation thread:",
        height=170,
        placeholder="Paste what they sent on WhatsApp or LinkedIn here...",
    )
    wa_inst = st.text_input(
        "Optional instruction:",
        placeholder='e.g. "Vet them with Rental Intake Form", "Add 5% commission", "Keep it super casual"',
    )

    if st.button("✨ Run Deal-Desk Analysis & Draft Reply", key="btn_wa_draft", type="primary"):
        if not wa_msg.strip():
            st.warning("Please paste a client message first.")
        else:
            side_map = {
                "Auto-detect": "auto",
                "Downstream (Buyer / Broker)": "downstream",
                "Upstream (Supplier)": "upstream",
            }
            with st.spinner("Running Vetting Gate, Margin Check & Drafting Reply..."):
                try:
                    res = analyze_and_draft_reply(
                        config=config,
                        channel=wa_channel.lower(),
                        sender=wa_sender,
                        subject="",
                        message_text=wa_msg,
                        side_hint=side_map[wa_side],
                        custom_instruction=wa_inst,
                        bite_sized_whatsapp=bite_sized_toggle,
                    )
                    st.session_state["wa_analysis"] = res
                    st.session_state["wa_last_msg"] = wa_msg
                    st.session_state["wa_last_channel"] = wa_channel.lower()
                    log_interaction(
                        channel=wa_channel.lower(),
                        sender=wa_sender or res.get("contact_name", ""),
                        side=res.get("side", "unknown"),
                        original_message=wa_msg,
                        analysis=res,
                        draft_reply=res.get("draft_reply", ""),
                    )
                except Exception as exc:
                    st.error(str(exc))

    render_analysis_result(
        state_key="wa_analysis",
        channel=st.session_state.get("wa_last_channel", "whatsapp"),
        original_message=st.session_state.get("wa_last_msg", wa_msg),
    )

# ---------------- TAB 3: LIVING CLIENT DOSSIERS & REPORTS ----------------
with tab3:
    st.subheader("Living Client Dossiers (Upstream & Downstream)")

    # Top Actions: Master Report + Copilot Q&A
    rc1, rc2 = st.columns([1.4, 3.6])
    with rc1:
        if st.button("📊 Generate Master Deal Report", type="primary", use_container_width=True):
            with st.spinner("Compiling Executive Deal-Desk Status Report..."):
                try:
                    st.session_state["master_report"] = generate_master_report(config)
                except Exception as exc:
                    st.error(str(exc))
    with rc2:
        q_col1, q_col2 = st.columns([4, 1])
        with q_col1:
            copilot_q = st.text_input(
                "Ask your Deal-Desk Copilot:",
                placeholder='e.g. "Who is cleared for upstream intro?" or "Compare Pete\'s GB300 rate vs our Excel list"',
                label_visibility="collapsed",
            )
        with q_col2:
            ask_clicked = st.button("Ask Copilot", use_container_width=True)

    if st.session_state.get("master_report"):
        with st.expander("📊 Executive Master Deal Status Report", expanded=True):
            st.markdown(st.session_state["master_report"])

    if ask_clicked and copilot_q.strip():
        with st.spinner("Checking dossiers, emails, and knowledge base..."):
            try:
                answer = chat_with_assistant(config, copilot_q.strip())
                st.markdown(answer)
            except Exception as exc:
                st.error(str(exc))

    # Quick WhatsApp Sync (.txt export or quick note)
    with st.expander("📲 Sync WhatsApp Group Chat (.txt) or Quick Update"):
        wc1, wc2 = st.columns(2)
        with wc1:
            quick_log = st.text_area(
                "Quick Update (paste WhatsApp snippet or note):",
                height=90,
                placeholder='e.g. "Pete said Dallas 32x B300 sold out; Sahal confirmed 3-yr colo term"',
            )
            if st.button("⚡ Apply Quick Update", use_container_width=True) and quick_log.strip():
                with st.spinner("Updating dossiers..."):
                    try:
                        res = ingest_whatsapp_update(config, quick_log.strip(), "Dashboard Quick Log")
                        st.success(f"Updated {len(res['applied'])} dossier(s)!")
                        st.markdown(res["short_summary"])
                    except Exception as exc:
                        st.error(str(exc))
        with wc2:
            wa_txt = st.file_uploader("Upload WhatsApp Exported Chat (.txt)", type=["txt"], key="wa_export_upload")
            if wa_txt is not None and st.button("📲 Sync New Messages Only", use_container_width=True):
                with st.spinner("Scanning new WhatsApp messages..."):
                    try:
                        text = wa_txt.getvalue().decode("utf-8", errors="replace")
                        all_lines = text.splitlines()
                        skey = f"wa_export:{wa_txt.name.lower()}"
                        prev = get_sync_line_count(skey)
                        new_lines = all_lines[prev:] if prev < len(all_lines) else all_lines[-60:]
                        if not new_lines:
                            st.info("Already synced — no new lines since last upload.")
                        else:
                            res = ingest_whatsapp_update(config, "\n".join(new_lines[-250:]), f"WA Export: {wa_txt.name}")
                            set_sync_line_count(skey, len(all_lines))
                            st.success(f"Synced {len(new_lines)} new line(s), updated {len(res['applied'])} dossier(s)!")
                            st.markdown(res["short_summary"])
                    except Exception as exc:
                        st.error(str(exc))

    # Add Client Dossier Manually
    with st.expander("➕ Log New Client / Partner Dossier"):
        with st.form("add_deal_form"):
            fc1, fc2, fc3, fc4 = st.columns(4)
            d_side = fc1.selectbox("Side", ["downstream", "upstream"], format_func=lambda x: "Downstream (Buyer / Broker)" if x == "downstream" else "Upstream (Supplier)")
            d_contact = fc2.text_input("Contact Name*")
            d_company = fc3.text_input("Company")
            d_email = fc4.text_input("Email / WhatsApp")

            fc5, fc6, fc7, fc8 = st.columns(4)
            d_channel = fc5.selectbox("Channel", ["email", "whatsapp", "linkedin", "other"])
            d_type = fc6.selectbox("Deal Type", ["GPUaaS", "Hardware", "Both"])
            d_vetting = fc7.selectbox("Vetting Status", VETTING_STATUSES)
            d_nda = fc8.selectbox("NDA Status", NDA_STATUSES)

            fc9, fc10, fc11, fc12 = st.columns(4)
            d_stage = fc9.selectbox("Stage", DEAL_STAGES)
            d_gpu = fc10.text_input("GPU Model", placeholder="e.g. HGX B300 / GB300 NVL72")
            d_qty = fc11.text_input("Quantity", placeholder="e.g. 32 nodes / 18 racks")
            d_comm = fc12.text_input("Commission %", placeholder="e.g. 5% or 2%")

            fc13, fc14, fc15 = st.columns(3)
            d_price = fc13.text_input("Price / Target", placeholder="e.g. $5.72/GPU-hr")
            d_region = fc14.text_input("Region / Site", placeholder="e.g. US Washington / Dallas")
            d_timeline = fc15.text_input("Timeline / RFS", placeholder="e.g. RFS Feb 2027, 3-5 yr")

            d_blockers = st.text_input("Open Blockers", placeholder="e.g. Waiting on Rental Intake Form / NDA")
            d_next = st.text_input("Next Action", placeholder="e.g. Collect filled intake form before checking upstream")
            d_summary = st.text_area("Summary / Notes", height=70)

            if st.form_submit_button("Save Client Dossier"):
                if not d_contact.strip():
                    st.warning("Contact Name is required.")
                else:
                    add_deal(
                        {
                            "side": d_side,
                            "contact_name": d_contact.strip(),
                            "company": d_company.strip(),
                            "email_or_contact": d_email.strip(),
                            "channel": d_channel,
                            "deal_type": d_type,
                            "vetting_status": d_vetting,
                            "nda_status": d_nda,
                            "stage": d_stage,
                            "gpu_model": d_gpu.strip(),
                            "quantity": d_qty.strip(),
                            "commission_pct": d_comm.strip(),
                            "price_info": d_price.strip(),
                            "region": d_region.strip(),
                            "timeline": d_timeline.strip(),
                            "blockers": d_blockers.strip(),
                            "next_action": d_next.strip(),
                            "summary": d_summary.strip(),
                        },
                        initial_timeline_note="Created client dossier manually.",
                    )
                    st.success("Client dossier saved!")
                    st.rerun()

    st.divider()
    col_up, col_down = st.columns(2)

    def render_deal_column(title: str, side_key: str) -> None:
        st.markdown(f"### {title}")
        items = list_deals(side=side_key)
        if not items:
            st.caption("No dossiers yet.")
            return
        for d in items:
            with st.container(border=True):
                vet = d.get("vetting_status") or "Unvetted / New Inquiry"
                nda = d.get("nda_status") or "Not Started"
                vet_icon = (
                    "🟢" if "Cleared" in vet or vet == "Upstream Partner"
                    else "🟡" if "Vetted" in vet or "Intake" in vet
                    else "🔴"
                )
                st.markdown(
                    f"**{d['contact_name']}** ({d['company'] or 'No Company'}) "
                    f"— `{d['deal_type']}` via `{d['channel']}`"
                )
                gaps = get_missing_fields(d)
                st.caption(
                    f"{vet_icon} **{vet}**  ·  NDA: **{nda}**  ·  "
                    + (f"⚠️ Missing: **{len(gaps)}**" if gaps else "✅ Complete")
                )
                st.caption(f"{d['gpu_model'] or '-'} | {d['price_info'] or '-'}")
                if d.get("next_action"):
                    st.caption(f"➡️ {d['next_action']}")

                # Collapsed details, Gaps, Status Updaters & Timeline (decluttered!)
                with st.expander("📋 Details, Missing Gaps & Edit"):
                    if gaps:
                        st.warning("**Missing Info:** " + ", ".join(gaps))
                    st.caption(
                        f"Qty: {d['quantity'] or '-'} | Term: {d.get('contract_term') or '-'} | "
                        f"RFS: {d.get('rfs_date') or '-'} | Network: {d.get('network_req') or 'MISSING'}"
                    )
                    if d.get("blockers"):
                        st.caption(f"⚠️ Blocker: {d['blockers']}")
                    if d["summary"]:
                        st.caption(d["summary"])

                    sc1, sc2, sc3, sc4 = st.columns([2.2, 1.5, 1, 0.6])
                    v_idx = VETTING_STATUSES.index(vet) if vet in VETTING_STATUSES else 0
                    new_vet = sc1.selectbox(
                        "Vetting", VETTING_STATUSES, index=v_idx, key=f"vet_{d['id']}", label_visibility="collapsed"
                    )
                    n_idx = NDA_STATUSES.index(nda) if nda in NDA_STATUSES else 0
                    new_nda = sc2.selectbox(
                        "NDA", NDA_STATUSES, index=n_idx, key=f"nda_{d['id']}", label_visibility="collapsed"
                    )
                    if sc3.button("Save", key=f"upd_{d['id']}", use_container_width=True):
                        update_deal(
                            d["id"],
                            {"vetting_status": new_vet, "nda_status": new_nda},
                            timeline_note=f"Updated status -> Vetting: {new_vet} | NDA: {new_nda}",
                        )
                        st.toast("Dossier updated!")
                        st.rerun()
                    if sc4.button("🗑️", key=f"del_{d['id']}", use_container_width=True):
                        delete_deal(d["id"])
                        st.rerun()

                    notes = list_timeline_notes(int(d["id"]), limit=5)
                    for n in notes:
                        st.caption(f"• `{n['created_at']}` — {n['note']}")
                    tc1, tc2 = st.columns([4, 1])
                    new_note = tc1.text_input(
                        "Add note",
                        placeholder="Log quick note...",
                        key=f"note_in_{d['id']}",
                        label_visibility="collapsed",
                    )
                    if tc2.button("Add", key=f"note_btn_{d['id']}", use_container_width=True) and new_note.strip():
                        add_timeline_note(int(d["id"]), new_note.strip())
                        st.rerun()

    with col_up:
        render_deal_column("🔵 Upstream Partners & Supply", "upstream")
    with col_down:
        render_deal_column("🟢 Downstream Buyers & Brokers", "downstream")

# ---------------- TAB 4: NDA & QUOTE REVIEWER ----------------
with tab4:
    st.subheader("📄 NDA, NCNDA & Quote Document Reviewer")
    st.caption(
        "Upload any incoming NCNDA, MNDA, KYC, or supplier quote (.docx / .pdf / .txt) to check for non-circumvention loopholes, entity mismatches, and commercial risks."
    )

    doc_file = st.file_uploader(
        "Drop document to review (.docx, .pdf, .txt)",
        type=["docx", "pdf", "txt"],
        key="doc_review_uploader",
    )
    doc_note = st.text_input(
        "Context / who sent this? (optional)",
        placeholder='e.g. "Incoming MNDA from a new US broker" or "Supplier quote for 32x B300"',
    )

    if doc_file is not None and st.button("🔍 Review Document for Risks & Loopholes", type="primary"):
        with st.spinner("Reading document and checking against Hive Hash / Idealogix Deal-Desk rules..."):
            try:
                extracted = _extract_uploaded_doc_text(doc_file.name, doc_file.getvalue())
                if not extracted:
                    st.warning("Could not extract readable text from this file (it may be a scanned image PDF).")
                else:
                    st.session_state["doc_review_result"] = review_document(
                        config=config,
                        filename=doc_file.name,
                        document_text=extracted,
                        user_note=doc_note,
                    )
            except Exception as exc:
                st.error(str(exc))

    rev = st.session_state.get("doc_review_result")
    if rev:
        st.divider()
        verdict = str(rev.get("verdict", "NEEDS_REDLINES")).upper()
        if verdict == "SAFE_TO_SIGN":
            st.success(f"✅ **VERDICT: SAFE TO SIGN** ({rev.get('doc_category', '')})\n\n{rev.get('verdict_summary', '')}")
        elif verdict == "HIGH_RISK":
            st.error(f"🚫 **VERDICT: HIGH RISK — DO NOT SIGN AS-IS** ({rev.get('doc_category', '')})\n\n{rev.get('verdict_summary', '')}")
        else:
            st.warning(f"⚠️ **VERDICT: NEEDS REDLINES / CLARIFICATION** ({rev.get('doc_category', '')})\n\n{rev.get('verdict_summary', '')}")

        st.markdown(f"**Entity & Signatory Check:** {rev.get('entity_check', '-')}")

        rc1, rc2 = st.columns(2)
        with rc1:
            st.markdown("#### ✅ Protections Present")
            for p in rev.get("protections_present") or []:
                st.markdown(f"- {p}")
        with rc2:
            st.markdown("#### 🚩 Red Flags & Loopholes")
            for rf in rev.get("red_flags") or []:
                st.markdown(f"- {rf}")

        if rev.get("recommended_changes"):
            st.markdown("#### ✏️ Recommended Changes / Redlines")
            for ch in rev["recommended_changes"]:
                st.markdown(f"- {ch}")

        st.markdown("#### ✉️ Copy-Ready Reply to Counterparty")
        st.code(rev.get("reply_draft", ""), language=None)

# ---------------- TAB 5: WEEKLY LINKEDIN POSTS ----------------
with tab5:
    st.subheader("Weekly LinkedIn Lead-Gen Post Generator")
    st.caption("Automatically includes `https://hive-hash.com/gpu-rental` and draws from your real inventory & anonymized client questions.")

    lc1, lc2, lc3 = st.columns([1, 3, 1.5])
    with lc1:
        post_count = st.selectbox("How many posts?", [3, 2], index=0)
    with lc2:
        focus_topic = st.text_input(
            "Optional theme / focus this week:",
            placeholder='e.g. "US B300 & GB300 live RFS", "InfiniBand vs 800G RoCEv2", "Tacoma 1.5MW Colo"',
        )
    with lc3:
        st.write("")
        st.write("")
        gen_posts = st.button("🚀 Generate This Week's Posts", type="primary", use_container_width=True)

    if gen_posts:
        with st.spinner("Writing lead-gen LinkedIn posts..."):
            try:
                posts = generate_weekly_linkedin_posts(config, count=post_count, focus_topic=focus_topic)
                week_label = datetime.now().strftime("Week of %Y-%m-%d")
                save_linkedin_posts(week_label, posts)
                st.success(f"Generated {len(posts)} posts!")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

    saved_posts = list_linkedin_posts(limit=15)
    if not saved_posts:
        st.info("Click **Generate This Week's Posts** to create your first batch of LinkedIn posts.")
    else:
        for p in saved_posts:
            with st.container(border=True):
                hc1, hc2 = st.columns([5, 0.6])
                hc1.markdown(f"**{p['angle']}**  ·  *{p['week_label']}*")
                if hc2.button("🗑️", key=f"del_post_{p['id']}"):
                    delete_linkedin_post(p["id"])
                    st.rerun()
                st.code(p["content"], language=None)

# ---------------- TAB 6: KNOWLEDGE BASE ----------------
with tab6:
    st.subheader("Knowledge Base (Deal-Desk Playbook, Excel Price Lists, KYC & T1–T3)")
    st.caption("Everything here is automatically read by both the Web Dashboard and `@GPUaaSagentbot`.")

    up_col, new_col = st.columns(2)
    with up_col:
        uploaded = st.file_uploader(
            "Upload Price List or SOP (.md, .txt, .csv, .xlsx, .docx, .pdf)",
            type=["md", "txt", "csv", "xlsx", "docx", "pdf"],
        )
        if uploaded is not None:
            if st.button("Save Uploaded File to Knowledge Base"):
                save_uploaded_bytes(uploaded.name, uploaded.getvalue())
                st.success(f"Saved {uploaded.name}!")
                st.rerun()

    with new_col:
        new_fname = st.text_input("Or create a new markdown/text file:", placeholder="e.g. commission_rules.md")
        if st.button("Create Empty File") and new_fname.strip():
            fname = new_fname.strip()
            if not any(fname.endswith(ext) for ext in (".md", ".txt", ".csv")):
                fname += ".md"
            save_text_file(fname, f"# {fname}\n\n")
            st.success(f"Created {fname}!")
            st.rerun()

    st.divider()
    files = list_knowledge_files()
    if not files:
        st.info("No knowledge files found.")
    else:
        selected_file = st.selectbox("Select a file to view or edit:", files, format_func=lambda p: p.name)
        if selected_file.suffix.lower() in (".pdf", ".xlsx", ".docx"):
            st.caption(f"{selected_file.suffix.upper()} files are read-only here (extracted content preview):")
            st.text_area("Extracted Content", value=read_knowledge_file(selected_file), height=320, disabled=True)
            if st.button(f"🗑️ Delete {selected_file.name}"):
                delete_knowledge_file(selected_file)
                st.rerun()
        else:
            content = read_knowledge_file(selected_file)
            edited = st.text_area(f"Editing: {selected_file.name}", value=content, height=340)
            ec1, ec2, _ = st.columns([1.2, 1.2, 4])
            if ec1.button("💾 Save Changes", type="primary", use_container_width=True):
                save_text_file(selected_file.name, edited)
                st.success(f"Updated {selected_file.name}!")
            if ec2.button("🗑️ Delete File", use_container_width=True):
                delete_knowledge_file(selected_file)
                st.rerun()
