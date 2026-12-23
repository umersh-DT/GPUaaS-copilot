"""Simple, Clean GPUaaS Client & Follow-Up Tracker — Separated by GPU Rentals, Hardware Sales, Ali's Clients & Upstream."""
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

# ================= PARTITION DATA & KPIs =================
deals = list_deals()
today_str = date.today().isoformat()


def _is_due(d: dict) -> bool:
    fdate = str(d.get("next_followup_date") or "").strip()
    return bool(fdate) and fdate <= today_str


ali_clients = [d for d in deals if str(d.get("owner") or "Umer").strip().lower() == "ali"]
upstream = [d for d in deals if str(d.get("side") or "").lower() == "upstream" and d not in ali_clients]
downstream_umer = [d for d in deals if str(d.get("side") or "downstream").lower() != "upstream" and d not in ali_clients]

rentals = [d for d in downstream_umer if str(d.get("deal_type") or "GPUaaS") in ("GPUaaS", "Both")]
hardware = [d for d in downstream_umer if str(d.get("deal_type") or "") in ("Hardware", "Both")]
due_list = [d for d in deals if _is_due(d)]

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("🖥️ GPU Rentals", len(rentals))
k2.metric("🔧 Hardware Sales", len(hardware))
k3.metric("👤 Ali's Clients", len(ali_clients))
k4.metric("🔵 Upstream", len(upstream))
k5.metric("⏰ Follow-Ups Due", len(due_list))

st.divider()

