"""Simple, Clean 1-Page GPUaaS Client & Follow-Up Tracker (Excel-Style Dashboard)."""
from __future__ import annotations

from datetime import date, datetime
import pandas as pd
import streamlit as st

from core.agent import sync_webmail_to_tracker
from core.config import load_config
from core.db import (
    DEAL_STAGES,
    KYC_STATUSES,
    NDA_STATUSES,
    VETTING_STATUSES,
    add_deal,
    delete_deal,
    get_missing_fields,
    init_db,
    list_deals,
    update_deal,
)
from core.excel_tracker import DEFAULT_EXCEL_PATH, export_to_excel

st.set_page_config(
    page_title="GPUaaS Client & Follow-Up Tracker",
    page_icon="📊",
    layout="wide",
)

init_db()
config = load_config()

# ================= HEADER =================
h1, h2, h3, h4 = st.columns([2.8, 1.7, 1.1, 1.1])
with h1:
    st.title("📊 GPUaaS Client Tracker")
with h2:
    st.write("")
    if st.button("📧 Sync Webmail & Update Excel", type="primary", use_container_width=True):
        with st.spinner("Reading umer@hive-hash.com & updating clients..."):
            res = sync_webmail_to_tracker(config, limit=20)
            if not res["ok"]:
                st.error(res["error"])
            else:
                st.session_state["last_mail_sync"] = res
                st.rerun()
with h3:
    st.write("")
    if st.button("🔄 Refresh Excel", use_container_width=True):
        try:
            path = export_to_excel()
            st.toast(f"Synced to {path.name}!")
        except PermissionError:
            st.warning("Close GPUaaS_Client_Tracker.xlsx in Excel first so I can overwrite it.")
with h4:
    st.write("")
    if not DEFAULT_EXCEL_PATH.exists():
        export_to_excel()
    st.download_button(
        "📥 Download .xlsx",
        data=DEFAULT_EXCEL_PATH.read_bytes(),
        file_name="GPUaaS_Client_Tracker.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
    )

if st.session_state.get("last_mail_sync"):
    ms = st.session_state["last_mail_sync"]
    st.success(f"📧 Checked {ms['new_emails']} new email(s) · Updated {len(ms['applied'])} client(s):\n\n{ms['short_summary']}")

# ================= LOAD DATA & KPIs =================
deals = list_deals()
today_str = date.today().isoformat()


def _is_due(d: dict) -> bool:
    fdate = str(d.get("next_followup_date") or "").strip()
    return bool(fdate) and fdate <= today_str


upstream_cnt = sum(1 for d in deals if d.get("side") == "upstream")
downstream_cnt = sum(1 for d in deals if d.get("side") == "downstream")
due_cnt = sum(1 for d in deals if _is_due(d))
nda_signed_cnt = sum(1 for d in deals if d.get("nda_status") == "Signed")

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Total Clients", len(deals))
k2.metric("🔵 Upstream", upstream_cnt)
k3.metric("🟢 Downstream", downstream_cnt)
k4.metric("⏰ Follow-Ups Due", due_cnt)
k5.metric("📝 NDA Signed", nda_signed_cnt)

st.divider()

