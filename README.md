# GPU Sales Copilot (GPUaaS & GPU Hardware)

A 100% free, local personal sales agent for GPUaaS and GPU hardware sales.

## Features
- **Webmail (`hive-hash`) Read-Only Sync**: Pulls incoming emails safely via IMAP (never auto-sends or deletes). Includes Demo Mode to test immediately.
- **WhatsApp & LinkedIn Reply Helper**: Paste any client message or thread → get Upstream/Downstream classification, SOP reminders, Upstream↔Downstream match notes, and a **humanized, copy-ready reply**.
- **Upstream & Downstream Deals Tracker**: Track supplier capacity and buyer RFQs side-by-side in a local SQLite database, plus ask your copilot natural questions about your pipeline.
- **Weekly LinkedIn Post Generator**: Generates 2–3 non-cringe, lead-generating LinkedIn posts every week from your live price list and anonymized client questions.
- **Knowledge Base**: Drop or edit your own Price Lists, SOPs (NDA, KYC, payment terms), and Writing Style examples (`.md`, `.txt`, `.csv`, `.pdf`).
- **Private Telegram Bot**: Chat with your agent from your phone when away from your PC to check deal statuses, look up prices/SOPs, or draft client replies on the go.

## Quick Setup (3 Minutes, $0 Cost)

1. **Get a Free Gemini API Key**
   - Visit [Google AI Studio](https://aistudio.google.com/apikey) → **Create API Key**.
2. **Launch the Web Dashboard**
   - Double-click `start_dashboard.bat` (or `start_all.bat` to launch both Web Dashboard + Telegram Bot).
   - Open the **Settings (.env)** section in the left sidebar and paste:
     - Your **Gemini API Key**
     - Your `hive-hash` **IMAP** details (`IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD`)
     - *(Optional)* Your **Telegram Bot Token** (from `@BotFather`) and your numeric **Telegram User ID** (from `@userinfobot`)
3. **Upload Your Real Business Data**
   - Go to **Tab 5 (Knowledge Base)** to edit or replace `price_list.md`, `sops.md`, and `voice_examples.md` (or upload PDFs/CSVs directly).

## Telegram Bot Commands
- Any normal message: Ask about deal statuses, upstream quotes, price list, SOPs, or ask it to write a reply for a client.
- `/deals` — View active Upstream & Downstream deals
- `/emails` — Check recent `hive-hash` emails
- `/reply wa <message>` (or `li` / `email`) — Analyze a client message & get a copy-ready humanized reply
- `/posts [optional topic]` — Generate 3 LinkedIn lead-gen posts
- `/clear` — Reset short-term chat memory
