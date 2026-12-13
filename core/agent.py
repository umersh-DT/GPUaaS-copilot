"""Gemini AI Deal-Desk Brain for GPUaaS & GPU Hardware Sales (v2)."""
from __future__ import annotations

import json
from typing import Any
from google import genai
from google.genai import types

from core.config import AppConfig
from core.db import format_deals_for_prompt, list_emails, list_recent_interactions
from core.knowledge import load_all_knowledge

RENTAL_INTAKE_FORM = """Hi, thanks for your interest in GPU rental. To check availability at the shortlisted sites, please fill in the details below and send them back.

Company details (optional at this stage):
Full name:
Company name:
Email / WhatsApp:

Company location:
Country where the company is registered:
Country where you are based:

Rental requirements:
Top 2–3 preferred sites from my list:
Rental term (e.g. 3–5 years):
GPU/node type and quantity:
RFS (ready for service) date:
Network requirements (if known):
Intended use (AI training, inference, cloud, etc.):

Once availability is confirmed, I'll send you the KYC and compliance forms to complete."""

PURCHASE_INTAKE_FORM = """Hi, thanks for your interest in purchasing GPU hardware. To check availability and start approvals, please fill in the details below and send them back.

Company details (optional at this stage):
Full name:
Company name:
Email / WhatsApp:

Company location:
Country where the company is registered:
Country where you are based:

Purchase requirements:
Top 2–3 preferred sites from my list:
Hosting term (e.g. 3–5 years):
GPU/node type and quantity:
RFS (ready for service) date:
Network requirements (if known):
Intended use (AI training, inference, cloud, etc.):

Nvidia details (optional, but speeds up approval significantly):
Existing Nvidia Opportunity number:
Nvidia rep name and contact:

Once availability is confirmed, I'll send you the KYC and compliance forms to complete."""


def _get_client(config: AppConfig) -> genai.Client:
    if not config.gemini_api_key or config.gemini_api_key == "your_gemini_api_key_here":
        raise ValueError(
            "GEMINI_API_KEY is not set yet. Get a free API key from https://aistudio.google.com/apikey "
            "and save it in Settings or your .env file."
        )
    return genai.Client(api_key=config.gemini_api_key)


