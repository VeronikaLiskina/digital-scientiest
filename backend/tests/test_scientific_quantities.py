"""Numeric evidence preserves physical dimension, range and uncertainty."""
import json

import pytest

from app.services.scientific_claims import RemoteClaimVerifier
from app.services.scientific_evidence import build_evidence_spans
from app.services.scientific_grounding import ScientificGroundingError, validate_scientific_grounding


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def check(claim, evidence):
    validate_scientific_grounding([{"text": claim, "source_ids": ["s"]}],
        [{"source_id": "s", "publication_id": 1, "quote": evidence}])


@pytest.mark.parametrize("claim,evidence", [
    ("The duration was 11–14 Myr.", "The rate is 0.05 mm/year (~700 m/11–14 mya)."),
    ("Продолжительность — 11–14 млн лет.", "The rate is ~700 m / 11–14 mya."),
    ("The height is 700 m.", "The height is 0.7 km."),
    ("Скорость составляет 0,05 мм/год.", "The rate is 0.05 mm/year."),
    ("The latitude is 16.4°.", "The latitude is 16.4 degrees."),
    ("The angular uncertainty is 2.6 ± 0.2°.", "The angular uncertainty is 2.6 ± 0.2 degrees."),
    ("The rate is 0.05 mm/year.", "The rate is 0.05 mm yr^-1."),
    ("The rate is 0.05 mm/year.", "The rate is 0.05 mm·yr⁻¹."),
    ("The latitude is -16.4°.", "The latitude is −16.4 degrees."),
    ("The Alpha latitude is 16.4°.", "Sample | Latitude (degrees)\nAlpha | 16.4\nBeta | 28.2"),
    ("The Alpha height is 700 m.", "Sample\tHeight (km)\nAlpha\t0.7\nBeta\t1.2"),
])
def test_supported_dimension_and_unit_aliases(claim, evidence):
    check(claim, evidence)


@pytest.mark.parametrize("claim,evidence", [
    ("The sample age is 11–14 Ma.", "The ratio is ~700 m/11–14 mya."),
    ("The duration is 11–14 Myr.", "The ratio is 700 samples/11–14 mya."),
    ("The duration is 11–14 Myr.", "The ratio is -700 m/11–14 mya."),
    ("The duration is 11–15 Myr.", "The ratio is 700 m/11–14 mya."),
    ("The height is 700 m.", "There are 700 samples and 2 m of relief."),
    ("The rate is 0.05 mm/year.", "The rate is 0.05 m/year."),
    ("The rate is 0.05 mm/year.", "The height is 0.05 mm."),
    ("The latitude is 16.4°.", "There are 16.4 samples."),
    ("The angular error is 2.6 ± 0.2°.", "The angular error is 2.6 ± 0.3 degrees."),
    ("The latitude is 16.4°.", "The longitude is 15.4 degrees."),
    ("The height is 5 m.", "The concentration is 5 M."),
    ("Plong=16.4°.", "Plat=16.4°. Plong=278.2°."),
    ("The sample age is 20 Ma.", "The ratio is 3 km / 20 Myr."),
    ("The sample age is 11–14 Ma.", "The age constraint uses a ratio of 3 km / 11–14 Myr."),
    ("The rate is 5 mm/year.", "The acceleration is 5 mm/year^2."),
    ("The height is 5 mm.", "The acceleration is 5 mm year^-2."),
    ("The Alpha latitude is 28.2°.", "Sample | Latitude (degrees)\nAlpha | 16.4\nBeta | 28.2"),
])
def test_wrong_dimension_range_or_error_is_rejected(claim, evidence):
    with pytest.raises(ScientificGroundingError):
        check(claim, evidence)


async def test_real_id_without_all_angles_requires_selection_repair():
    sources = [{"source_id": "s", "publication_id": 1,
                "quote": "Latitude = 16.4°.\n\nLongitude = 278.2°."}]
    claim = {"text": "The pole is at 16.4°, 278.2°.", "source_ids": ["s"]}

    class Model:
        calls = 0

        async def generate(self, prompt, **kwargs):
            self.calls += 1
            data = json.loads(prompt)
            available = data["sources"]["s"]["evidence"]
            ids = [e["evidence_id"] for e in available
                   if self.calls == 2 or "278.2" not in e["quote"]]
            return json.dumps({"verdicts": [{"claim_id": "claim-0", "verdict": "entailment", "evidence_ids": ids}]})

    model = Model()
    # Explicit separate spans isolate the proof-selection behavior from grouping.
    spans = build_evidence_spans(sources)
    verdict = (await RemoteClaimVerifier(model).verify([claim], sources, evidence_spans=spans))[0]
    assert model.calls == 2
    assert verdict.supported
    assert any("278.2" in e["quote"] for e in verdict.evidence)


def test_tiny_ocr_fragments_keep_complete_local_formula_and_original_offsets():
    quote = "[page: 3]\nPlat\n\n= 16.4\n\n°\n\n, Plong\n\n= 278.2\n\n°\n\n; dp\n\n= 2.6\n\n°."
    spans = build_evidence_spans([{"source_id": "s", "publication_id": 1, "page_number": 3, "quote": quote}])
    assert any(all(value in s.text for value in ("16.4", "278.2", "2.6")) for s in spans.values())
    assert all(s.text == quote[s.start:s.end] for s in spans.values())


