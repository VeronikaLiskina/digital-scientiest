import json

import pytest

from app.services.assistant_generation_service import AssistantGenerationService
from app.services.llm.base import LLMRateLimitError
from app.services.scientific_claims import RemoteClaimVerifier


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def block(text, source_ids=None):
    return {"kind": "answer", "text": text, "source_ids": source_ids if source_ids is not None else ["chunk-1"]}


SOURCE = "The Mg series formed at 1.64–1.8 Ga. The Phl-Ilm series formed at 869–851 Ma. The rocks contain quartz."
CHUNKS = [{"chunk_id": 1, "chunk_index": 0, "publication_id": 17,
           "publication_title": "Mantle series", "similarity": .9, "text": SOURCE}]


class Generator:
    def __init__(self, blocks):
        self.blocks = blocks
        self.calls = 0

    async def generate_answer(self, *args, **kwargs):
        self.calls += 1
        return json.dumps({"blocks": self.blocks})


class EvidenceJudge:
    """Only the remote model is substituted; proof resolution and checks are real."""
    def __init__(self, labels=None):
        self.labels = labels or {}
        self.calls = 0

    async def generate(self, prompt, **kwargs):
        self.calls += 1
        data = json.loads(prompt)
        return json.dumps({"verdicts": [
            {"claim_id": c["claim_id"], "verdict": self.labels.get(c["text"], "entailment"),
             "evidence_ids": [e["evidence_id"] for sid in c["source_ids"]
                              for e in data["sources"][sid]["evidence"]]}
            for c in data["claims"]]})


async def answer(generator, judge):
    return await AssistantGenerationService(generator, claim_verifier=RemoteClaimVerifier(judge)).generate(
        question="Каковы результаты исследования?", expected_language="ru", chunks=CHUNKS,
        conversation=None, detail_percent=100)


async def test_bad_date_does_not_destroy_other_verified_claims():
    model = Generator([block("Возраст Mg-серии составляет 1640–1800 млн лет."),
                       block("Возраст Phl–Ilm-серии составляет 1640–1800 млн лет."),
                       block("Породы содержат кварц.")])
    judge = EvidenceJudge()
    result = await answer(model, judge)
    assert "Возраст Mg-серии" in result["answer"]
    assert "Породы содержат кварц." in result["answer"]
    assert "Возраст Phl–Ilm-серии" not in result["answer"]
    assert [s["publication_id"] for s in result["sources"]] == [17]
    assert any(not b["source_ids"] and "не подтвержд" in b["text"] for b in result["answer_blocks"])
    assert model.calls == 1 and judge.calls == 1


async def test_semantically_unrelated_claim_is_excluded_even_with_a_real_citation():
    unsupported = "Исследование доказывает непрерывный магматизм."
    model = Generator([block("Породы содержат кварц."), block(unsupported)])
    result = await answer(model, EvidenceJudge({unsupported: "neutral"}))
    assert "Породы содержат кварц." in result["answer"]
    assert unsupported not in result["answer"]


async def test_one_invalid_citation_does_not_discard_the_valid_claim():
    model = Generator([block("Породы содержат кварц."), block("Породы содержат алмазы.", ["chunk-999"])])
    result = await answer(model, EvidenceJudge())
    assert "Породы содержат кварц." in result["answer"]
    assert "алмазы" not in result["answer"]
    assert model.calls == 1


async def test_sentences_are_checked_independently_inside_one_legacy_block():
    supported = "Породы содержат кварц."
    unsupported = "Породы содержат алмазы."
    model = Generator([block(supported + " " + unsupported)])
    result = await answer(model, EvidenceJudge({unsupported: "contradiction"}))
    assert supported in result["answer"]
    assert unsupported not in result["answer"]


async def test_no_verified_claims_return_a_safe_refusal_after_bounded_attempts():
    unsupported = "Породы содержат алмазы."
    model, judge = Generator([block(unsupported)]), EvidenceJudge({unsupported: "neutral"})
    result = await answer(model, judge)
    assert result["sources"] == []
    assert unsupported not in result["answer"]
    assert "подтвердить" in result["answer"]
    assert model.calls == 2 and judge.calls == 2


async def test_verifier_api_failure_is_not_published_as_absence_of_scientific_data():
    class FailedJudge:
        async def generate(self, *args, **kwargs):
            raise LLMRateLimitError("quota exhausted")
    model = Generator([block("Породы содержат кварц.")])
    with pytest.raises(LLMRateLimitError):
        await answer(model, FailedJudge())
    assert model.calls == 1


async def test_uncited_facts_cannot_be_smuggled_in_an_insufficient_block():
    model = Generator([{"kind": "insufficient", "text": "Породы содержат алмазы.", "source_ids": []}])
    judge = EvidenceJudge()
    result = await answer(model, judge)
    assert "алмазы" not in result["answer"]
    assert result["sources"] == []
    assert judge.calls == 0


async def test_multiple_proof_quotes_from_one_source_are_all_kept():
    chunks = [{**CHUNKS[0], "text": "Zircons yielded 1855 Ma.\n\nZircons also yielded 1844 Ma."}]
    model = Generator([block("Для цирконов получены датировки 1855 и 1844 млн лет.")])

    class TwoQuotes:
        async def generate(self, prompt, **kwargs):
            data = json.loads(prompt)
            evidence = data["sources"]["chunk-1"]["evidence"]
            assert [e["quote"] for e in evidence] == ["Zircons yielded 1855 Ma.", "Zircons also yielded 1844 Ma."]
            return json.dumps({"verdicts": [{"claim_id": "claim-0", "verdict": "entailment",
                "evidence_ids": [e["evidence_id"] for e in evidence]}]})

    result = await AssistantGenerationService(model, claim_verifier=RemoteClaimVerifier(TwoQuotes())).generate(
        question="Каковы датировки цирконов?", expected_language="ru", chunks=chunks,
        conversation=None, detail_percent=100)
    assert "1855 и 1844" in result["answer"]
    assert result["sources"][0]["source_id"] == "chunk-1"
    assert model.calls == 1
