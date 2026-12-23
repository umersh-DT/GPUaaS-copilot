"""Generate a clean, multi-tab Excel Client & Follow-Up Tracker (.xlsx) separated by Rentals, Hardware Sales, Ali's Clients, and Upstream."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from core.agent import PURCHASE_INTAKE_FORM, RENTAL_INTAKE_FORM
from core.config import BASE_DIR
from core.db import (
    DEAL_STAGES,
    KYC_STATUSES,
    NDA_STATUSES,
    get_missing_fields,
    list_deals,
)

DEFAULT_EXCEL_PATH = BASE_DIR / "GPUaaS_Client_Tracker.xlsx"

HEADER_FILL = PatternFill("solid", fgColor="1E293B")
SUBHEADER_FILL = PatternFill("solid", fgColor="334155")
ACCENT_FILL = PatternFill("solid", fgColor="EFF6FF")
GREEN_FILL = PatternFill("solid", fgColor="DCFCE7")
YELLOW_FILL = PatternFill("solid", fgColor="FEF9C3")
RED_FILL = PatternFill("solid", fgColor="FEE2E2")
BLUE_FILL = PatternFill("solid", fgColor="DBEAFE")
PURPLE_FILL = PatternFill("solid", fgColor="F3E8FF")
THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)

CLIENT_HEADERS = [
    ("ID", 6),
    ("Client / Contact", 22),
    ("Company", 22),
    ("Owner", 10),
    ("Deal Type", 13),
    ("Email / WhatsApp", 26),
    ("Vetting Status", 34),
    ("NDA Status", 15),
    ("KYC Status", 15),
    ("Stage", 18),
    ("GPU / Mandate", 28),
    ("Quantity", 22),
    ("Price / Target", 26),
    ("Commission", 14),
    ("Next Follow-Up Date", 18),
    ("Next Action", 36),
    ("Blockers", 30),
    ("Missing Info (Gaps)", 34),
    ("Region / Sites", 24),
    ("Term", 14),
    ("RFS Date", 16),
    ("Network Req", 26),
    ("Last Updated", 18),
]


def _write_client_sheet(wb: Workbook, title: str, rows: list[dict[str, Any]]) -> None:
    ws = wb.create_sheet(title=title)
    ws.row_dimensions[1].height = 26
    for col_idx, (col_title, width) in enumerate(CLIENT_HEADERS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=col_title)
        cell.fill = HEADER_FILL
        cell.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    for row_idx, d in enumerate(rows, start=2):
        gaps = get_missing_fields(d)
        vals = [
            d["id"],
            d.get("contact_name", ""),
            d.get("company", ""),
            d.get("owner") or "Umer",
            d.get("deal_type", "GPUaaS"),
            d.get("email_or_contact", ""),
            d.get("vetting_status", "Unvetted / New Inquiry"),
            d.get("nda_status", "Not Started"),
            d.get("kyc_status", "Not Started"),
            d.get("stage", "New Lead"),
            d.get("gpu_model", ""),
            d.get("quantity", ""),
            d.get("price_info", ""),
            d.get("commission_pct", ""),
            d.get("next_followup_date", ""),
            d.get("next_action", ""),
            d.get("blockers", ""),
            ", ".join(gaps) if gaps else "Complete",
            d.get("preferred_sites") or d.get("region") or "",
            d.get("contract_term", ""),
            d.get("rfs_date", ""),
            d.get("network_req", ""),
            d.get("updated_at", ""),
        ]
        ws.row_dimensions[row_idx].height = 28
        for col_idx, val in enumerate(vals, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.font = Font(name="Calibri", size=10, color="0F172A")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            cell.border = THIN_BORDER

            if col_idx == 4:  # Owner
                cell.fill = PURPLE_FILL if str(val).lower() == "ali" else BLUE_FILL
            elif col_idx == 7:  # Vetting
                s = str(val)
                cell.fill = GREEN_FILL if ("Cleared" in s or s == "Upstream Partner") else YELLOW_FILL if ("Vetted" in s or "Intake" in s) else RED_FILL
            elif col_idx == 8:  # NDA
                s = str(val)
                cell.fill = GREEN_FILL if s == "Signed" else YELLOW_FILL if "Draft" in s else RED_FILL

    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(CLIENT_HEADERS))}{max(len(rows) + 1, 2)}"

    def _add_dropdown(col_letter: str, options: list[str]) -> None:
        dv = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col_letter}2:{col_letter}200")

    _add_dropdown("D", ["Umer", "Ali"])
    _add_dropdown("E", ["GPUaaS", "Hardware", "Both"])
    _add_dropdown("H", NDA_STATUSES)
    _add_dropdown("I", KYC_STATUSES)
    _add_dropdown("J", DEAL_STAGES)


def export_to_excel(output_path: Path = DEFAULT_EXCEL_PATH) -> Path:
    """Create/refresh the formatted 6-sheet Excel Client & Follow-Up Tracker."""
    deals = list_deals()

    ali_clients = [d for d in deals if str(d.get("owner") or "Umer").strip().lower() == "ali"]
    upstream = [d for d in deals if str(d.get("side") or "").lower() == "upstream" and d not in ali_clients]
    downstream_umer = [d for d in deals if str(d.get("side") or "downstream").lower() != "upstream" and d not in ali_clients]

    rentals = [d for d in downstream_umer if str(d.get("deal_type") or "GPUaaS") in ("GPUaaS", "Both")]
    hardware = [d for d in downstream_umer if str(d.get("deal_type") or "") in ("Hardware", "Both")]

    wb = Workbook()

    # ==================== SHEET 1: DASHBOARD ====================
    ws_dash = wb.active
    ws_dash.title = "Dashboard"
    ws_dash.views.sheetView[0].showGridLines = False

    ws_dash["B2"] = "Hive Hash — GPUaaS Client & Follow-Up Dashboard"
    ws_dash["B2"].font = Font(name="Calibri", size=16, bold=True, color="0F172A")
    ws_dash["B3"] = f"Last Updated: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
    ws_dash["B3"].font = Font(name="Calibri", size=10, italic=True, color="64748B")

    kpis = [
        ("Downstream — GPU Rentals", "=COUNTA('GPU Rentals'!B2:B200)", GREEN_FILL),
        ("Downstream — Hardware Sales", "=COUNTA('Hardware Sales'!B2:B200)", ACCENT_FILL),
        ("Ali's Clients", "=COUNTA('Ali Clients'!B2:B200)", PURPLE_FILL),
        ("Upstream Partners", "=COUNTA('Upstream Partners'!B2:B200)", BLUE_FILL),
        ("Rentals — NDA Signed", '=COUNTIF(\'GPU Rentals\'!H2:H200,"Signed")', GREEN_FILL),
        ("Hardware — NDA Signed", '=COUNTIF(\'Hardware Sales\'!H2:H200,"Signed")', GREEN_FILL),
        ("Rentals — Follow-Ups Scheduled", '=COUNTIF(\'GPU Rentals\'!O2:O200,"<>")', YELLOW_FILL),
        ("Hardware — Follow-Ups Scheduled", '=COUNTIF(\'Hardware Sales\'!O2:O200,"<>")', YELLOW_FILL),
    ]

    ws_dash["B5"] = "Category / Metric"
    ws_dash["C5"] = "Count"
    for col in ("B", "C"):
        cell = ws_dash[f"{col}5"]
        cell.fill = HEADER_FILL
        cell.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="left" if col == "B" else "center", vertical="center")
        cell.border = THIN_BORDER
    ws_dash.row_dimensions[5].height = 24

    for idx, (label, formula, fill) in enumerate(kpis, start=6):
        c_lbl = ws_dash[f"B{idx}"]
        c_val = ws_dash[f"C{idx}"]
        c_lbl.value = label
        c_val.value = formula
        c_lbl.font = Font(name="Calibri", size=11, bold=True, color="1E293B")
        c_val.font = Font(name="Calibri", size=12, bold=True, color="0F172A")
        c_lbl.fill = fill
        c_val.fill = fill
        c_lbl.alignment = Alignment(horizontal="left", vertical="center")
        c_val.alignment = Alignment(horizontal="center", vertical="center")
        c_lbl.border = THIN_BORDER
        c_val.border = THIN_BORDER
        ws_dash.row_dimensions[idx].height = 22

    ws_dash.column_dimensions["A"].width = 3
    ws_dash.column_dimensions["B"].width = 36
    ws_dash.column_dimensions["C"].width = 16

    # ==================== SEPARATE CLIENT TABS ====================
    _write_client_sheet(wb, "GPU Rentals", rentals)
    _write_client_sheet(wb, "Hardware Sales", hardware)
    _write_client_sheet(wb, "Ali Clients", ali_clients)
    _write_client_sheet(wb, "Upstream Partners", upstream)

    # ==================== SHEET 6: VETTING TEMPLATES ====================
    ws_tpl = wb.create_sheet(title="Vetting Forms")
    ws_tpl["A1"] = "Standard GPU Rental Intake Form (GPUaaS)"
    ws_tpl["A1"].font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")
    ws_tpl["A1"].fill = HEADER_FILL
    ws_tpl["A2"] = RENTAL_INTAKE_FORM
    ws_tpl["A2"].alignment = Alignment(vertical="top", wrap_text=True)
    ws_tpl.row_dimensions[2].height = 310

    ws_tpl["B1"] = "Standard GPU Hardware Purchase Intake Form"
    ws_tpl["B1"].font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")
    ws_tpl["B1"].fill = SUBHEADER_FILL
    ws_tpl["B2"] = PURCHASE_INTAKE_FORM
    ws_tpl["B2"].alignment = Alignment(vertical="top", wrap_text=True)

    ws_tpl.column_dimensions["A"].width = 68
    ws_tpl.column_dimensions["B"].width = 68

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path