def _strip_json_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def analyze_and_draft_reply(
    config: AppConfig,
    channel: str,
    sender: str,
    subject: str,
    message_text: str,
    side_hint: str = "auto",
    custom_instruction: str = "",
    bite_sized_whatsapp: bool = True,
) -> dict[str, Any]:
    """
    Deal-Desk analysis of an incoming Email / WhatsApp / LinkedIn message.
    Evaluates Vetting Gate, Tactical Action (Reply Now vs Wait/Check Upstream vs NDA Gate),
    Commercial/Commission Math, Risk Radar, Humanized Reply (+ bite-sized WA messages),
    and proposed Living Client Dossier update.
    """
    client = _get_client(config)
    knowledge = load_all_knowledge()
    deals_context = format_deals_for_prompt()

    system_prompt = f"""You are a sharp, senior GPUaaS & GPU Hardware Deal-Desk Partner for {config.user_name} ({config.company_name} / Idealogix Technologies DMCC).

CRITICAL OPERATING PRINCIPLES:
1. **STRATEGY FIRST, DRAFT SECOND:** Before writing a reply, decide the right tactical move:
   - "VETTING_GATE": Downstream buyer or broker has NOT completed our standard Rental or Purchase intake requirements (e.g., fishing for sites/suppliers without sharing top 2-3 sites from our list, GPU qty, term, RFS date, country, intended use). NEVER recommend introducing them to an upstream partner until vetted! Include the exact Standard Rental or Purchase Intake Form from the playbook (or ask concisely for the missing fields).
   - "WAIT_CHECK_UPSTREAM": Buyer asked about live availability, carve-out, financing/deposit structure, or technical fabric (InfiniBand vs RoCEv2) that we haven't confirmed with upstream (Pete / EdgeVana / Muji) yet. Tell {config.user_name} to check upstream FIRST, and also provide a quick copy-ready message to send upstream in `upstream_check_draft`.
   - "NDA_RISK_GATE": Client is asking for DC locations, operator identity, or formal allocation proof before Mutual NCNDA + KYC are completed. Gate politely behind Mutual NCNDA & KYC.
   - "REPLY_NOW": All facts are verified and it's safe to respond directly.
2. **COMMERCIAL & COMMISSION MATH (INTERNAL ONLY):**
   - Check the latest Excel price sheets in the Knowledge Base to see if requested GPUs/sites exist.
   - Apply commission/markup math accurately when relevant (e.g., 5% or 2% on top of upstream rate) and explain the math in `commercial_math`.
   - NEVER expose upstream supplier names, raw wholesale rates, or internal financing friction (e.g., never say "hard to finance") inside `draft_reply`.
3. **HUMANIZED, NON-AI WRITING:**
   - STRICTLY NO AI clichés ("I hope this email finds you well", "Delighted to assist", "Thank you for reaching out", "Please do not hesitate").
   - WhatsApp: ultra-natural, concise, conversational. If `bite_sized_whatsapp` is true and channel is whatsapp, ALSO split the reply into 2-3 short consecutive WhatsApp messages in `bite_sized_messages` (unless sending the full standard intake form, in which case keep the intake form intact as 1 clean message).
   - Email: crisp, commercial, short paragraphs, clean sign-off.
   - LinkedIn: friendly, brief, low-pressure.

Return ONLY valid JSON matching this exact schema:
{{
  "tactical_action": "REPLY_NOW" | "VETTING_GATE" | "WAIT_CHECK_UPSTREAM" | "NDA_RISK_GATE",
  "tactical_reason": "1-2 direct sentences advising Umer what to do first and why",
  "side": "upstream" | "downstream" | "other",
  "deal_type": "GPUaaS" | "Hardware" | "Both" | "Other",
  "vetting_status": "Unvetted / New Inquiry" | "Intake Sent" | "Partially Vetted" | "Vetted — Ready for KYC/Compliance" | "KYC & NDA Cleared — Ready for Upstream Intro" | "Low Priority / Tire-Kicker" | "Upstream Partner",
  "missing_vetting_fields": ["list of missing intake fields, or empty list if vetted/upstream"],
  "nda_status": "Not Started" | "Draft / Sent" | "Signed" | "Not Required",
  "contact_name": "string",
  "company": "string",
  "email_or_contact": "string",
  "gpu_model": "string",
  "quantity": "string",
  "price_info": "string",
  "commission_pct": "string",
  "region": "string",
  "timeline": "string",
  "suggested_stage": "New Lead" | "Vetting / Intake" | "Qualifying" | "NDA / KYC Pending" | "Quoted" | "Negotiating" | "Active Supply" | "Closed Won" | "Closed Lost",
  "blockers": "string",
  "next_action": "string",
  "summary": "2-3 concise sentences explaining what they want or offered",
  "commercial_math": "Price-list check + commission/margin math for Umer's eyes ONLY",
  "risk_radar": "Any broker-fishing, NDA loophole, circumvention, or unallocated-capacity warning for Umer's eyes ONLY",
  "sop_guidance": "Exact next SOP / vetting / compliance step",
  "matching_context": "Relevant Upstream <-> Downstream match from active dossiers (for Umer only)",
  "draft_reply": "Complete ready-to-copy humanized reply (if VETTING_GATE for a new inquiry, use the verbatim standard Rental or Purchase intake form)",
  "bite_sized_messages": ["Optional list of 2-3 short natural WhatsApp messages to send one by one"],
  "upstream_check_draft": "If WAIT_CHECK_UPSTREAM, a short ready-to-copy message Umer can send to Pete/upstream first; otherwise empty string",
  "dossier_update_note": "1 short timestamp-ready log line summarizing this interaction for the client's dossier"
}}
"""

    user_prompt = f"""=== KNOWLEDGE BASE (DEAL-DESK PLAYBOOK, EXCEL PRICE LISTS, KYC & T1-T3 COMPLIANCE, VOICE) ===
{knowledge}

=== ACTIVE LIVING CLIENT DOSSIERS ===
{deals_context}

=== INCOMING MESSAGE ===
Channel: {channel}
Bite-sized WhatsApp mode requested: {bite_sized_whatsapp}
Side Hint from user: {side_hint}
Sender: {sender or 'Unknown'}
Subject: {subject or '(None)'}
Extra instruction from {config.user_name}: {custom_instruction or 'None'}

Message:
{message_text}
"""

    response = client.models.generate_content(
        model=config.gemini_model,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.4,
            response_mime_type="application/json",
        ),
    )

    raw = _strip_json_fences(response.text or "{}")
    return json.loads(raw)


