import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from extract import parse_model_output, validate_event  # noqa: E402

GOOD = {
    "event_type": "cash_dividend",
    "issuer": "Example Holdings Limited",
    "ticker": "EXMPL",
    "ex_date": "2027-03-10",
    "record_date": "2027-03-11",
    "payment_date": "2027-03-25",
    "options": [{"option_id": "cash", "description": "Cash dividend",
                 "amount_per_share": 0.42, "currency": "HKD"}],
    "election_deadline": "2027-03-18T16:00:00+08:00",
}



class TestExtraction(unittest.TestCase):
    def test_good_extraction_goes_to_review_not_auto_approved(self):
        result = parse_model_output(json.dumps(GOOD))
        assert result.status == "pending_review"
        assert result.event["status"] == "pending_review"
        assert result.errors == []


    def test_non_json_output_fails_safely_with_raw_kept_for_audit(self):
        result = parse_model_output("The dividend is 0.42 HKD.")
        assert result.status == "extraction_failed"
        assert result.raw_model_output.startswith("The dividend")


    def test_invented_amount_type_is_rejected(self):
        bad = {**GOOD, "options": [{"option_id": "cash", "description": "Cash",
                                    "amount_per_share": "about forty cents", "currency": "HKD"}]}
        assert any("amount_per_share" in e for e in validate_event(bad))


    def test_impossible_date_order_is_rejected(self):
        bad = {**GOOD, "ex_date": "2027-04-01"}  # after payment date
        assert any("ex_date is after payment_date" in e for e in validate_event(bad))


    def test_unknown_event_type_is_rejected(self):
        bad = {**GOOD, "event_type": "merger_magic"}
        assert validate_event(bad)

    def test_out_of_range_confidence_is_rejected(self):
        bad = {**GOOD, "confidence": {"ex_date": 1.7}}
        assert any("confidence" in e for e in validate_event(bad))

    # --- Real model replies: wrapping is tolerated, schema is not loosened ---

    def test_markdown_fenced_json_is_accepted(self):
        result = parse_model_output("```json\n" + json.dumps(GOOD) + "\n```")
        assert result.status == "pending_review"
        assert result.event["ticker"] == "EXMPL"

    def test_prose_around_json_is_accepted_and_raw_kept_for_audit(self):
        raw = "Here is the extracted event:\n" + json.dumps(GOOD) + "\nHope that helps."
        result = parse_model_output(raw)
        assert result.status == "pending_review"
        assert result.raw_model_output == raw

    def test_example_object_before_the_real_event_is_skipped(self):
        raw = 'Format: {"event_type": "..."}\n' + json.dumps(GOOD)
        result = parse_model_output(raw)
        assert result.status == "pending_review"
        assert result.event["issuer"] == GOOD["issuer"]

    def test_braces_inside_string_values_do_not_break_parsing(self):
        event = {**GOOD, "issuer": "Example {Holdings} Limited"}
        result = parse_model_output("```\n" + json.dumps(event) + "\n```")
        assert result.status == "pending_review"
        assert result.event["issuer"] == "Example {Holdings} Limited"

    def test_fenced_but_schema_invalid_output_still_fails(self):
        bad = {**GOOD, "event_type": "merger_magic"}
        result = parse_model_output("```json\n" + json.dumps(bad) + "\n```")
        assert result.status == "extraction_failed"
        assert any("event_type" in e for e in result.errors)

    def test_non_object_json_fails_safely_instead_of_crashing(self):
        for raw in (json.dumps([GOOD]), json.dumps("cash dividend"), "42", ""):
            result = parse_model_output(raw)
            assert result.status == "extraction_failed", raw
            assert result.raw_model_output == raw


if __name__ == "__main__":
    unittest.main()
