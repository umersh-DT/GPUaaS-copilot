"""Local SQLite database for deals (Upstream/Downstream), emails, interactions, and LinkedIn posts."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from core.config import DB_PATH


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS deals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                side TEXT NOT NULL DEFAULT 'downstream',
                contact_name TEXT NOT NULL,
                company TEXT DEFAULT '',
                channel TEXT DEFAULT 'email',
                deal_type TEXT DEFAULT 'GPUaaS',
                gpu_model TEXT DEFAULT '',
                quantity TEXT DEFAULT '',
                price_info TEXT DEFAULT '',
                region TEXT DEFAULT '',
                timeline TEXT DEFAULT '',
                stage TEXT DEFAULT 'New Lead',
                summary TEXT DEFAULT '',
                raw_notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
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

        # Seed two starter examples only on first run so the dashboard isn't blank
        count = conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
        if count == 0:
            now = datetime.now().strftime("%Y-%m-%d %H:%M")
            conn.executemany(
                """
                INSERT INTO deals (
                    side, contact_name, company, channel, deal_type,
                    gpu_model, quantity, price_info, region, timeline,
                    stage, summary, raw_notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        "upstream",
                        "Daniel (Example Supplier)",
                        "NordicDC Compute",
                        "email",
                        "GPUaaS",
                        "H100 80GB SXM5",
                        "32 GPUs (4 nodes)",
                        "$1.95/GPU-hr wholesale",
                        "EU (Sweden)",
                        "Available next week",
                        "Active Supply",
                        "32x H100 SXM5 with InfiniBand available on 3-6 month terms. Reseller protection available under NCNDA.",
                        "Sample upstream record — edit or delete anytime.",
                        now,
                        now,
                    ),
                    (
                        "downstream",
                        "Alex (Example Buyer)",
                        "NovaLabs AI",
                        "whatsapp",
                        "GPUaaS",
                        "H100 SXM5",
                        "16-32 GPUs",
                        "Target ~$2.30/GPU-hr",
                        "EU or US-East",
                        "Needs start in 10 days",
                        "NDA Pending",
                        "Looking for 16-32x H100 SXM5 for 6-month training run. Waiting on mutual NDA before sharing DC specs.",
                        "Sample downstream record — edit or delete anytime.",
                        now,
                        now,
                    ),
                ],
            )


# ---------------- DEALS ----------------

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


def add_deal(data: dict[str, Any]) -> int:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO deals (
                side, contact_name, company, channel, deal_type,
                gpu_model, quantity, price_info, region, timeline,
                stage, summary, raw_notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("side", "downstream").lower(),
                data.get("contact_name", "Unknown Contact"),
                data.get("company", ""),
                data.get("channel", "email"),
                data.get("deal_type", "GPUaaS"),
                data.get("gpu_model", ""),
                data.get("quantity", ""),
                data.get("price_info", ""),
                data.get("region", ""),
                data.get("timeline", ""),
                data.get("stage", "New Lead"),
                data.get("summary", ""),
                data.get("raw_notes", ""),
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def update_deal(deal_id: int, updates: dict[str, Any]) -> None:
    allowed = {
        "side", "contact_name", "company", "channel", "deal_type",
        "gpu_model", "quantity", "price_info", "region", "timeline",
        "stage", "summary", "raw_notes",
    }
    filtered = {k: v for k, v in updates.items() if k in allowed}
    if not filtered:
        return
    filtered["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    cols = ", ".join(f"{k} = ?" for k in filtered)
    vals = list(filtered.values()) + [deal_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE deals SET {cols} WHERE id = ?", vals)


def delete_deal(deal_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM deals WHERE id = ?", (deal_id,))


def format_deals_for_prompt() -> str:
    deals = list_deals()
    if not deals:
        return "No active upstream or downstream deals logged yet."
    lines: list[str] = []
    for d in deals:
        lines.append(
            f"- [ID:{d['id']} | {d['side'].upper()} | Stage: {d['stage']}] "
            f"{d['contact_name']} ({d['company'] or 'N/A'}) via {d['channel']} | "
            f"{d['deal_type']} | GPU: {d['gpu_model']} x {d['quantity']} | "
            f"Price: {d['price_info']} | Region: {d['region']} | Timeline: {d['timeline']} | "
            f"Summary: {d['summary']}"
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
