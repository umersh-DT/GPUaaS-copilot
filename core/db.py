"""Local SQLite database for Living Client Dossiers, Gap Radar, WhatsApp sync state, emails, and LinkedIn posts."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from core.config import DB_PATH

VETTING_STATUSES = [
    "Unvetted / New Inquiry",
    "Intake Sent",
    "Partially Vetted",
    "Vetted — Ready for KYC/Compliance",
    "KYC & NDA Cleared — Ready for Upstream Intro",
    "Low Priority / Tire-Kicker",
    "Upstream Partner",
]

NDA_STATUSES = [
    "Not Started",
    "Draft / Sent",
    "Signed",
    "Not Required",
]

KYC_STATUSES = [
    "Not Started",
    "Sent",
    "Completed",
    "Not Required",
]

DEAL_STAGES = [
    "New Lead",
    "Vetting / Intake",
    "Qualifying",
    "NDA / KYC Pending",
    "Quoted",
    "Negotiating",
    "Active Supply",
    "Closed Won",
    "Closed Lost",
]

# Required vetting checklist fields for downstream buyers/brokers
DOWNSTREAM_CHECKLIST = [
    ("country_reg", "Company Country / Base"),
    ("preferred_sites", "Preferred Sites (from list)"),
    ("gpu_model", "GPU / Node Type"),
    ("quantity", "Quantity"),
    ("contract_term", "Contract Term"),
    ("rfs_date", "RFS Date"),
    ("network_req", "Network Requirement (IB / RoCEv2)"),
    ("intended_use", "Intended Use"),
    ("price_info", "Target Price / Budget"),
]

UPSTREAM_CHECKLIST = [
    ("region", "Site / Region"),
    ("gpu_model", "GPU / Node Type"),
    ("quantity", "Available Quantity"),
    ("price_info", "Wholesale Rate & Deposit"),
    ("rfs_date", "RFS / Availability Date"),
    ("network_req", "Network Fabric"),
]


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS deals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                side TEXT NOT NULL DEFAULT 'downstream',
                contact_name TEXT NOT NULL,
                company TEXT DEFAULT '',
                email_or_contact TEXT DEFAULT '',
                channel TEXT DEFAULT 'email',
                owner TEXT DEFAULT 'Umer',
                deal_type TEXT DEFAULT 'GPUaaS',
                gpu_model TEXT DEFAULT '',
                quantity TEXT DEFAULT '',
                price_info TEXT DEFAULT '',
                region TEXT DEFAULT '',
                timeline TEXT DEFAULT '',
                country_reg TEXT DEFAULT '',
                preferred_sites TEXT DEFAULT '',
                contract_term TEXT DEFAULT '',
                rfs_date TEXT DEFAULT '',
                network_req TEXT DEFAULT '',
                intended_use TEXT DEFAULT '',
                kyc_status TEXT DEFAULT 'Not Started',
                stage TEXT DEFAULT 'New Lead',
                vetting_status TEXT DEFAULT 'Unvetted / New Inquiry',
                nda_status TEXT DEFAULT 'Not Started',
                commission_pct TEXT DEFAULT '',
                blockers TEXT DEFAULT '',
                next_action TEXT DEFAULT '',
                next_followup_date TEXT DEFAULT '',
                summary TEXT DEFAULT '',
                raw_notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS deal_timeline (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                deal_id INTEGER NOT NULL,
                note TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (deal_id) REFERENCES deals(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sync_state (
                source_key TEXT PRIMARY KEY,
                last_line_count INTEGER DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS emails (
                uid TEXT PRIMARY KEY,
                sender TEXT NOT NULL,
                subject TEXT NOT NULL,
                date_str TEXT NOT NULL,
                body TEXT NOT NULL,
                is_demo INTEGER DEFAULT 0,
                fetched_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS interactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel TEXT NOT NULL,
                sender TEXT DEFAULT '',
                side TEXT DEFAULT 'unknown',
                original_message TEXT NOT NULL,
                analysis_json TEXT DEFAULT '{}',
                draft_reply TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS linkedin_posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                week_label TEXT NOT NULL,
                angle TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

        # Safe in-place migration for existing databases
        for col, col_def in [
            ("email_or_contact", "TEXT DEFAULT ''"),
            ("owner", "TEXT DEFAULT 'Umer'"),
            ("vetting_status", "TEXT DEFAULT 'Unvetted / New Inquiry'"),
            ("nda_status", "TEXT DEFAULT 'Not Started'"),
            ("commission_pct", "TEXT DEFAULT ''"),
            ("blockers", "TEXT DEFAULT ''"),
            ("next_action", "TEXT DEFAULT ''"),
            ("next_followup_date", "TEXT DEFAULT ''"),
            ("country_reg", "TEXT DEFAULT ''"),
            ("preferred_sites", "TEXT DEFAULT ''"),
            ("contract_term", "TEXT DEFAULT ''"),
            ("rfs_date", "TEXT DEFAULT ''"),
            ("network_req", "TEXT DEFAULT ''"),
            ("intended_use", "TEXT DEFAULT ''"),
            ("kyc_status", "TEXT DEFAULT 'Not Started'"),
        ]:
            _ensure_column(conn, "deals", col, col_def)


# ---------------- GAP RADAR ----------------

def _is_missing(val: Any) -> bool:
    s = str(val or "").strip().lower()
    return s in ("", "tbd", "unknown", "none", "n/a", "-", "not provided", "pending")


def get_missing_fields(deal: dict[str, Any]) -> list[str]:
    """Return the exact list of missing structured fields for a client dossier."""
    side = str(deal.get("side", "downstream")).lower()
    checklist = UPSTREAM_CHECKLIST if side == "upstream" else DOWNSTREAM_CHECKLIST
    missing = [label for key, label in checklist if _is_missing(deal.get(key))]

    if side != "upstream":
        if str(deal.get("nda_status", "")).strip() != "Signed":
            missing.append(f"Mutual NCNDA ({deal.get('nda_status') or 'Not Started'})")
        if str(deal.get("kyc_status", "")).strip() not in ("Completed", "Not Required"):
            missing.append(f"KYC / T1-T3 ({deal.get('kyc_status') or 'Not Started'})")
    return missing


# ---------------- WHATSAPP SYNC STATE ----------------

def get_sync_line_count(source_key: str) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT last_line_count FROM sync_state WHERE source_key = ?", (source_key,)
        ).fetchone()
    return int(row["last_line_count"]) if row else 0


def set_sync_line_count(source_key: str, line_count: int) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO sync_state (source_key, last_line_count, updated_at) VALUES (?, ?, ?)",
            (source_key, line_count, now),
        )


# ---------------- DEALS / CLIENT DOSSIERS ----------------

def list_deals(side: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if side in ("upstream", "downstream"):
            rows = conn.execute(
                "SELECT * FROM deals WHERE side = ? ORDER BY updated_at DESC, id DESC",
                (side,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM deals ORDER BY updated_at DESC, id DESC"
            ).fetchall()
    return [dict(r) for r in rows]


def get_deal(deal_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM deals WHERE id = ?", (deal_id,)).fetchone()
    return dict(row) if row else None


def find_deals(query: str) -> list[dict[str, Any]]:
    q = f"%{query.strip().lower()}%"
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM deals
            WHERE lower(contact_name) LIKE ?
               OR lower(company) LIKE ?
               OR lower(email_or_contact) LIKE ?
               OR lower(gpu_model) LIKE ?
            ORDER BY updated_at DESC, id DESC
            """,
            (q, q, q, q),
        ).fetchall()
    return [dict(r) for r in rows]


