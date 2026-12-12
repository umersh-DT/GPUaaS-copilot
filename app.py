"""GPU Sales Copilot — 5-Tab Local Web Dashboard (Streamlit)."""
from __future__ import annotations

from datetime import datetime
import streamlit as st

from core.agent import (
    analyze_and_draft_reply,
    chat_with_assistant,
    generate_weekly_linkedin_posts,
    refine_reply,
)
from core.config import load_config, save_env_values
from core.db import (
    add_deal,
    clear_demo_emails,
    delete_deal,
    delete_linkedin_post,
    init_db,
    list_deals,
    list_emails,
    list_linkedin_posts,
    log_interaction,
    update_deal,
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
    page_title="GPU Sales Copilot",
    page_icon="⚡",
    layout="wide",
)

init_db()
config = load_config()

DEAL_STAGES = [
    "New Lead",
    "Qualifying",
    "NDA Pending",
    "Quoted",
    "Negotiating",
    "Active Supply",
    "Closed Won",
    "Closed Lost",
]


def render_analysis_result(state_key: str, channel: str, original_message: str) -> None:
    """Render structured analysis, 1-click copy draft, quick refine, and Save to Deals."""
    result = st.session_state.get(state_key)
    if not result:
        return

    st.divider()
    side = str(result.get("side", "other")).lower()
    badge = "🔵 UPSTREAM (Supplier)" if side == "upstream" else "🟢 DOWNSTREAM (Buyer)" if side == "downstream" else "⚪ OTHER"

    c1, c2, c3 = st.columns(3)
    c1.metric("Client Side", badge)
    c2.metric("Deal Type", result.get("deal_type", "GPUaaS"))
    c3.metric("Suggested Stage", result.get("suggested_stage", "New Lead"))

    st.markdown(f"**Summary:** {result.get('summary', '')}")
    st.info(f"**SOP Next Step:** {result.get('sop_guidance', 'Follow standard qualification SOP.')}")

    match_note = result.get("matching_context", "")
    if match_note:
        st.success(f"**Upstream ↔ Downstream Context (Internal Only):** {match_note}")

    st.markdown("### Copy-Ready Humanized Reply")
    st.caption("Click the copy icon in the top-right corner of the box below:")
    draft_text = result.get("draft_reply", "")
    st.code(draft_text, language=None)

    # Quick refine box
    col_ref1, col_ref2 = st.columns([4, 1])
    with col_ref1:
        feedback = st.text_input(
            "Want to tweak this reply?",
            placeholder='e.g. "Make it shorter", "Quote $2.35/hr instead", "Ask for NDA first"',
            key=f"feedback_{state_key}",
            label_visibility="collapsed",
        )
    with col_ref2:
        if st.button("Refine Draft", key=f"btn_refine_{state_key}", use_container_width=True):
            if feedback.strip():
                with st.spinner("Refining draft..."):
                    try:
                        updated = refine_reply(
                            config=config,
                            channel=channel,
                            original_message=original_message,
                            current_draft=draft_text,
                            user_feedback=feedback.strip(),
                        )
                        result["draft_reply"] = updated
                        st.session_state[state_key] = result
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))

    # Save to Deals Tracker
    if st.button("💾 Save / Log to Upstream-Downstream Tracker", key=f"btn_save_deal_{state_key}"):
        deal_side = side if side in ("upstream", "downstream") else "downstream"
        deal_id = add_deal(
            {
                "side": deal_side,
                "contact_name": result.get("contact_name") or "Unknown Contact",
                "company": result.get("company") or "",
                "channel": channel.lower(),
                "deal_type": result.get("deal_type") or "GPUaaS",
                "gpu_model": result.get("gpu_model") or "",
                "quantity": result.get("quantity") or "",
                "price_info": result.get("price_info") or "",
                "region": result.get("region") or "",
                "timeline": result.get("timeline") or "",
                "stage": result.get("suggested_stage") or "New Lead",
                "summary": result.get("summary") or "",
                "raw_notes": original_message[:1000],
            }
        )
        st.toast(f"Saved as Deal #{deal_id} ({deal_side.title()})!")


