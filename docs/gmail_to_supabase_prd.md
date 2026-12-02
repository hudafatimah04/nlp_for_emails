# Product requirements — Gmail-to-Supabase opportunity pipeline

**Status as of 2 December 2026:** Deployed receiver, verified live delivery for manually selected emails, and verified live Gmail polling. Automatic delivery of a newly arriving email remains to be demonstrated.

## 1. Purpose and scope

Turn campus announcements in a monitored Gmail inbox into structured opportunity records and shared original attachments. The operator runs the pipeline and can inspect held records. The website teammate consumes the resulting Supabase records and files.

The pipeline owns inbox selection, attachment processing, semantic extraction, evidence checks, data-format validation, and delivery. The website owns publication, whether an opportunity is active or expired, student-specific eligibility, display and notifications. CMS and student-facing features are outside this PRD.

## 2. End-to-end workflow

1. **Read Gmail.** Reuse read-only Gmail OAuth authorization for the monitored mailbox. Search for inbox messages from the configured sender allowlist. The operator can process one message by ID or start polling. In the live-tested watcher configuration, Python waits 120 seconds after each poll and processing cycle. New-mail-only mode uses the watcher startup time as the search boundary. Local processed state prevents repeat extraction of successfully handled messages.
2. **Prepare the input.** Parse the subject, body, and attachment metadata. Clean recognizable forwarding headers while preserving corrections, opportunity content, and original citation line numbers. Extract selectable PDF and DOCX text locally. Use Tesseract for images and scanned pages, and apply limits when extracting supported ZIP contents. Preserve the original files.
3. **Classify and extract.** In auto mode, send the cleaned email, supporting text and supported visual originals together to Gemini (`gemini-3.5-flash-lite`). On an eligible provider, quota, timeout, input-limit or structured-response failure, try Groq (`qwen/qwen3.8-27b`). Groq renders supported PDF pages for visual input under its limits. The system must not combine answers from different models. A valid result with optional gaps is not a fallback trigger.
4. **Check the result.** Recognize Hackathon, Internship, Event or Other. Produce at most one opportunity per email. Check evidence within its cited source. Preserve conflicts and leave unsupported optional values null. Validate required fields, formats, ranges and basic date order. Past dates alone are neither a rejection nor a reason for review.
5. **Deliver.** Save the version 1.0 JSON locally. Send only complete, ready opportunities and their supported original attachments to the authenticated Supabase Edge Function. Record a successful handoff locally. New ready opportunities are stored as published. The website controls expiry and display.

Entry point: [main.py](../main.py). Provider prompts and extraction: [nlp/](../nlp/). Deployment and operational steps: [Supabase integration guide](supabase_ingestion.md).

## 3. Output contract and review rules

One version 1.0 JSON object contains the following sections:

| Section | Contents |
| --- | --- |
| `opportunity` | Type, title, description, organizer, registration deadline, start and end dates, location, registration link, fee and team participation. |
| `eligibility` | Academic year bounds, minimum CGPA, department scope and department codes. |
| `source` | Gmail identifiers, sender, subject, received time and cited attachment metadata when available. Email body is opt-in. |
| `processing` | Classification, status, review flags and reasons, missing fields, conflicts, errors and warnings. |
| `evidence` | Source and original line for accepted text claims when available. Visual readings have no verified text line. |

The model must cite a source and supporting excerpt for each claimed fact. A matching quote verifies the text exists. It does not guarantee the interpretation is right. Visual citations identify a submitted image or page and remain model-reported. The record distinguishes an unknown fee (`null`) from free registration (`0`).

- **Ready:** eligible for delivery, including records with absent optional information.
- **Needs review:** significant issue or material conflict. Hold locally.
- **Rejected:** mandatory data failed validation. Preserve the local record for inspection and withhold delivery.
- **Other:** no opportunity JSON or Supabase row. Mark the email handled locally.

See the [complete synthetic Event JSON](examples/event-v1.json) and [team handoff](team_handoff.md) for the field-level contract.

## 4. Supabase persistence

| Destination | What it stores |
| --- | --- |
| `source_emails` | Gmail source ID and email metadata. |
| `opportunities` | Opportunity details, local IST start and end times, and publication status. |
| `eligibility_criteria`, `eligibility_departments` | Eligibility fields and links to supported department codes. |
| `attachments` | Original filename and type, cloud object path, and extraction status. Attachments belong to the source email. A cited primary attachment can also be linked directly to the opportunity. |
| Private `opportunity-attachments` bucket | Original file bytes. Use the stored cloud path to locate the file and the original filename to name the download. |

The receiver resolves `opportunity_types` and `departments` as lookup tables. It does not create student, team, or messaging records. The database wrapper uses the Gmail message ID to reuse the opportunity on repeat delivery. The private bucket may retain an uploaded object if the later database write fails. Identical retries reuse the same object path.

Gmail uses account-specific read-only OAuth. Model API keys and the ingestion bearer token stay in local environment settings. Supabase service credentials stay server-side. The private bucket requires authorized access. Never commit tokens, inbox data, downloads or runtime databases.

## 5. Acceptance criteria and verified status

| Scenario | Expected result | Verification |
| --- | --- | --- |
| Selected internship email with a scanned PDF | Ready Internship becomes a Supabase draft with eligibility and the original PDF. | Passed live. |
| Selected hackathon email with a JPEG | Ready Hackathon becomes a draft and the JPEG is stored against its source email. | Passed live. No direct primary attachment was selected in that run. |
| Library announcement | Other, with no opportunity JSON or Supabase row. | Passed live. |
| Repeat delivery | Same email reuses the existing opportunity instead of creating another opportunity. | Passed in a rolled-back live database transaction. Full HTTP replay remains unverified. |
| Polling while idle | Successful inbox checks continue without LLM calls for an empty match set. | Passed live at 120-second intervals. |
| New allowed-sender email arrives during polling | Watcher discovers it, extracts the opportunity automatically, uploads the attachment, and creates one published opportunity. | Covered offline with mocks for detection and processing. Full live test pending. |

## 6. Known limits and open decisions

- Model output can miss visible facts. MarketSphere showed missing round dates. The current contract has one start/end pair and no dedicated prize, team-size range, or round schedule fields.
- Measure original-only versus original-plus-OCR extraction before changing the default. No comparison has been run.
- Confirm how the website interprets date-only deadlines. The current database wrapper uses UTC when storing a timestamp. That is not necessarily the campus cutoff.
- Agree on remaining department-code mappings and the website's authorization and download workflow.
- The watcher requires a running process and valid Gmail authorization. New-mail-only mode starts a new window after restart, so messages received while it was off may need explicit processing.
- A failed handoff can be retried by processing the email again. Replay directly from saved JSON without another LLM call is not implemented.
