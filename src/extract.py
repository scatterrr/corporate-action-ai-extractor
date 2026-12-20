"""Corporate-action extraction core.

Pipeline: announcement text -> local LLM (Qwen via Ollama) -> schema
validation -> per-field confidence -> human review queue.
Nothing is auto-approved: every event leaves this module as
status="pending_review" (or "extraction_failed" with the raw output kept
for audit).
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "qwen3:4b"
PROMPT_VERSION = "ca-extract-v1"

EVENT_TYPES = {"cash_dividend", "scrip_dividend", "rights_issue", "stock_split", "agm_election", "other"}

SCHEMA_HINT = """{
  "event_type": "cash_dividend | scrip_dividend | rights_issue | stock_split | agm_election | other",
  "issuer": "string",
  "ticker": "string",
  "ex_date": "YYYY-MM-DD or null",
  "record_date": "YYYY-MM-DD or null",
  "payment_date": "YYYY-MM-DD or null",
  "options": [{"option_id": "string", "description": "string",
               "amount_per_share": "number or null", "currency": "ISO code or null"}],
  "election_deadline": "ISO datetime or null"
}"""


def build_prompt(document_text: str) -> str:
    return (
        "You extract corporate-action events from securities announcements.\n"
        "Return ONLY a JSON object matching this schema, no commentary:\n"
        f"{SCHEMA_HINT}\n"
        "Rules: use null for anything not stated; never invent dates or amounts; "
        "amounts are per share in the stated currency.\n\n"
        f"ANNOUNCEMENT:\n{document_text}\n"
    )


def call_ollama(prompt: str, model: str = MODEL) -> str:
    payload = json.dumps({"model": model, "prompt": prompt, "stream": False,
                          "format": "json", "options": {"temperature": 0}}).encode()
    req = urllib.request.Request(OLLAMA_URL, data=payload,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read())["response"]


@dataclass
class ExtractionResult:
    status: str  # pending_review | extraction_failed
    event: dict | None = None
    errors: list[str] = field(default_factory=list)
    raw_model_output: str = ""
    prompt_version: str = PROMPT_VERSION


def _valid_date(value) -> bool:
    if value is None:
        return True
    try:
        date.fromisoformat(str(value)[:10])
        return True
    except ValueError:
        return False


def validate_event(event: dict) -> list[str]:
    errors = []
    if event.get("event_type") not in EVENT_TYPES:
        errors.append(f"event_type not recognised: {event.get('event_type')!r}")
    if not event.get("issuer"):
        errors.append("issuer missing")
    for f in ("ex_date", "record_date", "payment_date"):
        if not _valid_date(event.get(f)):
            errors.append(f"{f} not a valid date: {event.get(f)!r}")
    options = event.get("options")
    if not isinstance(options, list) or not options:
        errors.append("options must be a non-empty list")
    else:
        for opt in options:
            amt = opt.get("amount_per_share")
            if amt is not None and not isinstance(amt, (int, float)):
                errors.append(f"amount_per_share not numeric: {amt!r}")
            cur = opt.get("currency")
            if cur is not None and not re.fullmatch(r"[A-Z]{3}", str(cur)):
                errors.append(f"currency not ISO-4217: {cur!r}")
    confidence = event.get("confidence")
    if confidence is not None:
        if not isinstance(confidence, dict) or any(
            not isinstance(v, (int, float)) or not 0 <= v <= 1
            for v in confidence.values()
        ):
            errors.append("confidence must map field -> number in [0, 1]")
    # Date ordering sanity: ex-date should not be after payment date.
    ex, pay = event.get("ex_date"), event.get("payment_date")
    if ex and pay and _valid_date(ex) and _valid_date(pay) and str(ex)[:10] > str(pay)[:10]:
        errors.append("ex_date is after payment_date")
    return errors


def _json_object_candidates(raw: str) -> list[dict]:
    """Every top-level JSON object in the model's reply, in order.

    Models asked for "ONLY JSON" still wrap it in ```json fences or add a
    sentence of prose around it, especially smaller local ones. That
    wrapping is a formatting quirk, not bad data, so it is tolerated here;
    schema validation afterwards is unchanged and just as strict. Scanning
    with raw_decode (rather than brace-counting) means braces inside string
    values are handled correctly, and skipping past each decoded object
    keeps nested objects (e.g. an entry in "options") out of the list. A
    reply whose JSON is an array, string or number contains no event
    object and yields an empty list instead of crashing the validator.
    """
    decoder = json.JSONDecoder()
    candidates, pos = [], 0
    while (start := raw.find("{", pos)) != -1:
        try:
            value, end = decoder.raw_decode(raw, start)
        except json.JSONDecodeError:
            pos = start + 1
            continue
        if isinstance(value, dict):
            candidates.append(value)
        pos = end
    return candidates


def parse_model_output(raw: str) -> ExtractionResult:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = None  # wrapped in fences/prose: scan for objects below
    if parsed is not None and not isinstance(parsed, dict):
        # Clean JSON, wrong shape (e.g. a list of events). Reject rather
        # than silently keeping one event and dropping the rest.
        return ExtractionResult(status="extraction_failed",
                                errors=["model output was JSON but not an event object"],
                                raw_model_output=raw)
    candidates = [parsed] if isinstance(parsed, dict) else _json_object_candidates(raw)
    if not candidates:
        return ExtractionResult(status="extraction_failed",
                                errors=["model output did not contain a JSON object"],
                                raw_model_output=raw)
    # Prefer the first candidate that passes schema validation (a reply may
    # quote a small example object before the real event); if none passes,
    # report the first candidate's errors so the reviewer sees what failed.
    event = next((c for c in candidates if not validate_event(c)), candidates[0])
    errors = validate_event(event)
    if errors:
        return ExtractionResult(status="extraction_failed", event=event,
                                errors=errors, raw_model_output=raw)
    event["status"] = "pending_review"  # human verify-and-approve gate
    return ExtractionResult(status="pending_review", event=event, raw_model_output=raw)


def extract(document_text: str, model: str = MODEL) -> ExtractionResult:
    raw = call_ollama(build_prompt(document_text), model=model)
    return parse_model_output(raw)


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "--recorded":
        # Offline demo / CI: replay a recorded model response through the
        # same validation + review-gate pipeline, no Ollama needed.
        result = parse_model_output(Path(args[1]).read_text(encoding="utf-8"))
    elif len(args) == 1:
        result = extract(Path(args[0]).read_text(encoding="utf-8"))
    else:
        sys.exit("usage: python3 src/extract.py <announcement.txt>\n"
                 "       python3 src/extract.py --recorded <model_output.json>")
    print(json.dumps({"status": result.status, "event": result.event,
                      "errors": result.errors}, indent=2, ensure_ascii=False))
