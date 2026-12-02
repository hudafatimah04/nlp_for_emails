import { createClient } from "npm:@supabase/supabase-js@2";
import { timingSafeEqual } from "node:crypto";

const bucket = "opportunity-attachments";
const maxFileBytes = 20 * 1024 * 1024;
const maxRequestBytes = maxFileBytes + 512 * 1024;

type Attachment = {
  field: string;
  filename: string;
  file_type: string | null;
  extraction_status: string | null;
  primary: boolean;
};

function reply(status: number, error: string) {
  return Response.json({ error }, { status });
}

function authorized(req: Request, secret: string): boolean {
  const encoder = new TextEncoder();
  const actual = encoder.encode(req.headers.get("authorization") ?? "");
  const expected = encoder.encode(`Bearer ${secret}`);
  return actual.length === expected.length && timingSafeEqual(actual, expected);
}

function validAttachment(item: unknown, index: number): item is Attachment {
  if (typeof item !== "object" || item === null) return false;
  const field = item as Record<string, unknown>;
  return field.field === `file_${index}` && typeof field.filename === "string" &&
    field.filename.length > 0 && field.filename.length <= 255 &&
    !/[\x00-\x1f\x7f/\\]/.test(field.filename) &&
    (field.file_type === null || typeof field.file_type === "string" && field.file_type.length <= 100) &&
    (field.extraction_status === null ||
      typeof field.extraction_status === "string" && field.extraction_status.length <= 30) &&
    typeof field.primary === "boolean";
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return reply(405, "method_not_allowed");
  const secret = Deno.env.get("NLP_INGEST_TOKEN");
  const url = Deno.env.get("SUPABASE_URL");
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  if (!secret || !url || !serviceKey) return reply(503, "receiver_not_configured");
  if (!authorized(req, secret)) return reply(401, "unauthorized");

  const length = req.headers.get("content-length");
  if (!length || !/^[0-9]+$/.test(length)) return reply(411, "length_required");
  if (Number(length) > maxRequestBytes) return reply(413, "request_too_large");
  try {
    const form = await req.formData();
    const raw = form.get("payload");
    if (typeof raw !== "string" || raw.length > 400_000) return reply(400, "invalid_payload");
    const { record, attachments } = JSON.parse(raw) ?? {};
    const id = record?.source?.gmail_message_id;
    if (record?.schema_version !== "1.0" || record?.processing?.status !== "ready" ||
      typeof id !== "string" || !/^[A-Za-z0-9_-]{1,255}$/.test(id) ||
      req.headers.get("idempotency-key") !== `${id}:1` ||
      !Array.isArray(attachments) || attachments.length > 10 ||
      !attachments.every(validAttachment) ||
      attachments.filter((item) => item.primary).length > 1) {
      return reply(422, "invalid_delivery");
    }

    const items = attachments.map((item: Attachment) => ({ item, file: form.get(item.field) }));
    let total = 0;
    for (const { file } of items) {
      if (!(file instanceof File) || file.size === 0) return reply(422, "missing_attachment");
      total += file.size;
    }
    if (total > maxFileBytes) return reply(413, "attachments_too_large");

    const supabase = createClient(url, serviceKey, { auth: { persistSession: false } });
    const stored = [];
    for (const [index, { item, file }] of items.entries()) {
      const data = await (file as File).arrayBuffer();
      const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", data)),
        (byte) => byte.toString(16).padStart(2, "0")).join("");
      const path = `${id}/${index}-${digest}`;
      const { error } = await supabase.storage.from(bucket).upload(path, data, {
        contentType: "application/octet-stream", upsert: false,
      });
      if (error && (!("statusCode" in error) || String(error.statusCode) !== "409")) return reply(503, "attachment_upload_failed");
      stored.push({ ...item, storage_path: `${bucket}/${path}` });
    }
    const { data, error } = await supabase.rpc("ingest_nlp_delivery", {
      p_payload: record, p_attachments: stored,
    });
    if (error) {
      if (error.code === "23505") return reply(409, "database_conflict");
      return reply(error.code?.startsWith("22") || error.code === "P0001" ? 422 : 503, "ingestion_failed");
    }
    return Response.json(data);
  } catch (error) {
    if (error instanceof SyntaxError || error instanceof TypeError) return reply(400, "invalid_request");
    return reply(503, "receiver_failed");
  }
});