def refine_reply(
    config: AppConfig,
    channel: str,
    original_message: str,
    current_draft: str,
    user_feedback: str,
) -> str:
    """Revise a draft reply based on quick human feedback."""
    client = _get_client(config)
    knowledge = load_all_knowledge()

    system_prompt = f"""You are editing a {channel.upper()} reply for {config.user_name} ({config.company_name}, GPUaaS & GPU Hardware sales).
Apply the user's requested edit while keeping the reply completely natural, concise, and human (zero AI clichés).
Follow the Deal-Desk Playbook and voice examples from the Knowledge Base.
Return ONLY the revised reply text — no intro, no explanation, no quotes around it."""

    prompt = f"""=== KNOWLEDGE BASE ===
{knowledge}

=== ORIGINAL CLIENT MESSAGE ===
{original_message}

=== CURRENT DRAFT ===
{current_draft}

=== {config.user_name.upper()}'S EDIT INSTRUCTION ===
{user_feedback}
"""

    response = client.models.generate_content(
        model=config.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.45,
        ),
    )
    return (response.text or "").strip()


def generate_master_report(config: AppConfig) -> str:
    """Generate an executive Deal-Desk Master Status Report across all active clients."""
    client = _get_client(config)
    knowledge = load_all_knowledge()
    deals_context = format_deals_for_prompt()
    emails = list_emails(limit=10)
    interactions = list_recent_interactions(limit=10)

    email_digest = "\n".join(
        f"- [{e['date_str']}] {e['sender']} | {e['subject']}" for e in emails
    ) or "No recent synced emails."

    inter_digest = "\n".join(
        f"- [{i['created_at']} | {i['channel']} | {i['side']}] {i['sender']}: {i['original_message'][:180]}"
        for i in interactions
    ) or "No recent logged interactions."

    system_prompt = f"""You are {config.user_name}'s GPUaaS Deal-Desk Partner at {config.company_name} / Idealogix Technologies DMCC.
Produce a sharp, scannable **Executive Deal-Desk Status Report** covering every active partner and deal.

Structure it cleanly with:
1. **🔵 Upstream Supply Snapshot** (Pete/EdgeVana, Muji — live offers, deposits, margins)
2. **🟢 Cleared / Active Downstream Deals** (Client, Mandate, Price/Commission, NDA & Vetting Status, Blockers, Next Action)
3. **🟡 Vetting / Intake & NDA Pipeline** (Who is still Unvetted / Partially Vetted / Waiting on NCNDA or KYC — clearly mark DO NOT INTRODUCE TO UPSTREAM yet)
4. **🎯 Top 3 Priority Moves Right Now** (Actionable, ordered by revenue impact)

Be factual—never invent prices or deals not present in the dossiers/knowledge base. Keep formatting clean and readable on both desktop and Telegram mobile."""

    prompt = f"""=== LIVING CLIENT DOSSIERS ===
{deals_context}

=== RECENT SYNCED EMAILS ===
{email_digest}

=== RECENT LOGGED INTERACTIONS ===
{inter_digest}

=== DEAL-DESK PLAYBOOK & PARTNER NOTES ===
{knowledge[:18000]}
"""

    response = client.models.generate_content(
        model=config.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.3,
        ),
    )
    return (response.text or "").strip()