def add_deal(data: dict[str, Any], initial_timeline_note: str = "") -> int:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    side = str(data.get("side", "downstream")).lower()
    default_vetting = "Upstream Partner" if side == "upstream" else "Unvetted / New Inquiry"
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO deals (
                side, contact_name, company, email_or_contact, channel, owner, deal_type,
                gpu_model, quantity, price_info, region, timeline,
                country_reg, preferred_sites, contract_term, rfs_date, network_req, intended_use, kyc_status,
                stage, vetting_status, nda_status, commission_pct, blockers, next_action, next_followup_date,
                summary, raw_notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                side,
                data.get("contact_name", "Unknown Contact"),
                data.get("company", ""),
                data.get("email_or_contact", ""),
                data.get("channel", "email"),
                data.get("owner", "Umer") or "Umer",
                data.get("deal_type", "GPUaaS"),
                data.get("gpu_model", ""),
                data.get("quantity", ""),
                data.get("price_info", ""),
                data.get("region", ""),
                data.get("timeline", ""),
                data.get("country_reg", ""),
                data.get("preferred_sites", ""),
                data.get("contract_term", ""),
                data.get("rfs_date", ""),
                data.get("network_req", ""),
                data.get("intended_use", ""),
                data.get("kyc_status", "Not Started"),
                data.get("stage", "New Lead"),
                data.get("vetting_status") or default_vetting,
                data.get("nda_status", "Not Started"),
                data.get("commission_pct", ""),
                data.get("blockers", ""),
                data.get("next_action", ""),
                data.get("next_followup_date", ""),
                data.get("summary", ""),
                data.get("raw_notes", ""),
                now,
                now,
            ),
        )
        deal_id = int(cur.lastrowid)
        if initial_timeline_note.strip():
            conn.execute(
                "INSERT INTO deal_timeline (deal_id, note, created_at) VALUES (?, ?, ?)",
                (deal_id, initial_timeline_note.strip(), now),
            )
        return deal_id