# ================= QUICK ADD CLIENT =================
with st.expander("➕ Quick Add Client / Follow-Up"):
    with st.form("quick_add_form", clear_on_submit=True):
        c1, c2, c3, c4, c5 = st.columns(5)
        q_name = c1.text_input("Client Name*")
        q_company = c2.text_input("Company")
        q_owner = c3.selectbox("Owner", ["Umer", "Ali"])
        q_side = c4.selectbox("Side", ["downstream", "upstream"])
        q_type = c5.selectbox("Deal Type", ["GPUaaS", "Hardware", "Both"])

        c6, c7, c8, c9 = st.columns(4)
        q_contact = c6.text_input("Email / WhatsApp")
        q_gpu = c7.text_input("GPU / Mandate", placeholder="e.g. 32x HGX B300")
        q_price = c8.text_input("Price / Target", placeholder="e.g. $5.10/GPU-hr or $275k")
        q_vet = c9.selectbox("Vetting Status", VETTING_STATUSES)

        c10, c11, c12, c13 = st.columns([1.2, 1.2, 2.2, 1.4])
        q_nda = c10.selectbox("NDA Status", NDA_STATUSES)
        q_fdate = c11.date_input("Next Follow-Up Date", value=date.today())
        q_next = c12.text_input("Next Action", placeholder="e.g. Send Rental/Purchase Intake Form")
        q_net = c13.text_input("Network Req", placeholder="InfiniBand / RoCEv2")

        if st.form_submit_button("Add Client & Sync Excel", type="primary"):
            if not q_name.strip():
                st.warning("Client Name is required.")
            else:
                add_deal(
                    {
                        "contact_name": q_name.strip(),
                        "company": q_company.strip(),
                        "owner": q_owner,
                        "side": q_side,
                        "deal_type": q_type,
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
                try:
                    export_to_excel()
                except PermissionError:
                    pass
                st.success(f"Added {q_name.strip()} and synced Excel!")
                st.rerun()

# ================= SEARCH =================
search_q = st.text_input(
    "Search",
    placeholder="Search across any tab by client, company, GPU, or next action...",
    label_visibility="collapsed",
).strip().lower()


def _filter_search(items: list[dict]) -> list[dict]:
    if not search_q:
        return items
    return [
        d for d in items
        if search_q in " ".join(
            str(d.get(k) or "") for k in ("contact_name", "company", "gpu_model", "next_action", "price_info", "blockers")
        ).lower()
    ]


def render_editable_table(items: list[dict], tab_key: str) -> None:
    filtered = _filter_search(items)
    if not filtered:
        st.info("No clients in this section yet.")
        return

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
                "Owner": d.get("owner") or "Umer",
                "Deal Type": d.get("deal_type", "GPUaaS"),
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
            "Owner": st.column_config.SelectboxColumn("Owner", options=["Umer", "Ali"], width="small"),
            "Deal Type": st.column_config.SelectboxColumn("Deal Type", options=["GPUaaS", "Hardware", "Both"], width="small"),
            "Follow-Up Date": st.column_config.DateColumn("Follow-Up Date", format="YYYY-MM-DD"),
            "Vetting Status": st.column_config.SelectboxColumn("Vetting Status", options=VETTING_STATUSES),
            "NDA": st.column_config.SelectboxColumn("NDA", options=NDA_STATUSES, width="small"),
            "KYC": st.column_config.SelectboxColumn("KYC", options=KYC_STATUSES, width="small"),
            "Stage": st.column_config.SelectboxColumn("Stage", options=DEAL_STAGES),
        },
        key=f"editor_{tab_key}",
    )

    sc1, sc2, sc3 = st.columns([1.8, 2.5, 1.2])
    with sc1:
        if st.button("💾 Save Edits & Sync Excel", key=f"save_{tab_key}", type="primary", use_container_width=True):
            for _, row in edited_df.iterrows():
                fdate_val = row["Follow-Up Date"]
                fdate_str = fdate_val.isoformat() if pd.notna(fdate_val) and hasattr(fdate_val, "isoformat") else ""
                update_deal(
                    int(row["id"]),
                    {
                        "contact_name": str(row["Client"] or "").strip(),
                        "company": str(row["Company"] or "").strip(),
                        "owner": str(row["Owner"] or "Umer").strip(),
                        "deal_type": str(row["Deal Type"] or "GPUaaS").strip(),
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
            try:
                export_to_excel()
                st.success("Saved edits and synced GPUaaS_Client_Tracker.xlsx!")
            except PermissionError:
                st.warning("Saved to database, but close GPUaaS_Client_Tracker.xlsx in Excel to refresh the file.")
            st.rerun()

    with sc2:
        del_options = {f"#{d['id']} — {d['contact_name']} ({d['company'] or '-'})": d["id"] for d in filtered}
        del_choice = st.selectbox(
            "Delete client:", ["(Select to delete)"] + list(del_options.keys()),
            key=f"del_sel_{tab_key}", label_visibility="collapsed",
        )
    with sc3:
        if st.button("🗑️ Delete", key=f"del_btn_{tab_key}", use_container_width=True) and del_choice in del_options:
            delete_deal(int(del_options[del_choice]))
            try:
                export_to_excel()
            except PermissionError:
                pass
            st.toast("Deleted client & updated Excel.")
            st.rerun()


# ================= SEPARATED TABS =================
t_rent, t_hw, t_ali, t_up, t_due = st.tabs(
    [
        f"🖥️ GPU Rentals ({len(rentals)})",
        f"🔧 Hardware Sales ({len(hardware)})",
        f"👤 Ali's Clients ({len(ali_clients)})",
        f"🔵 Upstream Partners ({len(upstream)})",
        f"⏰ Follow-Ups Due ({len(due_list)})",
    ]
)

with t_rent:
    render_editable_table(rentals, "rentals")

with t_hw:
    render_editable_table(hardware, "hardware")

with t_ali:
    st.caption("Tip: To move any client here, just change their **Owner** column to `Ali` and click Save.")
    render_editable_table(ali_clients, "ali")

with t_up:
    render_editable_table(upstream, "upstream")

with t_due:
    render_editable_table(due_list, "due")

st.caption(f"Excel file synced locally at: `{DEFAULT_EXCEL_PATH}` (Tabs: Dashboard · GPU Rentals · Hardware Sales · Ali Clients · Upstream Partners · Vetting Forms)")
