# Gmail to Supabase deployment

The live Supabase project already has `ingest_opportunity(p_payload jsonb)`. This repo adds a private Storage bucket, a service-only wrapper RPC, and an authenticated `nlp-ingest` Edge Function. The production deployment and verification history is recorded below. Use staging for future deployment changes when available.

## Configure and run

1. Confirm the staging database has the same ingestion RPC and all three opportunity types. Apply the migration in `supabase/migrations/`. Verify the `opportunity-attachments` bucket is private. An existing bucket is kept by the migration and must be private before using it.
2. Deploy `supabase/functions/nlp-ingest` using its function setting in `supabase/config.toml`. The function checks its own bearer token. Save a strong random `NLP_INGEST_TOKEN` as a Supabase Edge Function secret. Leave the service-role key inside the function environment.
3. Configure the NLP machine's local `.env` with the deployed HTTPS function URL as `BACKEND_API_URL`, the shared bearer as `BACKEND_API_TOKEN`, `BACKEND_MODE=http`, `BACKEND_ATTACHMENT_UPLOAD=true`, `LLM_PROVIDER=auto`, and a nonempty `ALLOWED_SENDERS` for approved mail. Keep mock mode until the endpoint is verified.
4. Start the watcher with `python main.py run --watch --new-only --interval 120 --max 100`. Keep that process and machine running. The attempt allowance resets each poll, while provider cooldowns and rolling limits survive across polls. The watcher checks a bounded inbox window for messages arriving after startup. A restart starts a new window, so use explicit single-message runs for mail that arrived while it was stopped.

The watcher passes the cleaned message and supported attachments to Gemini first, with eligible failures falling back to **Groq**. Only complete, ready opportunities are delivered. Other emails are marked handled. Review and rejected records stay local. The mail body is excluded from the database by default. Use `--include-body` only if the team needs it for review.

The receiver uploads original bytes to a private bucket, then calls an RPC to write the source, opportunity, eligibility, and attachment references together. It uses the Gmail ID for single-opportunity retry protection. Storage and Postgres are separate operations. If a database call fails after upload, a private object may remain. A retry with the same input reuses the same object path. The existing ingestion function creates published rows. The wrapper publishes new ready NLP rows in the same transaction. The live student-facing read policy only exposes published opportunities. Existing statuses are preserved.

## Website and backend checks

- Decide whether an opportunity is upcoming, open, closed, or expired before showing it or sending notifications. The NLP does basic calendar validity and date-order checks, and it accepts past dates.
- Decide the campus timezone and how a date-only deadline expires. The database wrapper uses UTC for the existing timestamp cast. Midnight UTC is only an encoding of the source date, so apply the agreed day-boundary policy before treating it as a cutoff.
- Apply student eligibility rules for academic year, CGPA, and departments. Treat null as unknown or unstated, and keep zero fee distinct from unknown fee.
- Decide publication and review behavior, and what students can see. The Edge Function accepts only ready NLP records. The NLP wrapper delivers new ready records as published. The website owns expiry and display rules.
- Generate authorized download links from the stored bucket and object path. Keep the bucket private and Supabase service credentials server-side. The backend maps legacy department codes AIML to CI and DS to CD. IT and other unknown codes still need an agreed mapping.
- Stage-test a synthetic record with a PDF, verify the database links and authorized download, then retry the same request and confirm it creates no duplicate rows.

## Production deployment log

### 2 December 2026

- Applied Supabase migration `20261202105404` (`nlp_delivery`).
- Created the private `opportunity-attachments` bucket with a 20 MiB per-file limit.
- Added the service-role-only `public.ingest_nlp_delivery(jsonb, jsonb)` wrapper. Existing tables and the original ingestion function were preserved. The wrapper saves new rows as drafts, records attachment references, and maps legacy department codes AIML to CI and DS to CD.
- Deployed Edge Function `nlp-ingest` version 1. It authenticates with its own server-side bearer secret.
- Ran a synthetic database transaction under the service role. Verified draft status, attachment linkage, department mapping, and duplicate retry handling, then rolled it back. Confirmed zero synthetic source rows remained. This did not upload a Storage object.
- Live endpoint test: the deployed function rejected the first synthetic request with HTTP 401 `unauthorized` before upload. Verified zero synthetic source rows and zero Storage objects. An authenticated test is pending.
- The single requested retry also returned HTTP 401 before upload. Inbox delivery remains off.
- Authenticated live retry returned HTTP 200. Verified synthetic Event opportunity ID 18 (draft), source email ID 9, eligibility ID 8, attachment ID 2, and the matching PDF object in the private bucket. This draft is retained as a test fixture. No Gmail or live LLM calls were made and inbox delivery remains off.
- A selected real Gmail internship announcement passed Gemini extraction and the deployed HTTP receiver. Verified one draft Internship (opportunity ID 19), eligibility ID 9, attachment ID 3, and a matching object in the private bucket. Local processed and HTTP delivery markers were saved. Automatic polling was not started.
- Live follow-up: a selected hackathon created draft opportunity ID 20. Its JPEG was verified in the private bucket under source email ID 11 (attachment ID 4), with no primary attachment selected on the opportunity. A library notice was marked handled locally as Other and created no Supabase source row.

For website downloads, use `attachments.file_name` as the download name, including its original extension, and `attachments.file_type` to identify the format. A PDF uses its original .pdf name; a JPEG uses its original .jpeg or .jpg name. The private object key is an internal reference.

## Publication and scheduling update

The current schema adds nullable `opportunities.start_time` and `opportunities.end_time` (`time without time zone`, interpreted as IST). Version 1.0 JSON includes both fields under `opportunity` in HH:MM:SS form or null. A follow-up migration removes the previously added `event_timezone` column. The migration replaces the delivery wrapper to publish new accepted rows. Existing rows keep their statuses and values on a duplicate delivery.

Deployment verification on 2026-12-02: a rollback test confirmed published Event delivery with times and a timezone. A live replay created opportunity 23 and one source attachment. Opportunity 23 was assigned Event to match the previously reviewed classification. Earlier draft rows were preserved.

## ER diagram handoff

- Add nullable `start_time` and `end_time` to the existing `opportunities` entity. Both use `time without time zone`. The application interprets both as IST.
- There is no `event_timezone` column in the final schema. Team-size columns were outside this update.
- There are no new relational entities, keys or relationships in this scheduling update. `opportunities` keeps its existing links to the source email, type and optional attachment.
- Ready ingestion now creates `published` rows. This uses an existing status value. Ingestion retries retain the existing row and its publication status.
- The earlier integration added the private `opportunity-attachments` Storage bucket, the `nlp-ingest` Edge Function, and the restricted `ingest_nlp_delivery` database wrapper. They are integration infrastructure and do not add ER entities.
- The implementation history is in [Supabase migrations](../supabase/migrations/) and the [Edge Function source](../supabase/functions/nlp-ingest/index.ts).
