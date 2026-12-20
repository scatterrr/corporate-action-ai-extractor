# Corporate Action AI Extractor

[![CI](https://github.com/scatterrr/corporate-action-ai-extractor/actions/workflows/ci.yml/badge.svg)](https://github.com/scatterrr/corporate-action-ai-extractor/actions/workflows/ci.yml)

Extract structured corporate-action events (dividends, rights issues, stock splits, AGM elections) from exchange/company announcement documents using an open-source LLM (Qwen via Ollama), with a **human verify-and-approve** gate before anything reaches downstream systems.

This is a public, synthetic-data re-implementation of a pattern I built professionally for a securities firm's middle office: operations staff previously read exchange reports and keyed corporate-action details manually every day. Now the model extracts and structures the data, and staff only verify and approve.

## Why human-in-the-loop

Corporate actions move client money and elections have hard deadlines. A model that is 95% right is still wrong 1 time in 20. So the pipeline is:

```mermaid
flowchart LR
    A[Announcement<br/>PDF / text] --> B[Qwen via Ollama<br/>local, on-prem]
    B --> C{Schema validation<br/>types · dates · currency<br/>confidence 0-1}
    C -- fails --> D[extraction_failed<br/>raw output kept for audit]
    C -- passes --> E[pending_review<br/>human verify & approve]
    E --> F[Approved event JSON<br/>election & notification systems]
```

Low-confidence or schema-failing extractions are never auto-approved; they are routed to review with the raw model output attached for audit.

## Quick start

No dependencies beyond Python 3.11+. The pipeline can be exercised
offline by replaying a recorded model response through the same
validation + review gate:

```bash
# Offline demo (no model needed)
python3 src/extract.py --recorded examples/recorded_model_output.json

# Tests (stdlib unittest, also pytest-compatible)
python3 -m unittest discover -s tests -v

# Live extraction with a local model (documents stay on-prem)
ollama pull qwen3:4b
python3 src/extract.py examples/dividend_announcement.txt
```

Sample output from the offline demo (note `pending_review` — nothing is
ever auto-approved):

```json
{
  "status": "pending_review",
  "event": {
    "event_type": "cash_dividend",
    "issuer": "Example Holdings Limited",
    "ticker": "EXMPL",
    "ex_date": "2027-03-10",
    "record_date": "2027-03-11",
    "payment_date": "2027-03-25",
    "options": [{"option_id": "cash", "description": "Cash dividend",
                 "amount_per_share": 0.42, "currency": "HKD"}],
    "election_deadline": "2027-03-18T16:00:00+08:00",
    "confidence": {"ex_date": 0.98, "amount_per_share": 0.97, "payment_date": 0.99},
    "status": "pending_review"
  },
  "errors": []
}
```

## Output shape

```json
{
  "event_type": "cash_dividend",
  "issuer": "Example Holdings Ltd",
  "ticker": "EXMPL",
  "ex_date": "2027-03-10",
  "record_date": "2027-03-11",
  "payment_date": "2027-03-25",
  "options": [
    {"option_id": "cash", "description": "Cash dividend", "amount_per_share": 0.42, "currency": "HKD"}
  ],
  "election_deadline": "2027-03-18T16:00:00+08:00",
  "confidence": {"ex_date": 0.98, "amount_per_share": 0.97},
  "status": "pending_review"
}
```

## Design decisions

- **Local open-source model (Qwen/Ollama)** instead of a cloud API: announcement documents and client-adjacent data stay inside the firm's network; no per-token cost at daily batch volume; the model is swappable behind one function.
- **Schema-first extraction**: the prompt carries the exact JSON schema and the response is validated field-by-field. Anything unparseable becomes a review item, not a crash and not silent bad data.
- **Tolerant parsing, strict validation**: smaller local models asked for "ONLY JSON" still wrap it in ` ```json ` fences or add prose around it. The parser scans the reply for JSON objects (handling braces inside string values, and skipping any small example object quoted before the real event) so that formatting quirk does not send good extractions to the failure queue — but schema validation afterwards is unchanged, a fenced-but-invalid event still fails, and a reply that is a JSON list is rejected rather than silently keeping one event and dropping the rest.
- **Confidence per field**, not per document: reviewers see exactly which fields to check.
- **Audit trail**: raw model output, prompt version and reviewer decision are stored with every event.

## Stack

Python 3.11+ (stdlib only), Ollama (Qwen3) for live extraction, stdlib `unittest` tests, GitHub Actions CI. The production system this mirrors runs Node.js/TypeScript + MariaDB + React; this repo isolates the extraction core so it can be read in five minutes.

## Disclaimer

All example documents and data are synthetic. No employer code, documents or client data are included.
