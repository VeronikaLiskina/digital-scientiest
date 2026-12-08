"""Terminology checks are local and must never initialize the shared test DB."""

import pytest

from app.services.scientific_grounding import ScientificGroundingError


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def hints(evidence, language="ru"):
    from app.services.scientific_glossary import render_glossary_hints

    return render_glossary_hints(evidence, language)


def validate(text, evidence, language="ru"):
    from app.services.scientific_glossary import validate_glossary_terms

    return validate_glossary_terms(text, evidence, language)


@pytest.mark.parametrize("evidence, expected, unrelated", [
    ("A hydrocarbon-rich fluid migrated.", "углеводородный флюид", "тонштейн"),
    ("Zircons from tonstein were dated.", "тонштейн", "алевролит"),
    ("Metamorphic veinlet apatite was analyzed.", "прожилковый апатит", "тонштейн"),
    ("The host rock is siltstone.", "алевролит", "прожилковый апатит"),
    ("В пробе присутствует прожилковый апатит.", "прожилковый апатит", "алевролит"),
])
def test_hints_select_only_terms_present_in_evidence(evidence, expected, unrelated):
    rendered = hints(evidence)
    assert expected in rendered
    assert unrelated not in rendered


def test_irrelevant_evidence_has_no_glossary_hints():
    assert hints("Zircons from granite.") == ""
    assert hints("") == ""


def test_english_hints_preserve_original_term_and_language():
    rendered = hints("Прожилковый апатит из алевролита.", "en")
    assert "veinlet apatite" in rendered
    assert "siltstone" in rendered
    assert "Use" in rendered


@pytest.mark.parametrize("claim,evidence", [
    ("Флюид гидрокарбонатный.", "A hydrocarbon fluid was trapped."),
    ("Гидрокарбонатные флюиды мигрировали.", "Hydrocarbon-rich fluids migrated."),
    ("Цирконы из тонстена.", "Zircons from tonstein."),
    ("Венеолитный апатит метаморфический.", "Metamorphic veinlet apatite."),
    ("Вмещающая порода — силикит.", "The host rock is siltstone."),
    ("A bicarbonate fluid migrated.", "A hydrocarbon fluid migrated."),
    ("A hydrogen-carbonate fluid migrated.", "A hydrocarbon fluid migrated."),
])
def test_mistranslations_are_rejected_against_their_evidence(claim, evidence):
    with pytest.raises(ScientificGroundingError):
        validate(claim, evidence)


@pytest.mark.parametrize("claim,evidence", [
    ("Углеводородный флюид мигрировал.", "Hydrocarbon fluid migrated."),
    ("Возраст тонштейна установлен.", "The tonstein was dated."),
    ("Изучен прожилковый апатит.", "Veinlet apatite was studied."),
    ("Порода — алевролит.", "Siltstone was sampled."),
    ("Studied veinlet apatite in siltstone and tonstein.", "Veinlet apatite in siltstone and tonstein."),
    ("Флюид гидрокарбонатный.", "Bicarbonate fluid was trapped."),
    ("Флюид гидрокарбонатный.", "Hydrocarbon and hydrogen carbonate fluids were trapped."),
    ("Флюид гидрокарбонатный.", "Hydrocarbon and bicarbonate fluids were trapped."),
    ("Флюид гидрокарбонатный.", "Углеводородный и гидрокарбонатный флюиды."),
    ("Порода — силикит.", "Siltstone and silicite were sampled."),
])
def test_correct_terms_and_distinct_terms_supported_by_evidence_are_preserved(claim, evidence):
    assert validate(claim, evidence) is None


@pytest.mark.parametrize("claim", [
    "Флюид не гидрокарбонатный, а углеводородный.",
    "Гидрокарбонатный флюид не упомянут в источнике.",
    "Нет доказательств присутствия гидрокарбонатного флюида.",
    "Это не гидрокарбонатный флюид.",
    "Перевод hydrocarbon fluid как «гидрокарбонатный флюид» неверен.",
    "Hydrocarbon fluid ошибочно переведён как гидрокарбонатный флюид.",
    "Hydrocarbon fluid is not a bicarbonate fluid.",
    "The translation 'bicarbonate fluid' is incorrect.",
])
def test_negative_assertions_and_explicit_translation_corrections_are_preserved(claim):
    assert validate(claim, "Hydrocarbon fluid migrated.") is None


@pytest.mark.parametrize("claim", [
    "Гидрокарбонатный флюид не упомянут; гидрокарбонатный флюид мигрировал.",
    "Флюид не только гидрокарбонатный, но и насыщен металлами.",
    "Не исключается гидрокарбонатный флюид.",
    "Гидрокарбонатный флюид не влияет на возраст.",
    "Перевод неверен, но флюид гидрокарбонатный.",
    "Неверный перевод исправлен, гидрокарбонатный флюид мигрировал.",
    "Перевод «гидрокарбонатный флюид» неверен, гидрокарбонатный флюид мигрировал.",
])
def test_an_unrelated_negative_or_correction_does_not_excuse_positive_mistranslation(claim):
    with pytest.raises(ScientificGroundingError):
        validate(claim, "Hydrocarbon fluid migrated.")


@pytest.mark.parametrize("evidence", [
    "Hydrocarbon fluid migrated. No bicarbonate fluid was detected.",
    "Hydrocarbon fluid migrated; bicarbonate fluid is not reported.",
    "Hydrocarbon fluid is incorrectly translated as bicarbonate fluid.",
])
def test_evidence_mentions_of_rejected_bicarbonate_do_not_support_positive_claim(evidence):
    with pytest.raises(ScientificGroundingError):
        validate("Флюид гидрокарбонатный.", evidence)


def test_unrelated_evidence_does_not_activate_a_terminology_rule():
    assert validate("Гидрокарбонатный флюид.", "No fluid composition was reported.") is None
