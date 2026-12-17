"""Unit aliases must preserve scientific meaning at both validation stages."""
from decimal import Decimal
import json
from pathlib import Path

import pytest

from app.services.scientific_claims import RemoteClaimVerifier
from app.services.scientific_grounding import ScientificGroundingError, validate_scientific_grounding
from app.services.scientific_measurements import age_measurements


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def grounded(claim, evidence):
    validate_scientific_grounding([{"text": claim, "source_ids": ["s"]}],
        [{"source_id": "s", "publication_id": 1, "quote": evidence}])


@pytest.mark.parametrize("unit,factor", [
    ("Ma", 1), ("ma", 1), ("MA", 1), ("mya", 1), ("MYA", 1), ("Myr", 1),
    ("Ga", 1000), ("ga", 1000), ("gya", 1000), ("Gyr", 1000),
    ("Ма", 1), ("Mа", 1), ("Мa", 1), ("Gа", 1000),
    ("млн лет", 1), ("млн. лет", 1), ("млрд лет", 1000), ("млрд. лет", 1000),
    ("million years", 1), ("billion years", 1000),
])
def test_aliases_normalize_to_ma_with_decimal_precision(unit, factor):
    measurements = age_measurements(f"The sample age is 1.25 {unit}.")
    assert len(measurements) == 1
    assert measurements[0].value == Decimal("1.25") * factor
    assert measurements[0].quantum == Decimal("0.01") * factor


def test_real_hovsgol_pdf_evidence_is_not_rewritten():
    dataset = json.loads((Path(__file__).parents[1] / "evaluation/scientific_baseline_v1.json").read_text(encoding="utf-8"))
    case = next(c for c in dataset["cases"] if c["id"] == "article-077-retest")
    original = next(e["quote"] for e in case["evidence"] if e["id"] == "p17")
    assert "7.76 ± 0.12 and 7.84 ± 0.06 mya" in " ".join(original.split())
    grounded("The lava age is 7.76 ± 0.12 Ma.", original)
    grounded("The lava age is 7.84 ± 0.06 Ma.", original)
    grounded("Возрастные границы — 21–24 и 7,8 млн лет.", original)


@pytest.mark.parametrize("claim,evidence", [
    ("Возраст составляет 7800 млн лет.", "The sample age is 7.8 mya."),
    ("Возраст составляет 7,8 млрд лет.", "The sample age is 7.8 mya."),
    ("Возраст составляет 7,76 ± 1,2 млн лет.", "The sample age is 7.76 ± 0.12 mya."),
    ("Возраст составляет 7,77 ± 0,12 млн лет.", "The sample age is 7.76 ± 0.12 mya."),
    ("Возраст Mg-серии составляет 850 млн лет.", "The Mg series is dated at 1800 mya. The Phl-Ilm series is dated at 850 mya."),
    ("Возраст составляет 1200 млн лет.", "The sample may be 1.2 gya old."),
])
def test_aliases_do_not_allow_wrong_units_errors_objects_or_lost_hedges(claim, evidence):
    with pytest.raises(ScientificGroundingError):
        grounded(claim, evidence)


@pytest.mark.parametrize("text", [
    "There are 77 samples and 600 m of relief.",
    "The pressure is 10 MPa.", "The value is 10 Myanmar.", "10 Myriad objects.",
    "10 mya_suffix", "10 mya2", "identifier10mya", "-10 mya", "10 Ma/year",
    "A change of 10 млн лет/год.", "10 Ma^-1", "10 Ma⁻¹",
    "10 Ma−1", "10 Ma-1", "10 Myr^{-1}",
    "1 and 10 Myr^{-1}", "1 ± 0.1 and 10 ± 0.2 Ma/year",
])
def test_bare_numbers_partial_tokens_and_rates_are_not_geological_ages(text):
    assert age_measurements(text) == []


@pytest.mark.parametrize("claim,evidence", [
    ("The sample age is 10 Ma.", "The duration lasted 10 Myr."),
    ("The duration was 10 Myr.", "The sample age is 10 mya."),
    ("Возраст составляет 10 млн лет.", "Продолжительность перерыва составляет 10 млн лет."),
    ("The sample age is 10 Ma.", "The sample age is 100 Ma and the duration was 10 Myr."),
    ("The duration was 100 Myr.", "The sample age is 100 Ma and the duration was 10 Myr."),
])
def test_explicit_age_and_duration_are_not_interchangeable(claim, evidence):
    with pytest.raises(ScientificGroundingError):
        grounded(claim, evidence)


@pytest.mark.parametrize("claim,evidence", [
    ("The sample age is 10 Ma.", "The sample age is 10 Myr."),
    ("Продолжительность перерыва составляет 10 млн лет.", "The duration was 10 Ma."),
    ("Возраст составляет 1200 млн лет.", "The sample is dated at 1.2 Gа."),
    ("The sample age is 10 Ma.", "The sample ages are 10 Ma / 20 Ma."),
    ("The sample age is 100 Ma.", "The sample age is 100 Ma and the duration was 10 Myr."),
    ("The duration was 10 Myr.", "The sample age is 100 Ma and the duration was 10 Myr."),
    ("The sample age is 10 ± 1 Ma.", "The sample ages are 10 ± 1 Ma / 20 ± 2 Ma."),
    ("The sample age is 100 Ma.", "The duration was 10 Myr and the sample is 100 Ma old."),
])
def test_explicit_temporal_context_is_preserved_across_notations(claim, evidence):
    grounded(claim, evidence)


async def test_mya_is_accepted_against_full_source_and_exact_selected_evidence():
    quotation = "The sample age is 7.76 ± 0.12 mya."
    claim = {"text": "Возраст составляет 7,76 ± 0,12 млн лет.", "source_ids": ["s"]}
    grounded(claim["text"], quotation)

    class RecordedModel:
        async def generate(self, prompt, **kwargs):
            data = json.loads(prompt)
            return json.dumps({"verdicts": [{"claim_id": "claim-0", "verdict": "entailment",
                "evidence_ids": [e["evidence_id"] for e in data["sources"]["s"]["evidence"]]}]})

    verdict = (await RemoteClaimVerifier(RecordedModel()).verify([claim],
        [{"source_id": "s", "publication_id": 1, "quote": quotation}]))[0]
    assert verdict.supported
    assert verdict.evidence[0]["quote"] == quotation
    grounded(claim["text"], verdict.evidence[0]["quote"])
