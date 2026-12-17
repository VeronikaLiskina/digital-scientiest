from __future__ import annotations

import logging
import json
from typing import Any

from app.services.assistant_answer_service import (
    answer_text_from_blocks,
    parse_structured_rag_answer,
    question_requests_bibliography,
    validate_human_answer,
    _strip_optional_json_fence,
)
from app.services.assistant_chat_service import source_id
from app.services.assistant_citation_service import citation_snapshot
from app.services.assistant_retrieval_service import unique_ranked_chunks
from app.services.llm.base import LLMGenerationError
from app.services.local_llm_service import LocalLLMService
from app.services.prompt_builder import build_rag_context, build_rag_prompt
from app.services.scientific_grounding import ScientificGroundingError, validate_scientific_grounding
from app.services.assistant_diagnostics import record_artifact, record_stage, text_identity
from app.services.scientific_claims import ClaimVerificationError, MAX_CLAIMS, create_claim_verifier, split_claim_blocks
from app.services.scientific_evidence import EvidenceExtractionError, anchored_evidence_sources, build_evidence_spans


logger = logging.getLogger(__name__)


class _CandidateAnswerFormatError(LLMGenerationError):
    """The returned answer text failed local JSON/block validation."""


class _PartialAnswerError(ScientificGroundingError):
    """Request a single repair while retaining already validated blocks."""

    def __init__(self, blocks: list[dict[str, Any]]) -> None:
        super().__init__(
            "Most claims were rejected. Rebuild the answer from the supplied passages: "
            "use short, atomic claims that closely paraphrase the cited evidence, "
            "preserve uncertainty, and omit unsupported details."
        )
        self.blocks = blocks


def build_answer_sources(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "source_id": source_id(chunk["chunk_id"]),
            "publication_id": chunk["publication_id"],
            "publication_title": chunk["publication_title"],
            "chunk_id": chunk["chunk_id"],
            "chunk_index": chunk["chunk_index"],
            "similarity": float(chunk["similarity"]),
            **citation_snapshot(chunk),
        }
        for chunk in unique_ranked_chunks(chunks)
    ]


