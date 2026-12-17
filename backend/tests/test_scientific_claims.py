import json

import pytest

from app.services.llm.base import LLMGenerationError
from app.services.scientific_grounding import ScientificGroundingError, validate_scientific_grounding


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def grounded(claim, evidence):
    return validate_scientific_grounding([{"text": claim, "source_ids": ["s"]}],
        [{"source_id": "s", "publication_id": 1, "quote": evidence}])


@pytest.mark.parametrize("claim,evidence", [
    ("Возраст Mg-серии составляет 900 млн лет.", "The Mg series formed at 1.64–1.8 Ga."),
    ("Возраст Mg-серии составляет 1,64–1,8 млрд лет.", "The Mg series formed at 869–851 Ma."),
    ("Возраст Phl–Ilm-серии составляет 1,64–1,8 млрд лет.", "The Mg series formed at 1.64–1.8 Ga. The Phl-Ilm series formed at 869–851 Ma."),
    ("Возраст обеих серий Mg и Phl–Ilm аналогичен.", "The Mg series formed at 1.64–1.8 Ga. The Phl-Ilm series formed at 869–851 Ma."),
    ("Возраст составляет 1855 ± 5 млн лет.", "Ages, Ma: unrelated column 1855 5; no unit-bound age is stated."),
])
def test_unsupported_age_or_object_association_is_rejected(claim, evidence):
    with pytest.raises(ScientificGroundingError):
        grounded(claim, evidence)


@pytest.mark.parametrize("claim,evidence", [
    ("Возраст Mg-серии составляет 1640–1800 млн лет.", "The Mg series formed at 1.64–1.8 Ga."),
    ("Возраст составляет 1,855 ± 0,005 млрд лет.", "Zircons have an age of 1855 ± 5 Ma."),
    ("Возраст около 135,8 ± 0,7 млн лет.", "Biotite yielded 135.76 ± 0.68 Ma."),
    ("Возраст составляет 1855 ± 5 млн лет.", "Zircons yielded ages of 1855 ± 5 and 1844 ± 1 Ma."),
    ("Возраст составляет 1844 ± 1 млн лет.", "Zircons yielded ages of 1855 ± 5 and 1844 ± 1 Ma."),
    ("Возраст Phl–Ilm-серии составляет 869–851 млн лет.", "The Mg series formed at 1.64–1.8 Ga. The Phl-Ilm series formed at 869–851 Ma."),
    ("Возраст Phl–Ilm-серии составляет 869 млн лет.", "For the Phl-Ilm series, mica ages are 869 and 851 Ma."),
    ("Возраст около 1950 млн лет.", "Muscovite dating yielded 1947 ± 7.8 Ma."),
    ("Возраст Mg-серии составляет 1640–1800 млн лет.", "The Mg series is dated in the range from 1640 to 1800 Ma."),
    ("Возраст составляет 1947 ± 7,8 млн лет.", "Мусковит датирован: 1947 ± 7.8 Ма."),
])
def test_supported_age_units_ranges_and_shared_units_are_accepted(claim, evidence):
    grounded(claim, evidence)


async def test_entailment_requires_an_existing_evidence_id_from_the_claimed_source():
    from app.services.scientific_claims import RemoteClaimVerifier

    class Model:
        calls = 0

        async def generate(self, prompt, **kwargs):
            self.calls += 1
            return json.dumps({"verdicts": [{"claim_id": "claim-0", "verdict": "entailment",
                "evidence_ids": ["invented-evidence-for-900-Ma"]}]})

    model = Model()
    verdicts = await RemoteClaimVerifier(model).verify(
        [{"text": "Crystallization occurred at 900 Ma.", "source_ids": ["s"]}],
        [{"source_id": "s", "publication_id": 1, "quote": "Crystallization occurred at 1855 Ma."}],
    )
    assert verdicts[0].supported is False
    assert verdicts[0].reason == "invalid_evidence_id"
    assert model.calls == 2


@pytest.mark.parametrize("response", [
    {"verdicts": []},
    {"verdicts": [{"claim_id": "claim-999", "verdict": "entailment", "evidence_ids": []}]},
    {"verdicts": [{"claim_id": "claim-0", "verdict": "entailment", "evidence_ids": []}] * 2},
])
async def test_missing_unknown_or_duplicate_verdicts_never_approve_claims(response):
    from app.services.scientific_claims import RemoteClaimVerifier

    class Model:
        async def generate(self, *args, **kwargs):
            return json.dumps(response)

    with pytest.raises(LLMGenerationError):
        await RemoteClaimVerifier(Model()).verify(
            [{"text": "Mantle melting formed basalt.", "source_ids": ["s"]}],
            [{"source_id": "s", "publication_id": 1, "quote": "Mantle melting formed basalt."}],
        )


