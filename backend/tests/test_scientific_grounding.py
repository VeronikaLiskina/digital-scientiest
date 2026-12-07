import json

import pytest

from app.services.assistant_generation_service import AssistantGenerationService
from app.services.llm.base import LLMGenerationError
from app.services.scientific_grounding import ScientificGroundingError, validate_scientific_grounding


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def block(text):
    return json.dumps({"blocks": [{"kind": "answer", "text": text, "source_ids": ["chunk-1"]}]})


class Answers:
    def __init__(self, *answers):
        self.answers = iter(answers)

    async def generate_answer(self, *args, **kwargs):
        return next(self.answers)


async def generate(answers, text):
    return await AssistantGenerationService(Answers(*answers)).generate(
        question="Каков научный вывод?", expected_language="ru", conversation=None, detail_percent=100,
        chunks=[{"chunk_id": 1, "chunk_index": 0, "publication_id": 1, "publication_title": "A geological study", "similarity": 0.9, "text": text}],
    )


async def test_generation_corrects_deposit_misrepresented_as_formation():
    bad = block("Тонштейн относится к Азейской свите.")
    good = block("Тонштейн относится к черемховской свите.")
    result = await generate([bad, good], "We studied the Cheremkhovo Fm. at the Azeisk coal deposit.")
    assert result["answer"] == "Тонштейн относится к черемховской свите."


@pytest.mark.parametrize("claim", [
    "Доказано, что магматизм был непрерывным.",
    "Процесс не был единым непрерывным эпизодом.",
])
async def test_generation_does_not_choose_either_side_of_unresolved_continuity(claim):
    source = "It is impossible to conclude if these were two separate episodes or continuous activity between 137 and 128 Ma."
    result = await generate([block(claim), block(claim)], source)
    assert result["sources"] == []
    assert "подтвердить" in result["answer"]


async def test_generation_preserves_uncertainty_for_the_matching_age():
    source = "The massif formed at 137–128 Ma. Hydrothermal activity could last until ~113 Ma."
    bad = block("Гидротермальная активность продолжалась до 113 млн лет.")
    good = block("Гидротермальная активность могла продолжаться примерно до 113 млн лет.")
    result = await generate([bad, good], source)
    assert "могла" in result["answer"]


async def test_unrelated_uncertain_age_does_not_taint_established_age():
    source = "The massif formed at 137–128 Ma. Hydrothermal activity could last until ~113 Ma."
    result = await generate([block("Массив сформировался около 137–128 млн лет.")], source)
    assert "137–128" in result["answer"]


async def test_generation_does_not_invent_a_leaching_mechanism():
    result = await generate([block("Металлы поступали из пород путём выщелачивания.")] * 2,
                            "The granitoids provided heat and possibly fluids; metals came from host rocks.")
    assert result["sources"] == []
    assert "подтвердить" in result["answer"]


async def test_explicit_uncertainty_is_accepted():
    source = "It is impossible to conclude if these were separate episodes or continuous activity."
    result = await generate([block("Нельзя установить, были ли это отдельные эпизоды или непрерывная активность.")], source)
    assert "Нельзя установить" in result["answer"]


@pytest.mark.parametrize(("bad", "good", "source"), [
    ("Цирконы извлечены из тонстена.", "Цирконы извлечены из тонштейна.", "Accessory zircons from tonstein were dated."),
    ("Венеолитный апатит имеет особое Y/Ho.", "Прожилковый апатит имеет особое Y/Ho.", "Metamorphic veinlet apatite has a distinctive Y/Ho ratio."),
])
async def test_generation_corrects_mistranslated_geological_terms(bad, good, source):
    result = await generate([block(bad), block(good)], source)
    assert result["answer"] == good


async def test_precise_age_with_uncertainty_requires_a_citation_with_that_age():
    result = await generate([block("Возраст составляет 135,76 ± 0,68 млн лет.")] * 2,
                            "The complex formed at 137–128 Ma.")
    assert result["sources"] == []


async def test_age_with_explicit_rounding_can_match_more_precise_evidence():
    result = await generate([block("Возраст около 135,8 ± 0,7 млн лет.")],
                            "Biotite gave an age of 135.76 ± 0.68 Ma.")
    assert "135,8" in result["answer"]


async def test_correcting_an_incorrect_symmetric_error_does_not_assert_it():
    text = "Записать результат как 187,44 ± 0,45 млн лет некорректно: погрешность асимметрична, +0,45/−1,60 млн лет."
    result = await generate([block(text)], "The obtained U-Pb age is 187.44 +0.45 -1.60 Ma.")
    assert result["answer"] == text


def check_claim(text, quote):
    validate_scientific_grounding(
        [{"text": text, "source_ids": ["s"]}],
        [{"source_id": "s", "publication_id": 1, "quote": quote}],
    )


@pytest.mark.parametrize("claim", [
    "Выщелачивание не упомянуто в источнике.",
    "No Bazalton Formation is mentioned in the cited paper.",
    "Базальтонская свита в статье не указана.",
])
def test_absence_of_evidence_can_be_reported(claim):
    check_claim(claim, "The samples come from host rocks at the coal deposit.")


def test_rounded_age_still_needs_uncertainty():
    with pytest.raises(ScientificGroundingError):
        check_claim("Activity lasted until 113 Ma.", "Activity could last until 113.2 Ma.")


def test_established_age_in_separate_clause_is_not_tainted_by_a_hedge():
    check_claim("Crystallization occurred at 128 Ma.",
                "Hydrothermal activity could last until 113 Ma, whereas crystallization is dated at 128 Ma.")


def test_negative_clause_does_not_excuse_positive_unsupported_claim():
    with pytest.raises(ScientificGroundingError):
        check_claim("Выщелачивание не упомянуто; металлы поступали путём выщелачивания.", "Metals came from host rocks.")


def test_formation_absence_exemption_does_not_apply_to_a_later_assertion():
    with pytest.raises(ScientificGroundingError):
        check_claim("No Bazalton Formation is mentioned; Bazalton Formation contains the dated tonstein.",
                    "Tonstein comes from a coal deposit.")


def test_extremely_long_age_is_rejected_without_decimal_exception():
    with pytest.raises(ScientificGroundingError):
        check_claim("Возраст " + "9" * 100 + " ± 0,7 млн лет.", "The age is 135.76 ± 0.68 Ma.")