def update_deal(deal_id: int, updates: dict[str, Any], timeline_note: str = "") -> None:
    allowed = {
        "side", "contact_name", "company", "email_or_contact", "channel", "owner", "deal_type",
        "gpu_model", "quantity", "price_info", "region", "timeline",
        "country_reg", "preferred_sites", "contract_term", "rfs_date", "network_req", "intended_use", "kyc_status",
        "stage", "vetting_status", "nda_status", "commission_pct", "blockers", "next_action", "next_followup_date",
        "summary", "raw_notes",
    }
    filtered = {k: v for k, v in updates.items() if k in allowed and v is not None}
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_conn() as conn:
        if filtered:
            filtered["updated_at"] = now
            cols = ", ".join(f"{k} = ?" for k in filtered)
            vals = list(filtered.values()) + [deal_id]
            conn.execute(f"UPDATE deals SET {cols} WHERE id = ?", vals)
        if timeline_note.strip():
            conn.execute(
                "INSERT INTO deal_timeline (deal_id, note, created_at) VALUES (?, ?, ?)",
                (deal_id, timeline_note.strip(), now),
            )


def delete_deal(deal_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM deal_timeline WHERE deal_id = ?", (deal_id,))
        conn.execute("DELETE FROM deals WHERE id = ?", (deal_id,))


def add_timeline_note(deal_id: int, note: str) -> None:
    if not note.strip():
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO deal_timeline (deal_id, note, created_at) VALUES (?, ?, ?)",
            (deal_id, note.strip(), now),
        )
        conn.execute("UPDATE deals SET updated_at = ? WHERE id = ?", (now, deal_id))


