"""Gemini AI Sales Brain for GPUaaS & GPU Hardware Sales."""
from __future__ import annotations

import json
from typing import Any
from google import genai
from google.genai import types

from core.config import AppConfig
from core.db import format_deals_for_prompt, list_emails, list_recent_interactions
from core.knowledge import load_all_knowledge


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
) -> dict[str, Any]:
    """
    Analyze an incoming Email / WhatsApp / LinkedIn message against the user's
    price list, SOPs, voice examples, and active Upstream/Downstream deals.
    Returns structured analysis + humanized copy-ready draft reply.
    """
    client = _get_client(config)
    knowledge = load_all_knowledge()
    deals_context = format_deals_for_prompt()

    system_prompt = f"""You are a sharp, trusted personal sales copilot for {config.user_name} at {config.company_name}.
Business domain: GPUaaS (GPU-as-a-Service clusters, bare-metal/managed rentals) and GPU Hardware Sales (HGX/DGX servers, OEM cards).

Your job:
1. Understand whether the message is from an UPSTREAM client (supplier, data center, distributor, OEM offering supply) or a DOWNSTREAM client (buyer, AI startup, enterprise, broker requesting GPUs).
2. Extract key commercial & technical details (GPU model, quantity, price/budget, region, timeline).
3. Follow the user's SOPs strictly (for example: NDA before sharing DC locations or firm pricing, never leaking upstream supplier identities or wholesale costs to downstream buyers, never leaking buyer identity to upstream suppliers).
4. Cross-check active Upstream/Downstream deals in the database to surface helpful matches for {config.user_name}'s eyes ONLY (never leak private wholesale pricing or supplier names into the draft reply!).
5. Write a **deeply humanized, natural reply** ready for {config.user_name} to copy and paste on {channel.upper()}:
   - STRICTLY NO AI clichés ("I hope this email finds you well", "Delighted to assist", "Thank you for reaching out", "Please do not hesitate", "In today's fast-paced...").
   - Match channel style:
     * WhatsApp: 2-4 short conversational sentences, no formal sign-off, no bullet bloat.
     * LinkedIn: Friendly, concise, 2-4 sentences, one easy question at the end.
     * Email: Crisp, natural, short paragraphs, clean sign-off ("Best,\\n{config.user_name}" or "Thanks,\\n{config.user_name}").
   - Mirror the user's voice examples from the Knowledge Base.

Return ONLY valid JSON matching this exact schema:
{{
  "side": "upstream" | "downstream" | "other",
  "deal_type": "GPUaaS" | "Hardware" | "Both" | "Other",
  "contact_name": "string",
  "company": "string",
  "gpu_model": "string",
  "quantity": "string",
  "price_info": "string",
  "region": "string",
  "timeline": "string",
  "suggested_stage": "New Lead" | "Qualifying" | "NDA Pending" | "Quoted" | "Negotiating" | "Active Supply" | "Closed Won" | "Closed Lost",
  "summary": "2-3 concise sentences explaining what they want or offered",
  "sop_guidance": "Exact next SOP step {config.user_name} should follow before/during this reply",
  "matching_context": "Any relevant Upstream/Downstream match or margin note from the active deals list (for {config.user_name} only)",
  "draft_reply": "The ready-to-copy humanized reply text"
}}
"""

    user_prompt = f"""=== KNOWLEDGE BASE (PRICE LIST, SOPs, VOICE EXAMPLES) ===
{knowledge}

=== ACTIVE UPSTREAM & DOWNSTREAM DEALS ===
{deals_context}

=== INCOMING MESSAGE ===
Channel: {channel}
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
            temperature=0.5,
            response_mime_type="application/json",
        ),
    )

    raw = _strip_json_fences(response.text or "{}")
    data = json.loads(raw)
    return data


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
Follow the user's SOPs and voice examples from the Knowledge Base.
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
            temperature=0.5,
        ),
    )
    return (response.text or "").strip()


def generate_weekly_linkedin_posts(
    config: AppConfig,
    count: int = 3,
    focus_topic: str = "",
) -> list[dict[str, str]]:
    """
    Generate 2-3 high-impression, lead-generating LinkedIn posts grounded in
    the user's current price list, GPU availability, and anonymized real client questions.
    """
    client = _get_client(config)
    knowledge = load_all_knowledge()
    deals_context = format_deals_for_prompt()
    recent_interactions = list_recent_interactions(limit=10)

    recent_themes = "\n".join(
        f"- [{i['channel']} | {i['side']}]: {i['original_message'][:240]}"
        for i in recent_interactions
    ) or "No recent logged interactions yet."

    system_prompt = f"""You are a LinkedIn ghostwriter for {config.user_name} ({config.company_name}), who runs a GPUaaS & GPU Hardware sales business.