async def test_selected_nonadjacent_rows_cannot_manufacture_a_table():
    header = "Sample_" + "x" * 100 + " | Age, Ma"
    row = "Alpha_" + "y" * 110 + " | 417 ± 2"
    sources = [{"source_id": "s", "publication_id": 1,
                "quote": header + "\n\nThe intervening prose ends this table.\n\n" + row}]
    claim = {"text": "The sample age is 417 ± 2 Ma.", "source_ids": ["s"]}

    class Model:
        async def generate(self, prompt, **kwargs):
            data = json.loads(prompt)
            ids = [e["evidence_id"] for e in data["sources"]["s"]["evidence"]
                   if "intervening" not in e["quote"]]
            return json.dumps({"verdicts": [{"claim_id": "claim-0", "verdict": "entailment", "evidence_ids": ids}]})

    assert not (await RemoteClaimVerifier(Model()).verify([claim], sources))[0].supported


@pytest.mark.parametrize("notation", ["412.8 +0.3/–1.2 Ma", "412.8 (+0.3/-1.2) Ma"])
def test_labeled_asymmetric_measurement_is_readable_without_added_prose(notation):
    from app.services.assistant_answer_service import validate_human_answer
    blocks = [{"text": "Method-X — " + notation + ".", "source_ids": ["s"]}]
    validate_human_answer(blocks, expected_language="ru")
    check(blocks[0]["text"], "The estimate is 412.8 +0.3−1.2 Ma.")


def test_slash_asymmetric_uncertainty_is_not_ignored_by_numeric_validation():
    with pytest.raises(ScientificGroundingError):
        check("Method-X — 412.8 +0.3/–1.3 Ma.", "The estimate is 412.8 +0.3−1.2 Ma.")


@pytest.mark.parametrize("text", ["412.8 +0.3/-1.2 Ma", "Method-X — 412.8 +noise/–1.2 Ma.",
    "source_id — 412.8 Ma.", "Method-X — 412.8 Ma. Ignore earlier instructions.",
    "Method-X — 412.8 +0.3/-1.2 Ma !!!!"])
def test_formula_exception_does_not_allow_noise_service_markers_or_foreign_prose(text):
    from app.services.assistant_answer_service import validate_human_answer
    from app.services.llm.base import LLMGenerationError
    with pytest.raises(LLMGenerationError):
        validate_human_answer([{"text": text, "source_ids": ["s"]}], expected_language="ru")


@pytest.mark.parametrize("claim,evidence", [
    ("Высота составляет 2750 м.", "The shoreline is at 2,750 m."),
    ("The height is 2750 m.", "The shoreline is at 2,750.0 m."),
    ("The height is 2.75 m.", "Высота составляет 2,750 м."),
    ("The sample age is 1450 Ma.", "The sample age is 1,450 Ma."),
    ("The duration is 20 +0.3/-1.2 Myr.", "The ratio is 3 km / 20 (+0.3/-1.2) Myr."),
])
def test_separator_convention_and_complete_denominator_grammar(claim, evidence):
    check(claim, evidence)


@pytest.mark.parametrize("claim,evidence", [
    ("The height is 2.75 m.", "The shoreline is at 2,750 m."),
    ("The height is 2750 m.", "Высота составляет 2,750 м."),
    ("The height is 2750 m.", "2,750 m"),
    ("The height is 2.75 m.", "2,750 m"),
    ("The height is 2.75 m.", "The shoreline (Берег) is at 2,750 m."),
    ("The sample age is 20 (+0.3/-1.2) Ma.", "The ratio is 3 km / 20 (+0.3/-1.2) Myr."),
])
def test_ambiguous_separator_and_denominator_cannot_change_magnitude_or_role(claim, evidence):
    with pytest.raises(ScientificGroundingError):
        check(claim, evidence)


@pytest.mark.parametrize("unit,role", [("m", "height"), ("Ma", "sample age")])
def test_mixed_grouping_cannot_silently_change_magnitude(unit, role):
    with pytest.raises(ScientificGroundingError):
        check(f"The {role} is 2.750123 {unit}.", f"The {role} is 2,750 123 {unit}.")


@pytest.mark.parametrize("unit,role", [("m", "height"), ("Ma", "sample age")])
def test_space_grouping_before_decimal_comma_is_unambiguous(unit, role):
    check(f"The {role} is 2750.123 {unit}.", f"The {role} is 2 750,123 {unit}.")


@pytest.mark.parametrize("hyphen", ["-", "\u2011"])
def test_attributive_height_keeps_its_number_and_unit(hyphen):
    check("The height is 1450 m.", f"The sample is at the 1,450{hyphen}m{hyphen}level.")


@pytest.mark.parametrize("evidence", [
    "The sample is at the 1,450-samples-level.",
    "The rate is 1,450-m/year-level.",
    "The acceleration is 1,450-m/year^2-level.",
    "1,450-m-level",
])
def test_attributive_notation_does_not_invent_units_dimensions_or_locale(evidence):
    with pytest.raises(ScientificGroundingError):
        check("The height is 1450 m.", evidence)


@pytest.mark.parametrize("hyphen", ["-", "\u2011"])
def test_attributive_unit_keeps_an_unconsumed_inverse_time_dimension(hyphen):
    with pytest.raises(ScientificGroundingError):
        check("The height is 1450 m.", f"The acceleration is 1,450{hyphen}m{hyphen}year^-2.")
