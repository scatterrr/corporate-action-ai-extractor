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


if __name__ == "__main__":
    unittest.main()