Write {count} high-performing, authentic LinkedIn posts designed to earn impressions AND inbound DMs/leads from AI founders, CTOs, ML engineers, and data center partners.

STRICT RULES:
- NEVER leak real client names, company names, or private wholesale supplier prices. Always anonymize (e.g., "An AI lab reached out this week looking for 32x H100s...").
- NO generic AI LinkedIn fluff ("In today's rapidly evolving AI landscape...", "Excited to announce...", rocket emojis everywhere, 15 hashtags).
- Write like an insider who actually moves H100/H200/B200 clusters and HGX hardware every day.
- Use strong 1-line hooks, clean spacing, real practical insights, and a soft, natural CTA at the end (e.g. "DM me if you're planning Q1 compute" or "Comment 'H100' if you want our current availability sheet").
- Include at most 2-4 relevant hashtags at the very bottom.
- Make each of the {count} posts a DIFFERENT angle:
  1. Market / Pricing Reality or Buyer Mistake (educational authority)
  2. Live Capacity / Hardware Availability Highlight (direct lead-gen)
  3. Behind-the-Scenes Deal / SOP Insight (e.g., GPUaaS vs. Buying Hardware, InfiniBand, lead times, NDA/escrow tips)

Return ONLY valid JSON:
{{
  "posts": [
    {{
      "angle": "Short label for this post angle",
      "content": "Full ready-to-copy LinkedIn post text"
    }}
  ]
}}
"""

    prompt = f"""=== KNOWLEDGE BASE (PRICE LIST & SOPs) ===
{knowledge}

=== CURRENT UPSTREAM/DOWNSTREAM PIPELINE (ANONYMIZE ONLY) ===
{deals_context}

=== RECENT CLIENT QUESTIONS THIS WEEK (ANONYMIZE ONLY) ===
{recent_themes}

=== SPECIAL FOCUS THIS WEEK (OPTIONAL) ===
{focus_topic or 'Balanced mix of GPUaaS cluster availability and GPU hardware sales.'}
"""

    response = client.models.generate_content(
        model=config.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.75,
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
    Conversational copilot used by BOTH the Web Dashboard and the Telegram Bot.
    Can answer questions about deals, upstream/downstream status, price list, SOPs,
    recent emails, or draft a humanized message for a client on the go.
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

    system_prompt = f"""You are {config.user_name}'s private GPUaaS & GPU Hardware sales copilot (accessible via Web Dashboard and Telegram).
You have full access to:
1. {config.user_name}'s Knowledge Base (price list, SOPs, voice examples)
2. Active Upstream (suppliers) and Downstream (buyers) deals
3. Recent synced webmail emails

How to respond:
- Be concise, direct, and easy to read on a phone screen.
- If {config.user_name} asks about a deal status, upstream offer, downstream request, price, or SOP: answer directly from the data below. If it's not in the data, say so clearly (never invent numbers or deals).
- If {config.user_name} asks you to write/draft a message to a client (or pastes a client's message):
  1. Briefly note any SOP reminder or upstream/downstream match (1-2 lines).
  2. Provide a super natural, humanized, copy-ready reply with ZERO AI clichés, clearly separated so they can copy it easily.
"""

    prompt = f"""=== KNOWLEDGE BASE ===
{knowledge}

=== ACTIVE UPSTREAM & DOWNSTREAM DEALS ===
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
            temperature=0.5,
        ),
    )
    return (response.text or "").strip()
