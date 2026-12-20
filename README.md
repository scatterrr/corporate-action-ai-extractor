# Corporate Action AI Extractor

Extract structured corporate-action events (dividends, rights issues, stock splits, AGM elections) from exchange/company announcement documents using an open-source LLM (Qwen via Ollama), with a **human verify-and-approve** gate before anything reaches downstream systems.

This is a public, synthetic-data re-implementation of a pattern I built professionally for a securities firm's middle office: operations staff previously read exchange reports and keyed corporate-action details manually every day. Now the model extracts and structures the data, and staff only verify and approve.

## Why human-in-the-loop

Corporate actions move client money and elections have hard deadlines. A model that is 95% right is still wrong 1 time in 20. So the pipeline is:

```
announcement (PDF/text)
  -> LLM extraction (Qwen, local via Ollama - documents never leave the building)
  -> schema validation (types, dates, ISIN/ticker format, option consistency)
  -> confidence scoring per field
  -> review queue: human verifies / corrects / approves
  -> approved event emitted as JSON for downstream election & notification systems
```

Low-confidence or schema-failing extractions are never auto-approved; they are routed to review with the raw model output attached for audit.

## Quick start

```bash
# 1. Run a local model (documents stay on-prem)
ollama pull qwen3:4b
ollama serve

# 2. Extract from a sample announcement (synthetic data)
python3 src/extract.py examples/dividend_announcement.txt

# 3. Run tests (no model needed - uses recorded fixture responses)
python3 -m pytest tests/ -q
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
- **Confidence per field**, not per document: reviewers see exactly which fields to check.
- **Audit trail**: raw model output, prompt version and reviewer decision are stored with every event.

## Stack

Python 3.11+, Ollama (Qwen3), JSON Schema validation, pytest. The production system this mirrors runs Node.js/TypeScript + MariaDB + React; this repo isolates the extraction core so it can be read in five minutes.

## Disclaimer

All example documents and data are synthetic. No employer code, documents or client data are included.
