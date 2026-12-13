"""Local SQLite database for Living Client Dossiers (Upstream/Downstream), timeline logs, emails, interactions, and LinkedIn posts."""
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
                deal_type TEXT DEFAULT 'GPUaaS',
                gpu_model TEXT DEFAULT '',
                quantity TEXT DEFAULT '',
                price_info TEXT DEFAULT '',
                region TEXT DEFAULT '',
                timeline TEXT DEFAULT '',
                stage TEXT DEFAULT 'New Lead',
                vetting_status TEXT DEFAULT 'Unvetted / New Inquiry',
                nda_status TEXT DEFAULT 'Not Started',
                commission_pct TEXT DEFAULT '',
                blockers TEXT DEFAULT '',
                next_action TEXT DEFAULT '',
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

        # Safe in-place migration for existing v1 databases
        _ensure_column(conn, "deals", "email_or_contact", "TEXT DEFAULT ''")
        _ensure_column(conn, "deals", "vetting_status", "TEXT DEFAULT 'Unvetted / New Inquiry'")
        _ensure_column(conn, "deals", "nda_status", "TEXT DEFAULT 'Not Started'")
        _ensure_column(conn, "deals", "commission_pct", "TEXT DEFAULT ''")
        _ensure_column(conn, "deals", "blockers", "TEXT DEFAULT ''")
        _ensure_column(conn, "deals", "next_action", "TEXT DEFAULT ''")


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
                side, contact_name, company, email_or_contact, channel, deal_type,
                gpu_model, quantity, price_info, region, timeline,
                stage, vetting_status, nda_status, commission_pct, blockers, next_action,
                summary, raw_notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                side,
                data.get("contact_name", "Unknown Contact"),
                data.get("company", ""),
                data.get("email_or_contact", ""),
                data.get("channel", "email"),
                data.get("deal_type", "GPUaaS"),
                data.get("gpu_model", ""),
                data.get("quantity", ""),
                data.get("price_info", ""),
                data.get("region", ""),
                data.get("timeline", ""),
                data.get("stage", "New Lead"),
                data.get("vetting_status") or default_vetting,
                data.get("nda_status", "Not Started"),
                data.get("commission_pct", ""),
                data.get("blockers", ""),
                data.get("next_action", ""),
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
        "side", "contact_name", "company", "email_or_contact", "channel", "deal_type",
        "gpu_model", "quantity", "price_info", "region", "timeline",
        "stage", "vetting_status", "nda_status", "commission_pct", "blockers", "next_action",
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
    """
    Match an existing client dossier by contact_name or company (case-insensitive)
    and update non-empty fields, or create a new dossier if not found.
    Returns (deal_id, was_created).
    """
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
        notes = list_timeline_notes(int(d["id"]), limit=2)
        notes_str = " | ".join(f"[{n['created_at']}] {n['note']}" for n in notes)
        lines.append(
            f"- [ID:{d['id']} | {d['side'].upper()} | Vetting: {d.get('vetting_status', 'N/A')} | "
            f"NDA: {d.get('nda_status', 'N/A')} | Stage: {d['stage']}] "
            f"{d['contact_name']} ({d['company'] or 'N/A'}) {d.get('email_or_contact') or ''} via {d['channel']} | "
            f"{d['deal_type']} | GPU: {d['gpu_model']} x {d['quantity']} | "
            f"Price: {d['price_info']} | Commission: {d.get('commission_pct') or '-'} | "
            f"Region: {d['region']} | Timeline: {d['timeline']} | "
            f"Blockers: {d.get('blockers') or 'None'} | Next Action: {d.get('next_action') or '-'} | "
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