@pytest.mark.parametrize("label,supported", [("entailment", True), ("neutral", False), ("contradiction", False)])
async def test_semantic_verdicts_keep_source_binding(label, supported):
    from app.services.scientific_claims import RemoteClaimVerifier

    class Model:
        async def generate(self, prompt, **kwargs):
            request = json.loads(prompt)
            assert request["claims"][0]["source_ids"] == ["s"]
            assert "other" not in request["sources"]
            return json.dumps({"verdicts": [{"claim_id": "claim-0", "verdict": label,
                "evidence_ids": [e["evidence_id"] for e in request["sources"]["s"]["evidence"]]}]})

    verdicts = await RemoteClaimVerifier(Model()).verify(
        [{"text": "Плавление мантии привело к образованию базальтов.", "source_ids": ["s"]}],
        [{"source_id": "s", "publication_id": 1, "quote": "Mantle melting formed basalt."},
         {"source_id": "other", "publication_id": 99, "quote": "PRIVATE_OTHER_SOURCE"}],
    )
    assert verdicts[0].supported is supported
    assert verdicts[0].source_ids == (["s"] if supported else [])


def test_claim_splitting_preserves_decimal_ages_and_citations():
    from app.services.scientific_claims import split_claim_blocks
    result = split_claim_blocks([{"text": "Возраст составляет 1.855 млрд лет. Породы содержат кварц.", "source_ids": ["s"]}])
    assert result == [
        {"text": "Возраст составляет 1.855 млрд лет.", "source_ids": ["s"]},
        {"text": "Породы содержат кварц.", "source_ids": ["s"]},
    ]


@pytest.mark.parametrize("name", ["В.И. Вернадского", "В. И. Вернадского", "V. I. Vernadsky", "А. Иванова"])
def test_claim_splitting_keeps_initials_with_their_surname(name):
    from app.services.scientific_claims import split_claim_blocks
    text = f"Экспонаты переданы музеем {name}. Коллекция включает минералы."
    assert split_claim_blocks([{"text": text, "source_ids": ["s"]}]) == [
        {"text": f"Экспонаты переданы музеем {name}.", "source_ids": ["s"]},
        {"text": "Коллекция включает минералы.", "source_ids": ["s"]},
    ]


@pytest.mark.parametrize("sign", ["+–", "+−", "+ -", "±"])
def test_explicit_typeset_plus_minus_is_a_supported_uncertainty(sign):
    grounded("Возраст амфибола составляет 1853,9 ± 3,8 млн лет.", f"Возраст амфибола 1853.9 {sign} 3.8 млн. лет.")
    with pytest.raises(ScientificGroundingError):
        grounded("Возраст амфибола составляет 1853,9 ± 38 млн лет.", f"Возраст амфибола 1853.9 {sign} 3.8 млн. лет.")


def test_shared_units_cannot_cross_source_boundaries():
    with pytest.raises(ScientificGroundingError):
        grounded("Возраст составляет 1855 ± 5 млн лет.", "Ratio 1855 ± 5 and\n1844 ± 1 Ma")


def test_similar_ages_with_overlapping_uncertainties_are_not_rejected():
    grounded("Возраст Mg и Phl–Ilm серий аналогичен.",
             "The Mg series is dated at 100 ± 5 Ma. The Phl-Ilm series is dated at 102 ± 5 Ma.")


def test_respective_dates_keep_their_object_order():
    evidence = "Mg and Phl-Ilm series yielded 1800 and 850 Ma, respectively."
    grounded("Возраст Mg-серии составляет 1800 млн лет.", evidence)
    with pytest.raises(ScientificGroundingError):
        grounded("Возраст Mg-серии составляет 850 млн лет.", evidence)


def test_similar_mineral_assemblages_are_not_treated_as_similar_ages():
    grounded("Mg and Phl-Ilm series have similar mineral assemblages.",
             "The Mg series formed at 1800 Ma. The Phl-Ilm series formed at 850 Ma. Both series have quartz and feldspar.")


async def test_another_claims_source_cannot_be_used_as_evidence():
    from app.services.scientific_claims import RemoteClaimVerifier

    class Model:
        calls = 0
        foreign_id = None

        async def generate(self, prompt, **kwargs):
            self.calls += 1
            data = json.loads(prompt)
            if self.calls == 1:
                self.foreign_id = data["sources"]["other"]["evidence"][0]["evidence_id"]
            return json.dumps({"verdicts": [
                {"claim_id": c["claim_id"],
                 "verdict": "entailment" if c["claim_id"] == "claim-0" else "neutral",
                 "evidence_ids": [self.foreign_id] if c["claim_id"] == "claim-0" else []}
                for c in data["claims"]]})

    model = Model()
    verdicts = await RemoteClaimVerifier(model).verify(
        [{"text": "The rocks contain diamonds.", "source_ids": ["s"]},
         {"text": "Another claim.", "source_ids": ["other"]}],
        [{"source_id": "s", "quote": "The rocks contain quartz."},
         {"source_id": "other", "quote": "The rocks contain diamonds."}])
    assert not any(v.supported for v in verdicts)
    assert verdicts[0].reason == "invalid_evidence_id"
    assert verdicts[1].reason == "neutral"
    assert model.calls == 2