# ================= SIDEBAR =================
with st.sidebar:
    st.title("⚡ GPU Sales Copilot")
    st.caption(f"{config.user_name} • {config.company_name}")

    gemini_ok = bool(config.gemini_api_key and config.gemini_api_key != "your_gemini_api_key_here")
    imap_ok = bool(config.imap_host and config.imap_user and config.imap_password)
    tg_ok = bool(config.telegram_bot_token)

    st.markdown(f"- **Gemini AI:** {'✅ Connected' if gemini_ok else '⚠️ API key needed'}")
    st.markdown(f"- **Webmail IMAP:** {'✅ Configured' if imap_ok else '⚪ Demo / Not set'}")
    st.markdown(f"- **Telegram Bot:** {'✅ Configured' if tg_ok else '⚪ Not set'}")

    with st.expander("⚙️ Settings (.env)", expanded=not gemini_ok):
        with st.form("settings_form"):
            s_user = st.text_input("Your Name", value=config.user_name)
            s_company = st.text_input("Company Name", value=config.company_name)
            s_gemini = st.text_input(
                "Gemini API Key (Free)",
                value="" if config.gemini_api_key == "your_gemini_api_key_here" else config.gemini_api_key,
                type="password",
                help="Get a free key at https://aistudio.google.com/apikey",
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
                help="Get your numeric ID from @userinfobot on Telegram",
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
tab1, tab2, tab3, tab4, tab5 = st.tabs(
    [
        "📧 Email Inbox",
        "💬 WhatsApp / LinkedIn",
        "🤝 Upstream & Downstream",
        "📣 Weekly LinkedIn Posts",
        "📚 Knowledge Base",
    ]
)

# ---------------- TAB 1: EMAIL INBOX ----------------
with tab1:
    st.subheader("Webmail Inbox (Read-Only Sync)")
    b1, b2, b3, _ = st.columns([1.4, 1.5, 1.3, 3])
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
            st.success("Loaded 3 realistic GPUaaS/Hardware demo emails.")
            st.rerun()
    with b3:
        if st.button("🗑️ Clear Sample Emails", use_container_width=True):
            clear_demo_emails()
            st.rerun()

    emails = list_emails(limit=30)
    if not emails:
        st.info("No emails loaded yet. Click **Sync hive-hash Email** (after configuring IMAP) or **Load Sample Emails** to test immediately.")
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
                placeholder='e.g. "Offer 6-month rate at $2.25/hr, ask for NDA first"',
                key=f"inst_email_{selected_email['uid']}",
            )
            if st.button("✨ Analyze & Draft Human Reply", key=f"draft_email_{selected_email['uid']}", type="primary"):
                with st.spinner("Analyzing against your Price List, SOPs, and Deals..."):
                    try:
                        res = analyze_and_draft_reply(
                            config=config,
                            channel="email",
                            sender=selected_email["sender"],
                            subject=selected_email["subject"],
                            message_text=selected_email["body"],
                            side_hint="auto",
                            custom_instruction=email_instruction,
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
    st.subheader("WhatsApp & LinkedIn Humanized Reply Helper")
    st.caption("Paste any WhatsApp chat or LinkedIn DM thread below. Zero account ban risk — review and 1-click copy.")

    c1, c2, c3 = st.columns(3)
    with c1:
        wa_channel = st.selectbox("Channel", ["WhatsApp", "LinkedIn"])
    with c2:
        wa_side = st.selectbox("Client Side", ["Auto-detect", "Downstream (Buyer)", "Upstream (Supplier)"])
    with c3:
        wa_sender = st.text_input("Client Name / Company (optional)", placeholder="e.g. Alex @ NovaLabs")

    wa_msg = st.text_area(
        "Paste client message or conversation thread:",
        height=170,
        placeholder="Paste what they sent on WhatsApp or LinkedIn here...",
    )
    wa_inst = st.text_input(
        "Optional instruction:",
        placeholder='e.g. "Keep it super casual, ask if they need InfiniBand and 3 or 6 months"',
    )

    if st.button("✨ Analyze & Draft Human Reply", key="btn_wa_draft", type="primary"):
        if not wa_msg.strip():
            st.warning("Please paste a client message first.")
        else:
            side_map = {
                "Auto-detect": "auto",
                "Downstream (Buyer)": "downstream",
                "Upstream (Supplier)": "upstream",
            }
            with st.spinner("Drafting humanized reply..."):
                try:
                    res = analyze_and_draft_reply(
                        config=config,
                        channel=wa_channel.lower(),
                        sender=wa_sender,
                        subject="",
                        message_text=wa_msg,
                        side_hint=side_map[wa_side],
                        custom_instruction=wa_inst,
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

# ---------------- TAB 3: UPSTREAM & DOWNSTREAM TRACKER ----------------
with tab3:
    st.subheader("Upstream (Suppliers) & Downstream (Buyers) Tracker")

    # Quick Q&A Copilot
    with st.expander("🤖 Ask Your Copilot About Deals, Prices, or Matches", expanded=True):
        q_col1, q_col2 = st.columns([4, 1])
        with q_col1:
            copilot_q = st.text_input(
                "Ask anything:",
                placeholder='e.g. "Which upstream supplier can fulfill Alex\'s H100 request?" or "What is our NDA SOP?"',
                label_visibility="collapsed",
            )
        with q_col2:
            ask_clicked = st.button("Ask Copilot", use_container_width=True, type="primary")

        if ask_clicked and copilot_q.strip():
            with st.spinner("Checking deals, emails, and knowledge base..."):
                try:
                    answer = chat_with_assistant(config, copilot_q.strip())
                    st.markdown(answer)
                except Exception as exc:
                    st.error(str(exc))

    # Add Deal Manually
    with st.expander("➕ Log New Upstream or Downstream Deal"):
        with st.form("add_deal_form"):
            fc1, fc2, fc3 = st.columns(3)
            d_side = fc1.selectbox("Side", ["downstream", "upstream"], format_func=lambda x: "Downstream (Buyer)" if x == "downstream" else "Upstream (Supplier)")
            d_contact = fc2.text_input("Contact Name*")
            d_company = fc3.text_input("Company")

            fc4, fc5, fc6 = st.columns(3)
            d_channel = fc4.selectbox("Channel", ["email", "whatsapp", "linkedin", "other"])
            d_type = fc5.selectbox("Deal Type", ["GPUaaS", "Hardware", "Both"])
            d_stage = fc6.selectbox("Stage", DEAL_STAGES)

            fc7, fc8, fc9 = st.columns(3)
            d_gpu = fc7.text_input("GPU Model", placeholder="e.g. H100 80GB SXM5")
            d_qty = fc8.text_input("Quantity", placeholder="e.g. 32 GPUs / 2 HGX servers")
            d_price = fc9.text_input("Price / Target", placeholder="e.g. $2.25/GPU-hr or $270k")

            fc10, fc11 = st.columns(2)
            d_region = fc10.text_input("Region / Delivery", placeholder="e.g. EU / DDP Dubai")
            d_timeline = fc11.text_input("Timeline / Term", placeholder="e.g. 6-month term, starts next week")
            d_summary = st.text_area("Summary / Notes", height=80)

            if st.form_submit_button("Save Deal"):
                if not d_contact.strip():
                    st.warning("Contact Name is required.")
                else:
                    add_deal(
                        {
                            "side": d_side,
                            "contact_name": d_contact.strip(),
                            "company": d_company.strip(),
                            "channel": d_channel,
                            "deal_type": d_type,
                            "gpu_model": d_gpu.strip(),
                            "quantity": d_qty.strip(),
                            "price_info": d_price.strip(),
                            "region": d_region.strip(),
                            "timeline": d_timeline.strip(),
                            "stage": d_stage,
                            "summary": d_summary.strip(),
                        }
                    )
                    st.success("Deal saved!")
                    st.rerun()

    st.divider()
    col_up, col_down = st.columns(2)

    def render_deal_column(title: str, side_key: str) -> None:
        st.markdown(f"### {title}")
        items = list_deals(side=side_key)
        if not items:
            st.caption("No records yet.")
            return
        for d in items:
            with st.container(border=True):
                st.markdown(f"**{d['contact_name']}** ({d['company'] or 'No Company'}) — `{d['deal_type']}` via `{d['channel']}`")
                st.caption(
                    f"GPU: **{d['gpu_model'] or '-'}** | Qty: **{d['quantity'] or '-'}** | "
                    f"Price: **{d['price_info'] or '-'}** | Region: **{d['region'] or '-'}**"
                )
                if d["timeline"]:
                    st.caption(f"Timeline: {d['timeline']} • Updated: {d['updated_at']}")
                if d["summary"]:
                    st.write(d["summary"])

                sc1, sc2, sc3 = st.columns([2.2, 1, 0.8])
                cur_idx = DEAL_STAGES.index(d["stage"]) if d["stage"] in DEAL_STAGES else 0
                new_stage = sc1.selectbox(
                    "Stage",
                    DEAL_STAGES,
                    index=cur_idx,
                    key=f"stage_{d['id']}",
                    label_visibility="collapsed",
                )
                if sc2.button("Update", key=f"upd_{d['id']}", use_container_width=True):
                    update_deal(d["id"], {"stage": new_stage})
                    st.toast("Stage updated!")
                    st.rerun()
                if sc3.button("🗑️", key=f"del_{d['id']}", use_container_width=True):
                    delete_deal(d["id"])
                    st.rerun()

    with col_up:
        render_deal_column("🔵 Upstream (Suppliers & Capacity)", "upstream")
    with col_down:
        render_deal_column("🟢 Downstream (Buyers & RFQs)", "downstream")

# ---------------- TAB 4: WEEKLY LINKEDIN POSTS ----------------
with tab4:
    st.subheader("Weekly LinkedIn Lead-Gen Post Generator")
    st.caption("Generates 2–3 human, non-cringe LinkedIn posts using your current price list, GPU availability, and anonymized client questions.")

    lc1, lc2, lc3 = st.columns([1, 3, 1.5])
    with lc1:
        post_count = st.selectbox("How many posts?", [3, 2], index=0)
    with lc2:
        focus_topic = st.text_input(
            "Optional theme / focus this week:",
            placeholder='e.g. "EU H100 availability", "Buying vs Renting H200s", "Hardware lead times"',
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

# ---------------- TAB 5: KNOWLEDGE BASE ----------------
with tab5:
    st.subheader("Knowledge Base (Your Price Lists, SOPs & Voice Examples)")
    st.caption("Everything here is automatically read by both the Web Dashboard and your Telegram Bot.")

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
        new_fname = st.text_input("Or create a new markdown/text file:", placeholder="e.g. nda_policy.md")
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
                delete_knowledge_file(selected_file.name)
                st.rerun()
