"""Send a validated opportunity to a mock outbox or a backend REST API."""

import json
import re
from contextlib import ExitStack
from pathlib import Path
from time import sleep
from typing import Any, TypedDict

import requests

from config import settings
from output.local_json import write_json_file
from storage.runtime_storage import ROOT

_RETRYABLE_STATUSES = {429, 500, 502, 503}
_BACKOFF = (1, 2)
_MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024


class HandoffResult(TypedDict):
    accepted: bool
    mode: str
    reference: str | None
    error: str | None
    permanent_error: bool


def _result(mode: str, *, reference: str | None = None, error: str | None = None,
            permanent: bool = False) -> HandoffResult:
    return {
        "accepted": error is None,
        "mode": mode,
        "reference": reference,
        "error": error,
        "permanent_error": permanent,
    }


def _write_outbox(payload: dict[str, Any], key: str) -> HandoffResult:
    root = Path(settings.BACKEND_OUTBOX_DIR).expanduser()
    # This split is a placeholder. The backend must still decide whether to insert or hold review records.
    folder, other = ("review", "ready") if payload["processing"]["requires_review"] else ("ready", "review")
    filename = key.replace(":", "__") + ".json"
    path = root / folder / filename
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json_file(path, payload, reprocess=True)
        (root / other / filename).unlink(missing_ok=True)
    except (OSError, TypeError, ValueError):
        return _result("mock", error="outbox_write_failed")
    return _result("mock", reference=str(path))


def _post(payload: dict[str, Any], key: str) -> HandoffResult:
    if not settings.BACKEND_API_URL:
        return _result("http", error="backend_url_missing")
    headers = {"Idempotency-Key": key}
    if settings.BACKEND_API_TOKEN:
        headers["Authorization"] = f"Bearer {settings.BACKEND_API_TOKEN}"

    # Remote deduplication using Idempotency-Key is PENDING CONFIRMATION.
    for attempt in range(len(_BACKOFF) + 1):
        try:
            response = _post_request(payload, key, headers)
        except requests.ConnectionError:
            failure = "backend_connection_failed"
        except requests.RequestException:
            return _result("http", error="backend_request_failed")
        except (OSError, ValueError):
            return _result("http", error="attachment_upload_input_invalid", permanent=True)
        else:
            status = response.status_code
            if 200 <= status < 300:
                # Use a local correlation reference. Do not return or log remote response text.
                return _result("http", reference=key)
            if 400 <= status < 500 and status != 429:
                return _result("http", error=f"backend_rejected_{status}", permanent=True)
            if status not in _RETRYABLE_STATUSES:
                return _result("http", error=f"backend_unexpected_status_{status}")
            failure = f"backend_retry_exhausted_{status}"
        if attempt < len(_BACKOFF):
            sleep(_BACKOFF[attempt])
    return _result("http", error=failure)


def _post_request(payload: dict[str, Any], key: str, headers: dict[str, str]) -> requests.Response:
    """Send either the original JSON contract or JSON plus managed originals."""
    options = {"allow_redirects": False, "auth": lambda request: request}
    if "_local_attachments" not in payload:
        return requests.post(settings.BACKEND_API_URL, json=payload,
                             headers={**headers, "Content-Type": "application/json"},
                             timeout=10, **options)
    attachments = payload["_local_attachments"]
    clean = {field: value for field, value in payload.items() if field != "_local_attachments"}
    source = clean["source"].copy()
    clean["source"] = source
    primary_path = source.pop("attachment_storage_path", None)
    source["attachment_storage_path"] = None
    manifest, files = [], []
    total = 0
    message_id = key.split(":")[0]
    with ExitStack() as stack:
        for number, attachment in enumerate(attachments):
            raw_path = Path(attachment["storage_path"])
            path = raw_path.resolve(strict=True)
            parts = path.relative_to(ROOT.resolve()).parts
            if (raw_path != path or len(parts) != 3 or not parts[0].startswith("job-")
                    or parts[1] != message_id or not path.is_file()):
                raise ValueError("Invalid managed attachment.")
            total += path.stat().st_size
            if total > _MAX_ATTACHMENT_BYTES or len(attachments) > 10:
                raise ValueError("Attachment upload is too large.")
            field = f"file_{number}"
            files.append((field, (path.name, stack.enter_context(path.open("rb")), "application/octet-stream")))
            manifest.append({
                "field": field, "filename": attachment["filename"] or path.name,
                "file_type": attachment["file_type"], "extraction_status": attachment["extraction_status"],
                "primary": str(raw_path) == primary_path,
            })
        # Use a multipart JSON part even when the email has no attachments.
        files.insert(0, ("payload", (None, json.dumps({"record": clean, "attachments": manifest}))))
        return requests.post(settings.BACKEND_API_URL, files=files, headers=headers, timeout=90, **options)


def send_opportunity(final_json: dict[str, Any], idempotency_key: str) -> HandoffResult:
    """Hand off one eligible record and return a result without remote content."""
    mode = settings.BACKEND_MODE
    if final_json["processing"]["status"] == "rejected":
        return _result(mode, error="rejected_not_sent")
    if not re.fullmatch(r"[A-Za-z0-9_-]+:[1-9][0-9]*", idempotency_key):
        return _result(mode, error="invalid_idempotency_key")
    if mode == "mock":
        return _write_outbox(final_json, idempotency_key)
    if mode == "http":
        return _post(final_json, idempotency_key)
    return _result(mode, error="invalid_backend_mode")