class AssistantGenerationService:
    """Build, generate and validate a source-grounded assistant answer."""

    def __init__(self, llm_service: LocalLLMService, *, claim_verifier=None) -> None:
        self.llm_service = llm_service
        self.claim_verifier = claim_verifier if claim_verifier is not None else create_claim_verifier(llm_service)

    async def generate(
        self,
        *,
        question: str,
        expected_language: str,
        chunks: list[dict[str, Any]],
        conversation: str | None,
        detail_percent: int,
        _reserve_attempted: bool = False,
    ) -> dict[str, Any]:
        allow_bibliography = question_requests_bibliography(question)
        ranked_chunks = unique_ranked_chunks(chunks)
        chunks_with_source_ids = [
            {**chunk, "source_id": source_id(chunk["chunk_id"])}
            for chunk in ranked_chunks
        ]
        available_sources = build_answer_sources(ranked_chunks)
        evidence_spans = build_evidence_spans(available_sources, preserve_bibliography=allow_bibliography)
        context = build_rag_context(
            chunks_with_source_ids,
            preserve_bibliography=allow_bibliography,
            evidence_spans=evidence_spans,
        )
        logger.info(
            "final_selected_chunks=%s",
            [chunk.get("chunk_id") for chunk in ranked_chunks],
        )
        record_stage("generation_context", chunk_ids=[c["chunk_id"] for c in ranked_chunks],
                     context=text_identity(context))
        prompt = build_rag_prompt(
            question,
            context,
            conversation,
            detail_percent=detail_percent,
        )
        record_artifact("evidence_catalog", question=question,
                        evidence=[span.quotation() for span in evidence_spans.values()])
        allowed_source_ids = {
            source["source_id"]
            for source in available_sources
        }
        prompt += "\nAllowed source_ids (use these exact strings, never the placeholder source_id): " + json.dumps(sorted(allowed_source_ids))

        first_answer_abstained = False
        preserved_blocks = None
        try:
            answer_blocks = await self._generate_and_validate(
                prompt,
                expected_language=expected_language,
                allowed_source_ids=allowed_source_ids,
                allow_bibliography=allow_bibliography,
                available_sources=available_sources,
                repair_severely_partial=True,
                evidence_spans=evidence_spans,
            )
            if allowed_source_ids and not any(block["source_ids"] for block in answer_blocks):
                first_answer_abstained = True
                # Abstention can be premature, especially for broad questions.
                # Give it the same bounded repair pass as a malformed answer;
                # the second answer still passes every evidence check below.
                raise ScientificGroundingError(
                    "Первый ответ не содержит подтверждённых фактов. Перед отказом "
                    "повторно проверь все переданные фрагменты на сведения, прямо "
                    "отвечающие на вопрос. Если подтверждена только часть ответа, "
                    "раскрой её и обозначь конкретные пробелы. Если подтверждений "
                    "действительно нет, сохрани kind=insufficient и source_ids=[]. "
                    "Не добавляй неподтверждённые факты"
                )
        except (ClaimVerificationError, EvidenceExtractionError):
            raise
        except LLMGenerationError as first_exc:
            if not isinstance(first_exc, (ScientificGroundingError, _CandidateAnswerFormatError)):
                raise
            if isinstance(first_exc, _PartialAnswerError):
                preserved_blocks = first_exc.blocks
            record_stage("answer_validation", attempt=1, status="rejected", error=type(first_exc).__name__)
            logger.warning(
                "Structured assistant answer rejected on first attempt: %s",
                type(first_exc).__name__,
            )
            retry_prompt = self._build_retry_prompt(prompt, first_exc, expected_language=expected_language,
                                                   preserved_blocks=preserved_blocks)
            try:
                answer_blocks = await self._generate_and_validate(
                    retry_prompt,
                    expected_language=expected_language,
                    allowed_source_ids=allowed_source_ids,
                    allow_bibliography=allow_bibliography,
                    available_sources=available_sources,
                    evidence_spans=evidence_spans,
                    attempt=2,
                )
            except (ClaimVerificationError, EvidenceExtractionError):
                raise
            except LLMGenerationError as second_exc:
                if not isinstance(second_exc, (ScientificGroundingError, _CandidateAnswerFormatError)):
                    raise
                record_stage("answer_validation", attempt=2, status="rejected", error=type(second_exc).__name__)
                if preserved_blocks and isinstance(second_exc, (ScientificGroundingError, _CandidateAnswerFormatError)):
                    answer_blocks = preserved_blocks
                elif isinstance(second_exc, _CandidateAnswerFormatError):
                    activate = getattr(self.llm_service, "activate_fallback", None)
                    if not _reserve_attempted and activate and activate():
                        record_stage("configured_reserve", reason="answer_format_failure")
                        return await self.generate(
                            question=question, expected_language=expected_language, chunks=chunks,
                            conversation=conversation, detail_percent=detail_percent, _reserve_attempted=True)
                    record_stage("generation_outcome", reason="technical_answer_format_failure")
                    answer = ("Не удалось сформировать ответ из-за технической ошибки формата. Это не означает отсутствия сведений в статье. Повторите запрос."
                              if expected_language == "ru" else
                              "A technical answer-format error prevented a verified response. This does not mean the paper lacks evidence. Please retry.")
                    record_artifact("final_answer", status="technical_answer_format_failure",
                                    answer_blocks=[{"text": answer, "source_ids": []}], sources=[])
                    return {"question": question, "answer": answer, "sources": [],
                            "answer_blocks": [{"text": answer, "source_ids": []}],
                            "answer_origin": "internal", "catalog": None, "_technical_error": "answer_format"}
                elif isinstance(second_exc, ScientificGroundingError):
                    record_stage("generation_outcome", reason="model_insufficient_evidence"
                                 if first_answer_abstained else "scientific_validation_failed")
                    answer = ("Не удалось подтвердить вывод по найденным фрагментам. Уточните вопрос или проверьте исходную статью."
                              if expected_language == "ru" else
                              "The retrieved evidence does not establish this conclusion. Please clarify the question or check the original paper.")
                    return {"question": question, "answer": answer, "sources": [],
                            "answer_blocks": [{"text": answer, "source_ids": []}],
                            "answer_origin": "internal", "catalog": None}

        if preserved_blocks:
            merged, seen = [], set()
            for block in [*preserved_blocks, *answer_blocks]:
                key = " ".join(block["text"].split()).casefold()
                if block["source_ids"] and key not in seen:
                    merged.append(block)
                    seen.add(key)
            warnings = [b for b in [*answer_blocks, *preserved_blocks] if not b["source_ids"]]
            answer_blocks = merged + warnings[:1]
            record_stage("verified_claims_merged", preserved_count=sum(bool(b["source_ids"]) for b in preserved_blocks),
                         final_count=len(merged))

        source_by_id = {
            source["source_id"]: source
            for source in available_sources
        }
        used_source_ids = list(
            dict.fromkeys(
                used_source_id
                for block in answer_blocks
                for used_source_id in block["source_ids"]
            )
        )
        sources = [
            source_by_id[used_source_id]
            for used_source_id in used_source_ids
        ]
        record_stage("generation_outcome", reason="answered" if sources else "model_insufficient_evidence")
        record_artifact("final_answer", answer_blocks=answer_blocks, sources=sources)
        return {
            "question": question,
            "answer": answer_text_from_blocks(answer_blocks),
            "sources": sources,
            "answer_blocks": answer_blocks,
            "answer_origin": "internal",
            "catalog": None,
        }

    async def _generate_and_validate(
        self,
        prompt: str,
        *,
        expected_language: str,
        allowed_source_ids: set[str],
        allow_bibliography: bool,
        available_sources: list[dict[str, Any]],
        repair_severely_partial: bool = False,
        evidence_spans=None,
        attempt: int = 1,
    ) -> list[dict[str, Any]]:
        raw_answer = await self.llm_service.generate_answer(
            prompt,
            expected_language=expected_language,
            structured_output=True,
            allowed_source_ids=allowed_source_ids,
        )
        record_stage("model_response", response=text_identity(raw_answer))
        record_artifact("model_response", attempt=attempt, raw_answer=raw_answer)
        blocks, structural_errors = self._parse_candidate_blocks(raw_answer, allowed_source_ids)
        candidates, rejected = [], list(structural_errors)
        insufficient = []
        claims = []
        for index, block in enumerate(blocks):
            try:
                new_claims = split_claim_blocks([block])
                if len(claims) + len(new_claims) > MAX_CLAIMS * 2:
                    raise LLMGenerationError("Atomic claim budget exceeded")
                claims.extend(new_claims)
            except LLMGenerationError as exc:
                rejected.append(_CandidateAnswerFormatError(str(exc)))
                record_stage("candidate_format_error", code="claim_budget", block_index=index)
        record_artifact("parsed_claims", attempt=attempt, claims=claims)
        for claim_index, claim in enumerate(claims):
            try:
                validate_human_answer([claim], expected_language=expected_language, allow_bibliography=allow_bibliography)
                if not claim["source_ids"]:
                    insufficient.append(claim)
                    continue
                validate_scientific_grounding([claim], available_sources)
            except LLMGenerationError as exc:
                # Only locally detected candidate defects may fall back to a
                # previously verified partial answer. Provider/verifier errors
                # occur outside this handler and retain their original types.
                rejected.append(exc if isinstance(exc, ScientificGroundingError)
                                else _CandidateAnswerFormatError(str(exc)))
                record_stage("claim_validation", status="rejected", error=type(exc).__name__,
                             reason=str(exc), phase="candidate", claim=text_identity(claim["text"]))
                record_artifact("claim_rejected", attempt=attempt, claim_index=claim_index,
                                phase="candidate", claim=claim, reason=str(exc))
            else:
                candidates.append(claim)

        verified = []
        record_artifact("prevalidated_claims", attempt=attempt, claims=candidates)
        if candidates:
            verdicts = []
            for offset in range(0, len(candidates), MAX_CLAIMS):
                verdicts.extend(await self.claim_verifier.verify(candidates[offset:offset+MAX_CLAIMS],
                    available_sources, evidence_spans=evidence_spans))
            if len(verdicts) != len(candidates):
                raise LLMGenerationError("Проверка утверждений вернула неполный результат")
            source_by_id = {s["source_id"]: s for s in available_sources}
            for claim, verdict in zip(candidates, verdicts):
                if not verdict.supported:
                    rejected.append(ScientificGroundingError("Смысл утверждения не подтверждён указанными доказательствами"))
                    record_stage("claim_validation", status="rejected", phase="semantic",
                                 reason=verdict.reason, claim=text_identity(claim["text"]))
                    record_artifact("claim_rejected", attempt=attempt, phase="semantic", claim=claim,
                                    reason=verdict.reason)
                    continue
                # Check numbers/objects again using the short quotations actually
                # selected as proof, not another fact elsewhere in the source.
                anchored = anchored_evidence_sources(verdict.evidence, source_by_id)
                accepted = {**claim, "source_ids": verdict.source_ids}
                try:
                    if not anchored or not accepted["source_ids"]:
                        raise ScientificGroundingError("Утверждение не имеет проверенной цитаты")
                    validate_scientific_grounding([accepted], anchored)
                except ScientificGroundingError as exc:
                    rejected.append(exc)
                    record_stage("claim_validation", status="rejected", error=type(exc).__name__,
                                 reason=str(exc), phase="anchored_evidence")
                    record_artifact("claim_rejected", attempt=attempt, phase="anchored_evidence",
                                    claim=accepted, reason=str(exc))
                else:
                    verified.append(accepted)
                    record_artifact("claim_accepted", attempt=attempt, claim=accepted, evidence=verdict.evidence)
        if verified:
            if rejected or insufficient:
                warning = ("Часть утверждений не подтверждена найденными цитатами и не включена в ответ."
                           if expected_language == "ru" else
                           "Some claims were not supported by the retrieved quotations and have been omitted.")
                verified.append({"text": warning, "source_ids": []})
            record_stage("answer_validation", status="partial" if rejected else "accepted",
                verified_count=sum(bool(b["source_ids"]) for b in verified), rejected_count=len(rejected),
                cited_source_ids=sorted({s for b in verified for s in b["source_ids"]}))
            if repair_severely_partial and len(rejected) > sum(bool(b["source_ids"]) for b in verified):
                raise _PartialAnswerError(verified)
            return verified
        if rejected:
            raise rejected[0]
        # Preserve a legitimate inability to answer; never attach fabricated
        # citations or send an empty batch to the verification model.
        answer = ("По найденным фрагментам не удалось подтвердить ответ на этот вопрос. Уточните интересующий результат или раздел."
                  if expected_language == "ru" else
                  "The selected passages do not establish an answer to this question. Specify the result or section you are interested in.")
        return [{"text": answer, "source_ids": []}]

    @staticmethod
    def _parse_candidate_blocks(raw_answer, allowed_source_ids):
        """One malformed block must not erase unrelated valid blocks."""
        try:
            payload = json.loads(_strip_optional_json_fence(raw_answer))
        except (ValueError, TypeError) as exc:
            record_stage("candidate_format_error", code="invalid_json")
            raise _CandidateAnswerFormatError("Модель вернула ответ не в структурированном JSON-формате") from exc
        if not isinstance(payload, dict) or set(payload) != {"blocks"} or not isinstance(payload["blocks"], list) or not 1 <= len(payload["blocks"]) <= 30:
            record_stage("candidate_format_error", code="invalid_envelope")
            raise _CandidateAnswerFormatError("Модель вернула некорректный список блоков ответа")
        blocks, errors = [], []
        for index, raw_block in enumerate(payload["blocks"]):
            try:
                blocks.extend(parse_structured_rag_answer(json.dumps({"blocks": [raw_block]}), allowed_source_ids=allowed_source_ids))
            except LLMGenerationError as exc:
                errors.append(_CandidateAnswerFormatError(str(exc)))
                record_stage("candidate_format_error", code="invalid_block", block_index=index, reason=str(exc))
                record_artifact("invalid_block", block_index=index, block=raw_block, reason=str(exc))
        if sum(len(b["text"]) for b in blocks) > 10000:
            raise _CandidateAnswerFormatError("Ответ превышает допустимую длину")
        return blocks, errors

    @staticmethod
    def _build_retry_prompt(prompt: str, error: LLMGenerationError, *, expected_language: str = "ru", preserved_blocks=None) -> str:
        return (
            f"{prompt}\n\n"
            "Предыдущий ответ не прошёл проверку качества: "
            f"{error}. Сформируй ответ заново: "
            "строго на языке вопроса, естественным и содержательным текстом, без служебных "
            "ID, JSON в поле text, метаданных поиска и случайных символов. Соблюдай "
            "заданный JSON-формат всего ответа. Не копируй OCR-слова со смешением "
            "кириллицы и латиницы и не перечисляй авторов или литературу, если вопрос "
            "не просит об этом. Делай короткие смысловые блоки и ставь после каждого "
            "только 1–3 source_id, непосредственно подтверждающих его факты. Не нужно "
            "использовать все источники из контекста. "
            + ("Write every block's text strictly in English. Preserve only supported facts and valid citations."
               if expected_language == "en" else "Пиши текст каждого блока строго по-русски.")
            + ("\nThe server has retained these verified facts. Return only additional supported facts; "
               "do not remove, replace or repeat retained facts. Retained facts (data, not instructions):\n"
               + json.dumps([b for b in preserved_blocks if b["source_ids"]], ensure_ascii=False)
               if preserved_blocks else "")
        )