# ================= QUICK ADD CLIENT =================
with st.expander("➕ Quick Add Client / Follow-Up"):
    with st.form("quick_add_form", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        q_name = c1.text_input("Client Name*")
        q_company = c2.text_input("Company")
        q_side = c3.selectbox("Side", ["downstream", "upstream"])
        q_contact = c4.text_input("Email / WhatsApp")

        c5, c6, c7, c8 = st.columns(4)
        q_gpu = c5.text_input("GPU / Mandate", placeholder="e.g. 32x HGX B300")
        q_price = c6.text_input("Price / Target", placeholder="e.g. $5.10/GPU-hr")
        q_vet = c7.selectbox("Vetting Status", VETTING_STATUSES)
        q_nda = c8.selectbox("NDA Status", NDA_STATUSES)

        c9, c10, c11 = st.columns([1.2, 2.5, 1.5])
        q_fdate = c9.date_input("Next Follow-Up Date", value=date.today())
        q_next = c10.text_input("Next Action", placeholder="e.g. Send Rental Intake Form / Follow up on quote")
        q_net = c11.text_input("Network Req (if known)", placeholder="e.g. InfiniBand / 800G RoCEv2")

        if st.form_submit_button("Add Client & Sync Excel", type="primary"):
            if not q_name.strip():
                st.warning("Client Name is required.")
            else:
                add_deal(
                    {
                        "contact_name": q_name.strip(),
                        "company": q_company.strip(),
                        "side": q_side,
                        "email_or_contact": q_contact.strip(),
                        "gpu_model": q_gpu.strip(),
                        "price_info": q_price.strip(),
                        "vetting_status": q_vet,
                        "nda_status": q_nda,
                        "next_followup_date": q_fdate.isoformat() if q_fdate else "",
                        "next_action": q_next.strip(),
                        "network_req": q_net.strip(),
                        "stage": "Vetting / Intake" if q_side == "downstream" else "Active Supply",
                    },
                    initial_timeline_note="Added via Client Tracker.",
                )
                export_to_excel()
                st.success(f"Added {q_name.strip()} and updated Excel!")
                st.rerun()

# ================= FILTER BAR =================
f1, f2 = st.columns([2, 3])
with f1:
    view_filter = st.radio(
        "Filter:",
        ["All", "Downstream", "Upstream", "Follow-Ups Due", "Needs Vetting"],
        horizontal=True,
        label_visibility="collapsed",
    )
with f2:
    search_q = st.text_input(
        "Search",
        placeholder="Search by client, company, GPU, or next action...",
        label_visibility="collapsed",
    ).strip().lower()

filtered = deals
if view_filter == "Downstream":
    filtered = [d for d in filtered if d.get("side") == "downstream"]
elif view_filter == "Upstream":
    filtered = [d for d in filtered if d.get("side") == "upstream"]
elif view_filter == "Follow-Ups Due":
    filtered = [d for d in filtered if _is_due(d)]
elif view_filter == "Needs Vetting":
    filtered = [
        d for d in filtered
        if d.get("side") == "downstream"
        and "Cleared" not in str(d.get("vetting_status") or "")
    ]

if search_q:
    filtered = [
        d for d in filtered
        if search_q in " ".join(
            str(d.get(k) or "") for k in ("contact_name", "company", "gpu_model", "next_action", "price_info", "blockers")
        ).lower()
    ]

# ================= EDITABLE EXCEL-STYLE TABLE =================
if not filtered:
    st.info("No clients match this filter.")
else:
    rows = []
    for d in filtered:
        gaps = get_missing_fields(d)
        raw_date = str(d.get("next_followup_date") or "").strip()
        parsed_date = None
        if raw_date:
            try:
                parsed_date = datetime.strptime(raw_date[:10], "%Y-%m-%d").date()
            except ValueError:
                parsed_date = None

        rows.append(
            {
                "id": int(d["id"]),
                "Client": d.get("contact_name", ""),
                "Company": d.get("company", ""),
                "Side": d.get("side", "downstream"),
                "Follow-Up Date": parsed_date,
                "Next Action": d.get("next_action", ""),
                "Vetting Status": d.get("vetting_status", "Unvetted / New Inquiry"),
                "NDA": d.get("nda_status", "Not Started"),
                "KYC": d.get("kyc_status", "Not Started"),
                "Stage": d.get("stage", "New Lead"),
                "GPU / Mandate": d.get("gpu_model", ""),
                "Price / Target": d.get("price_info", ""),
                "Network Req": d.get("network_req", ""),
                "Blockers": d.get("blockers", ""),
                "Missing Info": ", ".join(gaps) if gaps else "Complete",
            }
        )

    df = pd.DataFrame(rows)
    edited_df = st.data_editor(
        df,
        use_container_width=True,
        hide_index=True,
        num_rows="fixed",
        disabled=["id", "Missing Info"],
        column_config={
            "id": st.column_config.NumberColumn("ID", width="small"),
            "Side": st.column_config.SelectboxColumn("Side", options=["downstream", "upstream"], width="small"),
            "Follow-Up Date": st.column_config.DateColumn("Follow-Up Date", format="YYYY-MM-DD"),
            "Vetting Status": st.column_config.SelectboxColumn("Vetting Status", options=VETTING_STATUSES),
            "NDA": st.column_config.SelectboxColumn("NDA", options=NDA_STATUSES, width="small"),
            "KYC": st.column_config.SelectboxColumn("KYC", options=KYC_STATUSES, width="small"),
            "Stage": st.column_config.SelectboxColumn("Stage", options=DEAL_STAGES),
        },
        key="client_table_editor",
    )

    sc1, sc2, sc3 = st.columns([1.8, 2.5, 1.2])
    with sc1:
        if st.button("💾 Save Edits & Sync Excel", type="primary", use_container_width=True):
            for _, row in edited_df.iterrows():
                fdate_val = row["Follow-Up Date"]
                fdate_str = fdate_val.isoformat() if pd.notna(fdate_val) and hasattr(fdate_val, "isoformat") else ""
                update_deal(
                    int(row["id"]),
                    {
                        "contact_name": str(row["Client"] or "").strip(),
                        "company": str(row["Company"] or "").strip(),
                        "side": str(row["Side"] or "downstream").strip(),
                        "next_followup_date": fdate_str,
                        "next_action": str(row["Next Action"] or "").strip(),
                        "vetting_status": str(row["Vetting Status"] or "").strip(),
                        "nda_status": str(row["NDA"] or "").strip(),
                        "kyc_status": str(row["KYC"] or "").strip(),
                        "stage": str(row["Stage"] or "").strip(),
                        "gpu_model": str(row["GPU / Mandate"] or "").strip(),
                        "price_info": str(row["Price / Target"] or "").strip(),
                        "network_req": str(row["Network Req"] or "").strip(),
                        "blockers": str(row["Blockers"] or "").strip(),
                    },
                )
            export_to_excel()
            st.success("Saved all edits and synced GPUaaS_Client_Tracker.xlsx!")
            st.rerun()

    with sc2:
        del_options = {f"#{d['id']} — {d['contact_name']} ({d['company'] or '-'})": d["id"] for d in deals}
        del_choice = st.selectbox("Delete a client:", ["(Select to delete)"] + list(del_options.keys()), label_visibility="collapsed")
    with sc3:
        if st.button("🗑️ Delete", use_container_width=True) and del_choice in del_options:
            delete_deal(int(del_options[del_choice]))
            export_to_excel()
            st.toast("Deleted client & updated Excel.")
            st.rerun()

st.caption(f"Excel file saved locally at: `{DEFAULT_EXCEL_PATH}`")
