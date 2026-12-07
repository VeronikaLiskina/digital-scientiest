"""Conservative local checks for specific scientific attribution failures.

Not a general entailment model. No gold answers, added facts or network calls.
"""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from app.services.llm.base import LLMGenerationError
from app.services.scientific_query_expansion import expand_scientific_query_terms


class ScientificGroundingError(LLMGenerationError):
    pass


SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-ZА-ЯЁ])")
HEDGE = re.compile(
    r"(?:возможн|вероятн|предполож|мог(?:ла|ли|ло|ут)|может|невозможно|нельзя|недостаточн|"
    r"не\s+(?:доказан|установлен|позволя)|доказательств[^.]{0,40}нет|"
    r"\b(?:could|may|might|cannot|uncertain|possibly|probably)\b|not\s+(?:proven|established))", re.I,
)
UNRESOLVED_CONTINUITY = re.compile(
    r"(?:impossible to conclude|cannot conclude|not possible to conclude|невозможно|нельзя|недостаточн)"
    r"[^.!?]{0,240}(?:continuous|непрерывн)", re.I,
)
CONTINUITY = re.compile(r"\b(?:continuous|непрерывн\w*)", re.I)
AGE = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(?:Ma\b|Myr\b|млн(?:\s*лет)?)", re.I)
AGE_PAIR = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*±\s*(\d+(?:[.,]\d+)?)\s*(?:Ma\b|Myr\b|млн(?:\s*лет)?)", re.I)
RU_FORMATION = re.compile(r"\b([А-Яа-яЁё-]{4,})\s+свит\w*", re.I)
EN_FORMATION = re.compile(r"\b([A-Z][A-Za-z-]{2,})\s+(?:Fm\.?|Formation)\b")
CLAUSE_BREAK = re.compile(
    r"\n|;|,\s*(?:поэтому|следовательно|но|тогда\s+как|however|therefore|thus|whereas|while|but)\b", re.I,
)
ABSENCE = re.compile(
    r"не\s+(?:упомянут|указан|описан|приведен|приведён|подтвержден|подтверждён)\w*|"
    r"\b(?:not\s+(?:mentioned|reported|described|supported)|no\s+.{0,80}(?:mentioned|reported|described))\b",
    re.I,
)


def _clauses(text):
    return [part for sentence in SENTENCES.split(text) for part in CLAUSE_BREAK.split(sentence)]


def _name_forms(name):
    return [word.replace("y", "i") for word in expand_scientific_query_terms(name, original_terms=[name], stopwords=set())]


def _same_name(left, right):
    return any(len(a) >= 5 and len(b) >= 5 and a[:min(len(a), len(b), 8)] == b[:min(len(a), len(b), 8)]
               for a in _name_forms(left) for b in _name_forms(right))


def _formation_names(text):
    return [m[1] for m in EN_FORMATION.finditer(text)] + [m[1] for m in RU_FORMATION.finditer(text)]


def _rounded_matches(claim, value):
    claim = claim.replace(",", ".")
    precision = len(claim.rsplit(".", 1)[1]) if "." in claim else 0
    if max(len(claim), len(value)) > 28:
        return False
    try:
        return Decimal(value.replace(",", ".")).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP) == Decimal(claim)
    except InvalidOperation:
        return False


def validate_scientific_grounding(blocks, sources):
    source_by_id = {s["source_id"]: s for s in sources}
    for block in blocks:
        cited = [source_by_id[i] for i in block["source_ids"]]
        if not cited:
            continue
        text = block["text"]
        quotes = [s.get("quote") or "" for s in cited]
        evidence = "\n".join(quotes)
        for pair_match in AGE_PAIR.finditer(text):
            vicinity = text[max(0, pair_match.start()-60):pair_match.end()+45]
            if re.search(r"некоррект|неправильн|неверн|incorrect|wrong|invalid|not correct", vicinity, re.I):
                continue  # Mentioning a rejected value is not asserting it.
            pair = pair_match.groups()
            if not any(all(_rounded_matches(a, b) for a, b in zip(pair, source_pair))
                       for source_pair in AGE_PAIR.findall(evidence)):
                raise ScientificGroundingError("Точный возраст и его погрешность не подтверждены указанными цитатами; выберите подтверждающий фрагмент")
        for bad, original in ((r"\bтонстен\w*", r"\btonstein\b"), (r"\bвенеолит\w*", r"\bveinlet\b")):
            if re.search(bad, text, re.I) and re.search(original, evidence, re.I):
                raise ScientificGroundingError("Искажён научный термин; используйте перевод из научного словаря инструкции")
        names = _formation_names(evidence)
        for clause in _clauses(text):
            if ABSENCE.search(clause):
                continue
            for match in [*RU_FORMATION.finditer(clause), *EN_FORMATION.finditer(clause)]:
                if re.search(r"\b(?:не\s+(?:об?\s+)?|not\s+)$", clause[max(0, match.start()-16):match.start()], re.I):
                    continue
                name = match[1]
                # Generic descriptions ('изученной свиты') are not named units.
                if re.search(r"[А-Яа-яЁё]", name) and not re.search(r"ск(?:ая|ой|ую|ий|ого|ом|ое)$", name, re.I):
                    continue
                if not any(_same_name(name, actual) for actual in names):
                    raise ScientificGroundingError("Название свиты не подтверждается указанными цитатами; не подменяйте свиту месторождением")

        if any(re.search(r"выщелачив", part, re.I) and not ABSENCE.search(part) for part in _clauses(text)) and not re.search(r"leach|выщелач|выщелоч", evidence, re.I):
            raise ScientificGroundingError("Механизм выщелачивания не указан в цитатах; не добавляйте предположительный механизм как факт")

        publications = {s["publication_id"] for s in cited}
        related = [s.get("quote") or "" for s in sources if s["publication_id"] in publications]
        unresolved = any(UNRESOLVED_CONTINUITY.search(q) for q in related)
        for sentence in _clauses(text):
            if unresolved and CONTINUITY.search(sentence) and not HEDGE.search(sentence):
                raise ScientificGroundingError("Источник не позволяет выбрать между отдельными эпизодами и непрерывностью; сохраните неопределённость")
            for age in AGE.findall(sentence):
                occurrences = [part for quote in quotes for part in _clauses(quote)
                               if any(_rounded_matches(age, value) for value in AGE.findall(part))]
                if occurrences and all(HEDGE.search(part) for part in occurrences) and not HEDGE.search(sentence):
                    raise ScientificGroundingError("Утрачена оговорка источника о возможности указанного возраста; сохраните её в том же утверждении")
