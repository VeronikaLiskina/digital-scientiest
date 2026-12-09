import pytest

from app.services.source_relevance import (
    build_topic_overview_query,
    extract_relevance_tokens,
    filter_relevant_sources,
)
from app.services.assistant_retrieval_service import AssistantRetrievalService


@pytest.fixture(autouse=True)
async def prepare_test_database():
    # These are pure relevance checks; never touch the shared test database.
    yield


@pytest.mark.parametrize("instruction", [
    "Расскажи", "Объясни", "Опиши", "Поясни",
    "Подробно расскажи", "Пожалуйста, расскажи",
    "Можешь рассказать", "Можете мне объяснить", "Кратко опиши",
])
def test_answer_instructions_do_not_hide_matching_scientific_evidence(instruction):
    question = f"{instruction} о вулканизме"
    relevant = {"text": "Вулканизм обусловлен подъёмом магмы.", "similarity": .75}
    unrelated = {"text": "Песчаники состоят из кварца и полевого шпата.", "similarity": .75}

    assert filter_relevant_sources(question, [unrelated, relevant], limit=5) == [relevant]


def test_instruction_removal_preserves_scientific_subject_and_qualifiers():
    assert extract_relevance_tokens("Подробно объясни, пожалуйста, поздний вулканизм") == {
        "поздний", "вулканизм",
    }
    assert filter_relevant_sources(
        "Пожалуйста, расскажи", [{"text": "Вулканизм", "similarity": .75}], limit=5,
    ) == []


def test_archive_instruction_wrapper_does_not_require_passage_to_mention_database():
    relevant = {"text": "Вулканизм обусловлен подъёмом магмы.", "similarity": .75}
    unrelated = {"text": "База содержит статьи о песчаниках.", "similarity": .75}
    assert filter_relevant_sources(
        "Можешь рассказать о вулканизме по статьям из базы?",
        [unrelated, relevant], limit=5,
    ) == [relevant]


def test_modal_and_archive_words_outside_instruction_wrappers_are_preserved():
    assert "мочь" in extract_relevance_tokens("Может ли вулканизм влиять на климат?")
    assert {"статья", "база"} <= extract_relevance_tokens("Статьи описывают строение базы")


@pytest.mark.parametrize("question,passage", [
    ("MIS?", "MIS identifies marine isotope stages."),
    ("U-Pb?", "The zircon U-Pb date constrains crystallization."),
    ("U–Pb?", "The zircon U-Pb date constrains crystallization."),
    ("U-Pb?", "The zircon U—Pb date constrains crystallization."),
])
def test_known_short_scientific_identifiers_require_matching_evidence(question, passage):
    relevant = {"text": passage, "similarity": .75}
    unrelated = {"text": "Basalts contain olivine and pyroxene.", "similarity": .75}

    assert filter_relevant_sources(question, [unrelated, relevant], limit=5) == [relevant]


def test_short_identifier_support_does_not_accept_arbitrary_short_words():
    assert extract_relevance_tokens("abc ab 12 Pb U") == set()
    assert filter_relevant_sources("abc?", [{"text": "abc", "similarity": .99}], limit=5) == []


def test_isotope_identifier_requires_both_elements_as_one_named_system():
    assert filter_relevant_sources(
        "U-Pb?", [{"text": "Pb contamination in basalt", "similarity": .99}], limit=5,
    ) == []


@pytest.mark.parametrize("question,expected", [
    ("Tell me about volcanism", "volcanism"),
    ("Tell about volcanism", "volcanism"),
    ("Talk about volcanism", "volcanism"),
    ("Explain volcanism", "volcanism"),
    ("Расскажи о вулканизме", "вулканизме"),
    ("Можешь рассказать о вулканизме?", "вулканизме"),
    ("Расскажи о возрасте вулканизма", None),
    ("Tell me about volcanism and its age", None),
    ("Объясни, как вулканизм влияет на климат", None),
    ("Каков возраст вулканизма?", None),
])
def test_topic_overview_normalization_is_limited_to_one_unqualified_subject(question, expected):
    assert build_topic_overview_query(question) == expected


@pytest.mark.parametrize("question,expected", [
    ("Tell me about volcanism", "volcanism"),
    ("Расскажи о вулканизме", "вулканизме"),
    ("Tell me about volcanism and its age", "Tell me about volcanism and its age"),
])
async def test_overview_reranking_scores_focused_topic_exactly_once(question, expected):
    calls = []

    class Reranker:
        def rerank(self, query, candidates, *, limit):
            calls.append(query)
            return []

    service = AssistantRetrievalService(repository=None, embedding_service=None,
        reranker_factory=Reranker, query_translator=None)
    await service._rerank(Reranker(), question, [], 6)
    assert calls == [expected]
