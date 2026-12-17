"""Keep every verified fact across repairs; diagnose local formatting failures."""
import json

import pytest

from app.services.assistant_generation_service import AssistantGenerationService
from app.services.scientific_claims import RemoteClaimVerifier
from app.services.llm.base import LLMGenerationError


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


QUARTZ = "The rocks contain quartz."
MICA = "The rocks contain mica."
BAD = "The rocks contain diamonds."
CHUNKS = [{"chunk_id": 1, "publication_id": 1, "chunk_index": 0,
           "publication_title": "Minerals", "page_number": 3, "similarity": .9,
           "text": QUARTZ + " " + MICA}]


def block(text):
    return {"kind": "answer", "text": text, "source_ids": ["chunk-1"]}


class Judge:
    async def generate(self, prompt, **kwargs):
        data = json.loads(prompt)
        return json.dumps({"verdicts": [{"claim_id": c["claim_id"],
            "verdict": "neutral" if "diamonds" in c["text"] else "entailment",
            "evidence_ids": [] if "diamonds" in c["text"] else [
                e["evidence_id"] for e in data["sources"]["chunk-1"]["evidence"]]}
            for c in data["claims"]]})


class Generator:
    def __init__(self, *responses):
        self.responses, self.prompts = responses, []

    async def generate_answer(self, prompt, **kwargs):
        self.prompts.append(prompt)
        response = self.responses[min(len(self.prompts)-1, len(self.responses)-1)]
        return response if isinstance(response, str) else json.dumps({"blocks": response})


async def answer(model, chunks=CHUNKS):
    return await AssistantGenerationService(model, claim_verifier=RemoteClaimVerifier(Judge())).generate(
        question="What minerals occur?", expected_language="en", chunks=chunks,
        conversation=None, detail_percent=100)


async def test_successful_equal_count_repair_keeps_old_and_new_verified_facts():
    model = Generator([block(QUARTZ), block(BAD), block(BAD)], [block(MICA)])
    result = await answer(model)
    assert QUARTZ in result["answer"] and MICA in result["answer"]
    assert BAD not in result["answer"] and len(model.prompts) == 2
    assert QUARTZ in model.prompts[1]


async def test_repair_deduplicates_an_already_verified_fact():
    model = Generator([block(QUARTZ), block(BAD), block(BAD)], [block(QUARTZ), block(MICA)])
    result = await answer(model)
    assert result["answer"].count(QUARTZ) == 1 and MICA in result["answer"]


async def test_two_malformed_candidates_return_an_explicit_technical_failure():
    model = Generator("not-json")
    result = await answer(model)
    assert result["sources"] == [] and len(model.prompts) == 2
    assert "technical" in result["answer"].lower()
    assert "insufficient evidence" not in result["answer"].lower()


async def test_32_claims_in_16_valid_blocks_do_not_erase_the_entire_answer():
    facts = [f"Sample {i} contains quartz." for i in range(32)]
    chunks = [{**CHUNKS[0], "text": " ".join(facts)}]
    model = Generator([block(" ".join(facts[i:i+2])) for i in range(0, 32, 2)])
    result = await answer(model, chunks)
    assert all(fact in result["answer"] for fact in facts)
    assert len(model.prompts) == 1


async def test_cleaned_away_text_is_unavailable_to_generator_and_verifier():
    removed = "PRIVATE_REMOVED_BIBLIOGRAPHIC_TEXT"
    chunks = [{**CHUNKS[0], "text": QUARTZ + "\nReferences:\n" + removed}]
    model = Generator([block(QUARTZ)])

    class ScopedJudge(Judge):
        async def generate(self, prompt, **kwargs):
            assert removed not in prompt
            return await super().generate(prompt, **kwargs)

    result = await AssistantGenerationService(model, claim_verifier=RemoteClaimVerifier(ScopedJudge())).generate(
        question="What minerals occur?", expected_language="en", chunks=chunks,
        conversation=None, detail_percent=100)
    assert removed not in model.prompts[0] and QUARTZ in result["answer"]


async def test_generation_schema_limits_source_ids_to_the_actual_context():
    from app.services.local_llm_service import LocalLLMService
    service = LocalLLMService.__new__(LocalLLMService)

    async def capture(prompt, system_prompt, **kwargs):
        fields = kwargs["response_format"]["properties"]["blocks"]["items"]["properties"]
        assert fields["source_ids"]["items"]["enum"] == ["chunk-1", "chunk-2"]
        assert fields["source_ids"]["maxItems"] == 3
        assert fields["text"]["maxLength"] == 5000
        # Cloud.ru rejects the pattern keyword with HTTP400. Whitespace-only
        # text remains rejected by the server parser, independently of schema.
        assert "pattern" not in fields["text"]
        return '{"blocks": []}'

    service._generate_with_system_prompt = capture
    await service.generate_answer("question", structured_output=True,
                                  allowed_source_ids={"chunk-2", "chunk-1"})


async def test_verifier_provider_generation_fault_is_not_rewritten_as_no_evidence():
    class FailedJudge:
        async def generate(self, prompt, **kwargs):
            raise LLMGenerationError("Provider response was truncated")

    model = Generator([block(QUARTZ)])
    with pytest.raises(LLMGenerationError, match="truncated"):
        await AssistantGenerationService(model, claim_verifier=RemoteClaimVerifier(FailedJudge())).generate(
            question="What minerals occur?", expected_language="en", chunks=CHUNKS,
            conversation=None, detail_percent=100)
    assert len(model.prompts) == 1


async def test_internal_evidence_ids_are_not_published_inside_answer_text():
    marker = "ev-0123456789abcdef01234567"
    model = Generator([block(QUARTZ.rstrip(".") + " (" + marker + ").")])
    result = await answer(model)
    assert marker not in result["answer"]
    assert result["sources"] == []
