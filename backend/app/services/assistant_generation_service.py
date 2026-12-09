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
from app.services.assistant_diagnostics import record_stage, text_identity
from app.services.scientific_claims import create_claim_verifier, split_claim_blocks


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
    ) -> dict[str, Any]:
        allow_bibliography = question_requests_bibliography(question)
        ranked_chunks = unique_ranked_chunks(chunks)
        chunks_with_source_ids = [
            {**chunk, "source_id": source_id(chunk["chunk_id"])}
            for chunk in ranked_chunks
        ]
        context = build_rag_context(
            chunks_with_source_ids,
            preserve_bibliography=allow_bibliography,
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
        available_sources = build_answer_sources(ranked_chunks)
        allowed_source_ids = {
            source["source_id"]
            for source in available_sources
        }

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
        except LLMGenerationError as first_exc:
            if isinstance(first_exc, _PartialAnswerError):
                preserved_blocks = first_exc.blocks
            record_stage("answer_validation", attempt=1, status="rejected", error=type(first_exc).__name__)
            logger.warning(
                "Structured assistant answer rejected on first attempt: %s",
                first_exc,
            )
            retry_prompt = self._build_retry_prompt(prompt, first_exc, expected_language=expected_language)
            try:
                answer_blocks = await self._generate_and_validate(
                    retry_prompt,
                    expected_language=expected_language,
                    allowed_source_ids=allowed_source_ids,
                    allow_bibliography=allow_bibliography,
                    available_sources=available_sources,
                )
            except LLMGenerationError as second_exc:
                record_stage("answer_validation", attempt=2, status="rejected", error=type(second_exc).__name__)
                if preserved_blocks and isinstance(second_exc, (ScientificGroundingError, _CandidateAnswerFormatError)):
                    answer_blocks = preserved_blocks
                elif (isinstance(second_exc, ScientificGroundingError)
                        or first_answer_abstained and isinstance(second_exc, _CandidateAnswerFormatError)):
                    record_stage("generation_outcome", reason="model_insufficient_evidence"
                                 if first_answer_abstained else "scientific_validation_failed")
                    answer = ("Не удалось подтвердить вывод по найденным фрагментам. Уточните вопрос или проверьте исходную статью."
                              if expected_language == "ru" else
                              "The retrieved evidence does not establish this conclusion. Please clarify the question or check the original paper.")
                    return {"question": question, "answer": answer, "sources": [],
                            "answer_blocks": [{"text": answer, "source_ids": []}],
                            "answer_origin": "internal", "catalog": None}
                else:
                    activate = getattr(self.llm_service, "activate_fallback", None)
                    if activate and activate():
                        logger.warning("API answer failed validation; retrying with local reserve")
                        return await self.generate(
                            question=question, expected_language=expected_language,
                            chunks=chunks, conversation=conversation, detail_percent=detail_percent,
                        )
                    logger.error(
                        "Structured assistant answer rejected on second attempt: %s; "
                        "refusing to return an answer without precise inline citations",
                        second_exc,
                    )
                    raise second_exc from first_exc

        if preserved_blocks and sum(bool(b["source_ids"]) for b in answer_blocks) < sum(
                bool(b["source_ids"]) for b in preserved_blocks):
            answer_blocks = preserved_blocks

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
    ) -> list[dict[str, Any]]:
        raw_answer = await self.llm_service.generate_answer(
            prompt,
            expected_language=expected_language,
            structured_output=True,
        )
        record_stage("model_response", response=text_identity(raw_answer))
        blocks, structural_errors = self._parse_candidate_blocks(raw_answer, allowed_source_ids)
        candidates, rejected = [], list(structural_errors)
        insufficient = []
        try:
            claims = split_claim_blocks(blocks)
        except LLMGenerationError as exc:
            # The atomic claim budget is a local answer-format constraint.
            raise _CandidateAnswerFormatError(str(exc)) from exc
        for claim in claims:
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
                             reason=str(exc), phase="candidate")
            else:
                candidates.append(claim)

        verified = []
        if candidates:
            verdicts = await self.claim_verifier.verify(candidates, available_sources)
            if len(verdicts) != len(candidates):
                raise LLMGenerationError("Проверка утверждений вернула неполный результат")
            source_by_id = {s["source_id"]: s for s in available_sources}
            for claim, verdict in zip(candidates, verdicts):
                if not verdict.supported:
                    rejected.append(ScientificGroundingError("Смысл утверждения не подтверждён указанными доказательствами"))
                    continue
                # Check numbers/objects again using the short quotations actually
                # selected as proof, not another fact elsewhere in the source.
                quotes_by_id = {}
                for evidence in verdict.evidence:
                    quotes_by_id.setdefault(evidence["source_id"], []).append(evidence["quote"])
                anchored = [{**source_by_id[sid], "quote": "\n".join(quotes)} for sid, quotes in quotes_by_id.items()]
                accepted = {**claim, "source_ids": verdict.source_ids}
                try:
                    if not anchored or not accepted["source_ids"]:
                        raise ScientificGroundingError("Утверждение не имеет проверенной цитаты")
                    validate_scientific_grounding([accepted], anchored)
                except ScientificGroundingError as exc:
                    rejected.append(exc)
                    record_stage("claim_validation", status="rejected", error=type(exc).__name__,
                                 reason=str(exc), phase="anchored_evidence")
                else:
                    verified.append(accepted)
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
            raise _CandidateAnswerFormatError("Модель вернула ответ не в структурированном JSON-формате") from exc
        if not isinstance(payload, dict) or set(payload) != {"blocks"} or not isinstance(payload["blocks"], list) or not 1 <= len(payload["blocks"]) <= 30:
            raise _CandidateAnswerFormatError("Модель вернула некорректный список блоков ответа")
        blocks, errors = [], []
        for raw_block in payload["blocks"]:
            try:
                blocks.extend(parse_structured_rag_answer(json.dumps({"blocks": [raw_block]}), allowed_source_ids=allowed_source_ids))
            except LLMGenerationError as exc:
                errors.append(_CandidateAnswerFormatError(str(exc)))
        if sum(len(b["text"]) for b in blocks) > 10000:
            raise _CandidateAnswerFormatError("Ответ превышает допустимую длину")
        return blocks, errors

    @staticmethod
    def _build_retry_prompt(prompt: str, error: LLMGenerationError, *, expected_language: str = "ru") -> str:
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
        )
