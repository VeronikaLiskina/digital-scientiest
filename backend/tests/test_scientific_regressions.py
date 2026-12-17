"""Offline corpus regressions; semantic labels are fixtures, not live inference."""
import json
from pathlib import Path

import pytest

from app.services.scientific_claims import RemoteClaimVerifier
from app.services.scientific_grounding import ScientificGroundingError, validate_scientific_grounding


CASES = json.loads((Path(__file__).parents[1] / "evaluation/scientific_regressions.json").read_text(encoding="utf-8"))["cases"]


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def test_original_ten_articles_and_duplicate_publication_are_preserved():
    assert {c["publication_id"] for c in CASES} == {7, 8, 9, 10, 11, 12, 13, 15, 16, 17}
    for case in CASES:
        assert case["source"]["publication_id"] in case["allowed_publication_ids"]
        assert case["question"] and case["source"]["quote"]
        assert case["source"]["source_id"] == f'chunk-{case["source"]["chunk_id"]}'


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_authentic_supported_claims_survive_scientific_checks(case):
    validate_scientific_grounding(
        [{"text": case["supported_claim"], "source_ids": [case["source"]["source_id"]]}],
        [case["source"]],
    )


@pytest.mark.parametrize("case", [c for c in CASES if c["negative_check"] == "deterministic"], ids=lambda c: c["id"])
def test_known_terminology_and_numeric_errors_are_blocked_without_inference(case):
    with pytest.raises(ScientificGroundingError):
        validate_scientific_grounding(
            [{"text": case["unsupported_claim"], "source_ids": [case["source"]["source_id"]]}],
            [case["source"]],
        )


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
async def test_real_corpus_quotes_and_semantic_verdict_contract(case):
    class ControlledModel:
        async def generate(self, prompt, **kwargs):
            request = json.loads(prompt)
            evidence = request["sources"][case["source"]["source_id"]]["evidence"]
            assert evidence
            for item in evidence:
                assert item["quote"] == case["source"]["quote"][item["start"]:item["end"]]
                assert item["source_id"] == case["source"]["source_id"]
            return json.dumps({"verdicts": [
                {"claim_id": c["claim_id"], "verdict": "entailment" if i == 0 else "contradiction",
                 "evidence_ids": [item["evidence_id"] for item in evidence]}
                for i, c in enumerate(request["claims"])
            ]})

    claims = [{"text": case[key], "source_ids": [case["source"]["source_id"]]}
              for key in ("supported_claim", "unsupported_claim")]
    verdicts = await RemoteClaimVerifier(ControlledModel()).verify(claims, [case["source"]])
    assert [v.supported for v in verdicts] == [True, False]
    assert verdicts[0].source_ids == [case["source"]["source_id"]]
    assert verdicts[1].source_ids == []
