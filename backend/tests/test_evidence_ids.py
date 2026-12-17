"""Server-owned proof IDs preserve the original source and cannot expand scope."""
from dataclasses import replace
import json

import pytest

from app.services.llm.base import LLMGenerationError, LLMRateLimitError
from app.services.scientific_claims import RemoteClaimVerifier


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


SOURCES = [{"source_id": "s", "publication_id": 77, "page_number": 17,
            "source_file_id": 42, "source_file_hash": "pdf-hash",
            "quote": "The lava age is 7.76 ± 0.12 mya. It may record rapid uplift."},
           {"source_id": "other", "publication_id": 100, "page_number": 3,
            "quote": "The rocks contain diamonds."}]
CLAIM = {"text": "The lava age is 7.76 ± 0.12 Ma.", "source_ids": ["s"]}


def catalog(sources=SOURCES):
    from app.services.scientific_evidence import build_evidence_spans
    return build_evidence_spans(sources)


def first_id(data, source="s"):
    return data["sources"][source]["evidence"][0]["evidence_id"]


def result(ids, label="entailment", cid="claim-0"):
    return {"verdicts": [{"claim_id": cid, "verdict": label, "evidence_ids": ids}]}


def test_spans_are_exact_immutable_provenance_bound_slices():
    spans = catalog()
    assert spans and len(spans) == len(set(spans))
    for evidence_id, span in spans.items():
        source = next(s for s in SOURCES if s["source_id"] == span.source_id)
        assert evidence_id == span.evidence_id
        assert span.text == source["quote"][span.start:span.end]
        assert span.page_number == source["page_number"]
        assert span.publication_id == source["publication_id"]
    span = next(s for s in spans.values() if s.source_id == "s")
    assert span.source_file_id == 42 and span.source_file_hash == "pdf-hash"
    with pytest.raises(AttributeError):
        span.text = "Edited date 9 Ma"


def test_removed_bibliography_is_not_addressable_as_evidence():
    source = {**SOURCES[0], "quote": "The lava age is 7.76 Ma.\nReferences:\nPRIVATE_REMOVED_TAIL"}
    spans = catalog([source])
    assert "7.76" in " ".join(s.text for s in spans.values())
    assert not any("PRIVATE_REMOVED_TAIL" in s.text for s in spans.values())


async def test_verifier_resolves_original_quotation_from_an_id():
    class Model:
        async def generate(self, prompt, **kwargs):
            data = json.loads(prompt)
            assert "other" not in data["sources"]
            fields = kwargs["response_format"]["properties"]["verdicts"]["items"]["properties"]
            assert "evidence_ids" in fields and "evidence" not in fields
            return json.dumps(result([first_id(data)]))

    verdict = (await RemoteClaimVerifier(Model()).verify([CLAIM], SOURCES))[0]
    assert verdict.supported and verdict.source_ids == ["s"]
    assert verdict.evidence[0]["quote"] in SOURCES[0]["quote"]
    assert verdict.evidence[0]["page_number"] == 17


@pytest.mark.parametrize("bad", ["unknown", "foreign", "duplicate", "empty"])
async def test_invalid_proof_retries_only_id_selection_and_never_approves(bad):
    spans = catalog()
    foreign = next(s.evidence_id for s in spans.values() if s.source_id == "other")

    class Model:
        calls = 0

        async def generate(self, prompt, **kwargs):
            self.calls += 1
            data = json.loads(prompt)
            valid = first_id(data)
            ids = {"unknown": ["made-up"], "foreign": [foreign],
                   "duplicate": [valid, valid], "empty": []}[bad]
            return json.dumps(result(ids))

    model = Model()
    verdict = (await RemoteClaimVerifier(model).verify([CLAIM], SOURCES))[0]
    assert not verdict.supported and model.calls == 2
    assert verdict.reason in {"invalid_evidence_id", "empty_evidence"}


async def test_selection_repair_accepts_id_without_rewriting_claim():
    class Model:
        calls = 0

        async def generate(self, prompt, **kwargs):
            self.calls += 1
            data = json.loads(prompt)
            assert data["claims"][0]["text"] == CLAIM["text"]
            return json.dumps(result(["bad"] if self.calls == 1 else [first_id(data)]))

    model = Model()
    assert (await RemoteClaimVerifier(model).verify([CLAIM], SOURCES))[0].supported
    assert model.calls == 2


async def test_selected_id_does_not_override_numeric_checks():
    class Model:
        calls = 0

        async def generate(self, prompt, **kwargs):
            self.calls += 1
            return json.dumps(result([first_id(json.loads(prompt))]))

    for text in ("The lava age is 7.76 ± 1.2 Ma.", "The lava age is 7.76 Ga."):
        verdict = (await RemoteClaimVerifier(Model()).verify([{**CLAIM, "text": text}], SOURCES))[0]
        assert not verdict.supported


async def test_multiple_ids_from_one_source_preserve_separate_quotations():
    source = {**SOURCES[0], "quote": "Zircons yielded 1855 Ma.\n\nZircons also yielded 1844 Ma."}

    class Model:
        async def generate(self, prompt, **kwargs):
            data = json.loads(prompt)
            return json.dumps(result([e["evidence_id"] for e in data["sources"]["s"]["evidence"]]))

    verdict = (await RemoteClaimVerifier(Model()).verify(
        [{"text": "Zircons yielded 1855 and 1844 Ma.", "source_ids": ["s"]}], [source]))[0]
    assert verdict.supported
    assert len(verdict.evidence) == 2
    assert all(e["quote"] in source["quote"] for e in verdict.evidence)


async def test_provider_failure_during_selection_repair_is_not_neutrality():
    class Model:
        calls = 0

        async def generate(self, prompt, **kwargs):
            self.calls += 1
            if self.calls == 2:
                raise LLMRateLimitError("quota exhausted")
            return json.dumps(result(["bad"]))

    with pytest.raises(LLMRateLimitError):
        await RemoteClaimVerifier(Model()).verify([CLAIM], SOURCES)


async def test_foreign_or_tampered_catalog_provenance_cannot_approve():
    spans = catalog()
    key = next(k for k, s in spans.items() if s.source_id == "s")
    spans[key] = replace(spans[key], page_number=999)

    class Model:
        async def generate(self, *args, **kwargs):
            return json.dumps(result([key]))

    with pytest.raises(LLMGenerationError):
        await RemoteClaimVerifier(Model()).verify([CLAIM], SOURCES, evidence_spans=spans)
