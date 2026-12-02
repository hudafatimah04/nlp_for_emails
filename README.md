# Campus Opportunity NLP

This project reads opportunity announcements from Gmail, extracts details with Gemini (Groq fallback), and produces one JSON record per email. Ready Hackathons, Internships and Events can be published in Supabase with their original attachments. Library notices and other unrelated emails produce no opportunity. Run everything from `main.py`.

## 1. Get access and files

| You need | Where to get it |
| --- | --- |
| GitHub repo access | Ask the repo owner to grant access before cloning. |
| `credentials.json` for Gmail OAuth | Ask the Google Cloud project owner for the Desktop OAuth client file through a private channel. Alternatively, create your own using the [Gmail OAuth setup guide](https://developers.google.com/workspace/gmail/api/quickstart/python). |
| Gmail test-user access | If using the shared OAuth client, ask the owner to add **the exact Google account you will sign in with** under Google Auth Platform → Audience → Test users. The browser sign-in creates your personal `token.json`. |
| Gemini and Groq API keys | Use your own keys from [Google AI Studio](https://aistudio.google.com/apikey) and the [Groq console](https://console.groq.com/keys), or obtain team-approved keys privately. Add them to your local `.env`. |
| Supabase access, for the shared demo | Ask the project owner for dashboard access if you need to inspect opportunities and files, and ask for the approved ingestion endpoint and its bearer token if you need to send to it. The mock demo works without Supabase access. |

Keep `.env`, `credentials.json`, and `token.json` local. Use your own Gmail token. Supabase service-role credentials belong on the server.

## 2. Set up on Windows

Install Git and Python **3.11 or newer**. Install Tesseract with English language data for scanned PDFs and posters. Use `tesseract --version` to check it, or put its executable path in `TESSERACT_CMD` in `.env`.

From PowerShell:

```powershell
git clone https://github.com/hudafatimah04/nlp_for_emails.git
Set-Location nlp_for_emails
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Put `credentials.json` beside `main.py`. Edit the local `.env`:

- Set `ALLOWED_SENDERS` to the address you will **send test emails from**. The Gmail account you authorize is the inbox receiving them.
- Fill in `GEMINI_API_KEY` and `GROQ_API_KEY`. Keep `LLM_PROVIDER=auto` for Gemini first and Groq fallback.
- Keep `BACKEND_MODE=mock` for your first test. The example paths already point to local files.

## 3. Test one email

Send a fresh synthetic announcement to your monitored inbox from an allowed sender. A PDF or JPEG is useful for checking attachments.

```powershell
.\venv\Scripts\python.exe main.py fetch --max 5
.\venv\Scripts\python.exe main.py run --message-id MESSAGE_ID --dry-run
.\venv\Scripts\python.exe main.py run --message-id MESSAGE_ID
```

Replace `MESSAGE_ID` with the ID from `fetch`. If Google asks you to sign in, choose the account added as a test user. The dry run calls the LLM and previews the result. The regular run saves JSON in `output_json/`, and a ready mock delivery adds a copy in `backend_outbox/ready/`. Review records stay local. Unrelated notices produce no opportunity JSON.

## 4. Demo with Supabase or start watching Gmail

When the team gives you the deployed `nlp-ingest` URL and bearer token, set these locally in `.env`:

```ini
BACKEND_MODE=http
BACKEND_API_URL=https://YOUR_PROJECT.supabase.co/functions/v1/nlp-ingest
BACKEND_API_TOKEN=YOUR_TEAM_INGESTION_TOKEN
BACKEND_ATTACHMENT_UPLOAD=true
```

Run the single-message command above with a fresh email. Look for `ready` and `handed_off` in the terminal. In Supabase, find the published record in **Table Editor → opportunities** and the original file in **Storage → opportunity-attachments**. A previous mock run may already have marked an email handled. Use a fresh message for this test, or explicitly use `--reprocess` on the selected message.

To show automatic Gmail checking with short progress messages and pretty output:

```powershell
.\venv\Scripts\python.exe -u main.py run --watch --new-only --interval 120 --max 100 --show-progress --print-json
```

Use the same `--show-progress --print-json` flags for a single email. The preview excludes email bodies and quoted conflict excerpts. Start the watcher, then send a new announcement. Leave the terminal open. Look for `Watcher started` and the mode shown next to it. It checks immediately and waits two minutes after each poll. Press **Ctrl+C** to stop. Only run one watcher per inbox. The per-poll allowance resets while provider limits and cooldowns are retained. The live watcher has passed idle polling checks. Delivery of a newly arriving message through the live watcher is still to be demonstrated.

## 5. Website handoff and checks

Supabase publishes newly delivered ready opportunities of all three types. The website owns expiry and student-specific eligibility. See [future website validation](docs/website_validation_future.md). For downloads, use the attachment's stored cloud path to retrieve it and its original filename to save it with the correct extension.

- [Team JSON handoff and examples](docs/team_handoff.md)
- [Supabase setup, deployment log and website checklist](docs/supabase_ingestion.md)
- [Gmail-to-Supabase PRD](docs/gmail_to_supabase_prd.md)
- Offline tests: `python -m pytest tests -q` with the virtual environment active.
- Local cleanup preview: `python main.py cleanup --dry-run` with the virtual environment active.