def list_timeline_notes(deal_id: int, limit: int = 10) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM deal_timeline WHERE deal_id = ? ORDER BY id DESC LIMIT ?",
            (deal_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def upsert_client_dossier(proposal: dict[str, Any], timeline_note: str = "") -> tuple[int, bool]:
    """Match an existing dossier by contact_name (or company if contact_name blank), update non-empty fields, or create."""
    contact = str(proposal.get("contact_name", "")).strip()
    company = str(proposal.get("company", "")).strip()
    existing_id: int | None = None

    if contact and contact.lower() not in ("unknown", "unknown contact"):
        with get_conn() as conn:
            row = conn.execute(
                "SELECT id FROM deals WHERE lower(contact_name) LIKE ? ORDER BY updated_at DESC LIMIT 1",
                (f"%{contact.lower()}%",),
            ).fetchone()
            if row:
                existing_id = int(row["id"])
    elif company:
        matches = find_deals(company)
        if matches:
            existing_id = int(matches[0]["id"])

    if existing_id is not None:
        clean_updates = {k: v for k, v in proposal.items() if isinstance(v, str) and v.strip()}
        update_deal(existing_id, clean_updates, timeline_note=timeline_note)
        return existing_id, False

    new_id = add_deal(proposal, initial_timeline_note=timeline_note)
    return new_id, True


def format_deals_for_prompt() -> str:
    deals = list_deals()
    if not deals:
        return "No active upstream or downstream client dossiers logged yet."
    lines: list[str] = []
    for d in deals:
        missing = get_missing_fields(d)
        notes = list_timeline_notes(int(d["id"]), limit=2)
        notes_str = " | ".join(f"[{n['created_at']}] {n['note']}" for n in notes)
        lines.append(
            f"- [ID:{d['id']} | {d['side'].upper()} | Vetting: {d.get('vetting_status', 'N/A')} | "
            f"NDA: {d.get('nda_status', 'N/A')} | KYC: {d.get('kyc_status', 'Not Started')} | Stage: {d['stage']}] "
            f"{d['contact_name']} ({d['company'] or 'N/A'}) {d.get('email_or_contact') or ''} | "
            f"{d['deal_type']} | Country: {d.get('country_reg') or 'MISSING'} | "
            f"Preferred Sites: {d.get('preferred_sites') or 'MISSING'} | "
            f"GPU: {d['gpu_model'] or 'MISSING'} x {d['quantity'] or 'MISSING'} | "
            f"Term: {d.get('contract_term') or 'MISSING'} | RFS: {d.get('rfs_date') or 'MISSING'} | "
            f"Network: {d.get('network_req') or 'MISSING'} | Use: {d.get('intended_use') or 'MISSING'} | "
            f"Price: {d['price_info'] or 'MISSING'} | Comm: {d.get('commission_pct') or '-'} | "
            f"Blockers: {d.get('blockers') or 'None'} | Next: {d.get('next_action') or '-'} | "
            f"MISSING GAPS: {', '.join(missing) if missing else 'None'} | "
            f"Summary: {d['summary']}"
            + (f" | Recent Log: {notes_str}" if notes_str else "")
        )
    return "\n".join(lines)


# ---------------- EMAILS ----------------

def save_emails(emails: list[dict[str, Any]]) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_conn() as conn:
        for e in emails:
            conn.execute(
                """
                INSERT OR REPLACE INTO emails (uid, sender, subject, date_str, body, is_demo, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(e["uid"]),
                    e.get("sender", "Unknown"),
                    e.get("subject", "(No Subject)"),
                    e.get("date_str", now),
                    e.get("body", ""),
                    1 if e.get("is_demo") else 0,
                    now,
                ),
            )


def list_emails(limit: int = 30) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM emails ORDER BY is_demo ASC, fetched_at DESC, uid DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def clear_demo_emails() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM emails WHERE is_demo = 1")


# ---------------- INTERACTIONS ----------------

def log_interaction(
    channel: str,
    sender: str,
    side: str,
    original_message: str,
    analysis: dict[str, Any],
    draft_reply: str,
) -> int:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO interactions (channel, sender, side, original_message, analysis_json, draft_reply, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                channel,
                sender,
                side,
                original_message,
                json.dumps(analysis, ensure_ascii=False),
                draft_reply,
                now,
            ),
        )
        return int(cur.lastrowid)


def list_recent_interactions(limit: int = 15) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM interactions ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------- LINKEDIN POSTS ----------------

def save_linkedin_posts(week_label: str, posts: list[dict[str, str]]) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_conn() as conn:
        for p in posts:
            conn.execute(
                """
                INSERT INTO linkedin_posts (week_label, angle, content, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (week_label, p.get("angle", "General"), p.get("content", ""), now),
            )


def list_linkedin_posts(limit: int = 20) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM linkedin_posts ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def delete_linkedin_post(post_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM linkedin_posts WHERE id = ?", (post_id,))