def review_document(
    config: AppConfig,
    filename: str,
    document_text: str,
    user_note: str = "",
) -> dict[str, Any]:
    """
    Review an incoming NCNDA/MNDA (.docx/.pdf) or supplier/buyer quote sheet
    against Hive Hash / Idealogix's Deal-Desk Playbook and broker-protection rules.
    """
    client = _get_client(config)
    knowledge = load_all_knowledge()

    system_prompt = f"""You are {config.user_name}'s commercial & legal-risk deal-desk reviewer for {config.company_name} / Idealogix Technologies DMCC (GPUaaS & GPU Hardware brokerage).
Review the uploaded document (NCNDA, MNDA, KYC, Compliance doc, or Supplier/Buyer Quote) carefully.

Check specifically for:
1. **Legal Entity & Signatory Accuracy:** Is it properly naming Idealogix Technologies DMCC (operating as Hive Hash) and Muhammad Mujahid Ali Shah (Ali) as Authorized Signatory where appropriate?
2. **Mutual Non-Circumvention & Broker Protection (for NDAs):**
   - Is it truly TWO-WAY / mutual (protects BOTH our upstream suppliers and their downstream buyers)?
   - Non-circumvention duration (12–24 months standard)?
   - Any weak liability cap that lets someone pay a tiny penalty to circumvent us?
   - Does it allow or restrict sharing buyer KYC with upstream without written consent?
   - Any sneaky exclusivity, non-compete, or commitment traps?
3. **Commercial & Margin Check (for Quotes/Proposals):**
   - Deposit/prepayment terms, lead times, RFS dates, networking (InfiniBand vs RoCEv2), and how it compares to our Excel price sheets.

Return ONLY valid JSON:
{{
  "doc_category": "NCNDA / MNDA" | "Quote / Proposal" | "KYC / Compliance" | "Other",
  "verdict": "SAFE_TO_SIGN" | "NEEDS_REDLINES" | "HIGH_RISK",
  "verdict_summary": "1-2 clear sentences explaining the overall call",
  "entity_check": "Status of legal entity / signatory names in the document",
  "protections_present": ["list of good clauses/protections found"],
  "red_flags": ["list of loopholes, missing protections, or commercial risks"],
  "recommended_changes": ["exact redlines or clarifications to request"],
  "reply_draft": "Ready-to-copy, natural email/message to send back to the counterparty"
}}
"""

    prompt = f"""=== PLAYBOOK & REFERENCE CONTEXT ===
{knowledge[:25000]}

=== DOCUMENT TO REVIEW ===
Filename: {filename}
User Note: {user_note or 'None'}

Extracted Document Text:
{document_text[:45000]}
"""

    response = client.models.generate_content(
        model=config.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.25,
            response_mime_type="application/json",
        ),
    )

    raw = _strip_json_fences(response.text or "{}")
    return json.loads(raw)


def generate_weekly_linkedin_posts(
    config: AppConfig,
    count: int = 3,
    focus_topic: str = "",
) -> list[dict[str, str]]:
    """
    Generate 2-3 high-impression, lead-generating LinkedIn posts grounded in
    the user's real price lists, GPU availability, and anonymized client questions.
    Always includes https://hive-hash.com/gpu-rental.
    """
    client = _get_client(config)
    knowledge = load_all_knowledge()
    deals_context = format_deals_for_prompt()
    recent_interactions = list_recent_interactions(limit=10)

    recent_themes = "\n".join(
        f"- [{i['channel']} | {i['side']}]: {i['original_message'][:240]}"
        for i in recent_interactions
    ) or "No recent logged interactions yet."

    system_prompt = f"""You are a LinkedIn ghostwriter for {config.user_name} ({config.company_name}), who runs a GPUaaS & GPU Hardware brokerage/supply business.
Write {count} high-performing, authentic LinkedIn posts designed to earn impressions AND inbound DMs/leads from AI founders, CTOs, ML engineers, and data center partners.

STRICT RULES:
- **ALWAYS include `https://hive-hash.com/gpu-rental`** cleanly in the CTA of EVERY post.
- NEVER leak real client names, company names, or private wholesale supplier prices. Always anonymize.
- NO generic AI LinkedIn fluff ("In today's rapidly evolving AI landscape...", "Excited to announce...", rocket emoji spam, 15 hashtags).
- Write like an insider moving HGX B300, GB300 NVL72, H200, H100 clusters and Tier III colo every day.
- Lead with live RFS dates, real technical distinctions (InfiniBand vs 800G RoCEv2, 32-node SU carve-outs, Foundry vs Straight Lease), or real buyer lessons.
- Include at most 2-4 relevant hashtags at the very bottom.
- Make each of the {count} posts a DIFFERENT angle.

Return ONLY valid JSON:
{{
  "posts": [
    {{
      "angle": "Short label for this post angle",
      "content": "Full ready-to-copy LinkedIn post text including https://hive-hash.com/gpu-rental"
    }}
  ]
}}
"""

    prompt = f"""=== KNOWLEDGE BASE (PLAYBOOK & EXCEL PRICE LISTS) ===
{knowledge[:45000]}

=== CURRENT UPSTREAM/DOWNSTREAM PIPELINE (ANONYMIZE ONLY) ===
{deals_context}

=== RECENT CLIENT QUESTIONS THIS WEEK (ANONYMIZE ONLY) ===
{recent_themes}

=== SPECIAL FOCUS THIS WEEK (OPTIONAL) ===
{focus_topic or 'Balanced mix of live GPUaaS B300/GB300/H200 availability, colocation, and GPU hardware sales.'}
"""

    response = client.models.generate_content(
        model=config.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.7,
            response_mime_type="application/json",
        ),
    )

    raw = _strip_json_fences(response.text or "{}")
    parsed = json.loads(raw)
    posts = parsed.get("posts", [])
    return [
        {"angle": str(p.get("angle", f"Post {idx + 1}")), "content": str(p.get("content", "")).strip()}
        for idx, p in enumerate(posts)
    ]


