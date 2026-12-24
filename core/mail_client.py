"""Read-only IMAP webmail client for hive-hash domain + demo mode emails."""
from __future__ import annotations

import re
from typing import Any
from imap_tools import MailBox, AND

from core.config import AppConfig
from core.db import save_emails


def fetch_imap_emails(config: AppConfig, limit: int = 15) -> tuple[list[dict[str, Any]], str | None]:
    """
    Connect to webmail via IMAP in read-only fashion (mark_seen=False)
    and fetch the most recent emails.
    Returns (emails, error_message).
    """
    if not config.imap_host or not config.imap_user or not config.imap_password:
        return [], "IMAP credentials are not configured yet. Add IMAP_HOST, IMAP_USER, and IMAP_PASSWORD in Settings or .env."

    fetched: list[dict[str, Any]] = []
    try:
        with MailBox(config.imap_host, port=config.imap_port).login(
            config.imap_user, config.imap_password, initial_folder=config.imap_folder
        ) as mailbox:
            for msg in mailbox.fetch(AND(all=True), limit=limit, reverse=True, mark_seen=False):
                body = (msg.text or "").strip()
                if not body and msg.html:
                    body = re.sub(r"<[^>]+>", " ", msg.html)
                    body = re.sub(r"\s+", " ", body).strip()

                sender_str = msg.from_ or "Unknown"
                if msg.from_values and msg.from_values.name:
                    sender_str = f"{msg.from_values.name} <{msg.from_values.email}>"

                to_str = ", ".join(msg.to or [])
                cc_str = ", ".join(msg.cc or [])
                header_prefix = ""
                if to_str:
                    header_prefix += f"To: {to_str}\n"
                if cc_str:
                    header_prefix += f"CC: {cc_str}\n"
                if header_prefix:
                    body = f"{header_prefix}\n{body}"

                fetched.append(
                    {
                        "uid": str(msg.uid),
                        "sender": sender_str,
                        "subject": msg.subject or "(No Subject)",
                        "date_str": msg.date.strftime("%Y-%m-%d %H:%M") if msg.date else "",
                        "body": body[:8000],
                        "is_demo": False,
                    }
                )
        if fetched:
            save_emails(fetched)
        return fetched, None
    except Exception as exc:
        return [], f"IMAP connection failed: {exc}"


def load_demo_emails() -> list[dict[str, Any]]:
    """Load realistic GPUaaS & GPU hardware sample emails for immediate testing."""
    demos = [
        {
            "uid": "demo-101",
            "sender": "Marcus Vance <marcus@aetherlabs.ai>",
            "subject": "RFQ: 32x H100 SXM5 Cluster for 6-Month Training Run",
            "date_str": "2026-12-12 09:40",
            "body": (
                "Hi Umer,\n\n"
                "We saw your profile and heard you supply H100 clusters. We're kicking off a new foundation model "
                "training run in about two weeks and need 32x H100 80GB SXM5 with InfiniBand, ideally in Europe.\n\n"
                "What's your best rate for a 6-month commitment, and which data center is it hosted in?\n\n"
                "Thanks,\nMarcus"
            ),
            "is_demo": True,
        },
        {
            "uid": "demo-102",
            "sender": "Elena Rostova <elena@eu-datacenter-partners.com>",
            "subject": "Updated Partner Availability — H200 SXM & 8x H100 HGX Stock",
            "date_str": "2026-12-12 08:15",
            "body": (
                "Hi Umer,\n\n"
                "Quick weekly update from our side:\n"
                "1. We just freed up 16x H200 SXM (2 nodes, InfiniBand) in Frankfurt — wholesale partner rate is $2.70/GPU-hr on a 3-month minimum.\n"
                "2. Also have 4x new Supermicro 8x H100 HGX servers ready to ship in 2 weeks at $252k FOB Netherlands.\n\n"
                "Let me know if you have any active buyers for either.\n\n"
                "Best,\nElena"
            ),
            "is_demo": True,
        },
        {
            "uid": "demo-103",
            "sender": "Tariq Al-Mansoor <tariq@gulfcompute.io>",
            "subject": "Buying 2x 8x H100 HGX Servers — Delivery to UAE",
            "date_str": "2026-12-11 17:20",
            "body": (
                "Hello,\n\n"
                "We are looking to purchase two 8x H100 HGX servers (new, sealed with warranty) delivered DDP Dubai. "
                "Can you share availability, lead time, and indicative pricing?\n\n"
                "Regards,\nTariq"
            ),
            "is_demo": True,
        },
    ]
    save_emails(demos)
    return demos