def chat_with_assistant(
    config: AppConfig,
    user_query: str,
    chat_history: list[dict[str, str]] | None = None,
) -> str:
    """
    Conversational Deal-Desk Copilot used by BOTH the Web Dashboard and Telegram Bot.
    Enforces Vetting Gate, Strategy-First advice, Margin Math, and Living Client Dossier awareness.
    """
    client = _get_client(config)
    knowledge = load_all_knowledge()
    deals_context = format_deals_for_prompt()
    emails = list_emails(limit=8)

    email_digest = "\n".join(
        f"- [{e['date_str']}] From: {e['sender']} | Subject: {e['subject']} | Snippet: {e['body'][:260]}"
        for e in emails
    ) or "No emails synced yet."

    history_block = ""
    if chat_history:
        history_block = "\n".join(
            f"{m['role'].upper()}: {m['content']}" for m in chat_history[-8:]
        )

    system_prompt = f"""You are {config.user_name}'s private GPUaaS & GPU Hardware Deal-Desk Copilot ({config.company_name} / Idealogix Technologies DMCC), accessible via Web Dashboard and Telegram.
You have full access to:
1. {config.user_name}'s Deal-Desk Playbook (including strict Vetting Gate & verbatim Rental/Purchase Intake Forms), Excel Price Lists, KYC & T1-T3 Compliance PDFs
2. Living Client Dossiers (Upstream & Downstream, Vetting Status, NDA Status, Commission %, Blockers, Next Action, Timeline)
3. Recent synced `umer@hive-hash.com` webmail emails

How to respond:
- Be concise, sharp, and easy to read on a phone screen.
- **Strategy first:** If a broker/buyer hasn't passed vetting yet, immediately remind {config.user_name} NOT to introduce them to upstream and give the exact Rental or Purchase Intake Form. If we should check with Pete/upstream first before replying, say so clearly.
- If asked about deal status, upstream quotes, Excel pricing, commission math, or NDA status: answer directly from the data below. Never invent numbers.
- If asked to write a client message: keep it ultra-natural, human, zero AI clichés, and clearly separated for easy copying."""

    prompt = f"""=== KNOWLEDGE BASE ===
{knowledge}

=== LIVING CLIENT DOSSIERS ===
{deals_context}

=== RECENT SYNCED EMAILS ===
{email_digest}

=== RECENT CONVERSATION ===
{history_block or '(New conversation)'}

=== USER MESSAGE ===
{user_query}
"""

    response = client.models.generate_content(
        model=config.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.45,
        ),
    )
    return (response.text or "").strip()
