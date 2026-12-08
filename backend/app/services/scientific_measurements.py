"""Evidence-bound geological ages, converted to Ma without inferring OCR data."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re


NUMBER = r"(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
UNIT = r"(?:[MМ][aа]|Myr|Ga|Gyr|million\s+years?|billion\s+years?|млн\.?(?:\s*лет)?|млрд\.?(?:\s*лет)?)"
PLUS_MINUS = r"(?:±|\+\s*[-−–—])"
AGE_MEASUREMENT = re.compile(
    rf"(?<![\w.,/+\-−–—])(?P<value>{NUMBER})"
    rf"(?:\s*{PLUS_MINUS}\s*(?P<error>{NUMBER})|\s*(?:[-–—]|\bto\b|\bдо\b)\s*(?P<end>{NUMBER})|"
    rf"\s*\+\s*(?P<upper>{NUMBER})\s*[-−]\s*(?P<lower>{NUMBER}))?"
    rf"\s*(?P<unit>{UNIT})\b", re.I,
)
PAIR = rf"{NUMBER}\s*{PLUS_MINUS}\s*{NUMBER}"
SHARED_UNIT_LIST = re.compile(rf"(?P<items>(?:{PAIR}\s*(?:,|и|and)\s*)+{PAIR})\s*(?P<unit>{UNIT})\b", re.I)
SCALAR_UNIT_LIST = re.compile(rf"(?P<items>(?:{NUMBER}\s*(?:,|и|and)\s*)+{NUMBER})\s*(?P<unit>{UNIT})\b", re.I)
SERIES = {
    "Mg": re.compile(r"\bMg\b|магнези\w*\s+(?:пироксенит\w*[- ]перидотит\w*\s+)?сери\w*", re.I),
    "Phl-Ilm": re.compile(r"\bPhl\s*[-–—‑]\s*I[lI]m\b|флогопит\w*[- ]ильменит\w*", re.I),
}
SAME_AGE = re.compile(r"(?:аналогич|одинаков|одновремен|равн\w*\s+возраст|\bsame\b|\bsimilar\b)", re.I)


def _number(raw):
    compact = re.sub(r"\s", "", raw).replace(",", ".")
    if len(compact) > 28:
        raise ValueError("Age value exceeds decimal precision limit")
    return Decimal(compact)


def _factor(unit):
    return Decimal(1000 if re.match(r"Ga|Gyr|billion|млрд", unit, re.I) else 1)


def _expand_shared_units(text):
    def expand(match):
        unit = match["unit"]
        return re.sub(PAIR, lambda pair: pair[0] + " " + unit, match["items"])
    expanded = SHARED_UNIT_LIST.sub(expand, text)
    return SCALAR_UNIT_LIST.sub(lambda m: re.sub(NUMBER, lambda n: n[0] + " " + m["unit"], m["items"]), expanded)


@dataclass(frozen=True)
class AgeMeasurement:
    raw: str
    value: Decimal
    error: Decimal | None
    end: Decimal | None
    upper: Decimal | None
    lower: Decimal | None
    factor: Decimal
    quantum: Decimal
    error_quantum: Decimal | None
    end_quantum: Decimal | None
    approximate: bool
    entities: frozenset[str]
    clause: str


def _entities(text):
    return {name for name, pattern in SERIES.items() if pattern.search(text)}


def _quantum(raw, factor):
    compact = re.sub(r"\s", "", raw).replace(",", ".")
    precision = len(compact.rsplit(".", 1)[1]) if "." in compact else 0
    return factor * Decimal(1).scaleb(-precision)


def age_measurements(text):
    from app.services.scientific_grounding import _clauses
    result = []
    # Never borrow a unit across a sentence, newline or source boundary.
    for original_clause in _clauses(text):
        clause = _expand_shared_units(original_clause)
        matches = list(AGE_MEASUREMENT.finditer(clause))
        ordered_entities = [name for _, name in sorted(
            (m.start(), name) for name, pattern in SERIES.items() for m in pattern.finditer(clause))]
        respective = (bool(re.search(r"\brespectively\b|соответственно", clause, re.I))
                      and len(ordered_entities) == len(matches) and len(set(ordered_entities)) > 1)
        for index, match in enumerate(matches):
            if re.search(r"некоррект|неправильн|неверн|incorrect|wrong|invalid|not correct", clause, re.I):
                continue
            factor = _factor(match["unit"])
            before = [(m.end(), name) for name, pattern in SERIES.items() for m in pattern.finditer(clause[:match.start()])]
            entities = {max(before)[1]} if before else _entities(clause[match.end():match.end()+60])
            if respective:
                entities = {ordered_entities[index]}
            values = {key: _number(match[key]) * factor if match[key] is not None else None
                      for key in ("value", "error", "end", "upper", "lower")}
            result.append(AgeMeasurement(match[0], **values, factor=factor,
                quantum=_quantum(match["value"], factor),
                error_quantum=_quantum(match["error"], factor) if match["error"] else None,
                end_quantum=_quantum(match["end"], factor) if match["end"] else None,
                approximate=bool(re.search(r"около|примерно|~|about|approximately", clause[max(0, match.start()-25):match.start()], re.I)),
                entities=frozenset(entities), clause=clause))
    return result


def _age_interval(age):
    if age.end is not None:
        return min(age.value, age.end), max(age.value, age.end)
    return age.value - (age.error or age.lower or 0), age.value + (age.error or age.upper or 0)


def _equal_at_precision(value, other, quantum):
    return (other / quantum).quantize(Decimal(1), rounding=ROUND_HALF_UP) * quantum == value


def _matches(claim, source):
    if claim.end is not None:
        return source.end is not None and all(
            _equal_at_precision(a, b, quantum)
            for (a, quantum), b in zip(sorted(((claim.value, claim.quantum), (claim.end, claim.end_quantum))), sorted((source.value, source.end)))
        )
    value_matches = _equal_at_precision(claim.value, source.value, claim.quantum)
    if claim.approximate and claim.error is None and source.error is not None:
        value_matches = value_matches or abs(claim.value - source.value) <= source.error
    if source.end is not None or not value_matches:
        return False
    if claim.error is not None:
        return source.error is not None and _equal_at_precision(claim.error, source.error, claim.error_quantum)
    if claim.upper is not None:
        return source.upper == claim.upper and source.lower == claim.lower
    return True


def validate_age_evidence(text, evidence):
    from app.services.scientific_grounding import ABSENCE, age_is_hedged, ScientificGroundingError
    try:
        claims = age_measurements(text)
        sources = age_measurements(evidence)
        source_entities = set().union(*(s.entities for s in sources)) if sources else set()
        for claim in claims:
            if ABSENCE.search(claim.clause):
                continue
            matching = [s for s in sources if _matches(claim, s) and
                        (not claim.entities or not source_entities or claim.entities <= s.entities)]
            if not matching:
                raise ScientificGroundingError("Возраст, единицы, погрешность или связь датировки с объектом не подтверждаются цитатами")
            if all(age_is_hedged(s.clause) for s in matching) and not age_is_hedged(claim.clause):
                raise ScientificGroundingError("Утрачена оговорка источника о возможности указанного возраста; сохраните её в том же утверждении")
        # A shared/similar age is itself a scientific claim even without numbers.
        if (SAME_AGE.search(text) and re.search(r"возраст|датиров|\bages?\b|\bdates?\b", text, re.I)
                and len(entities := _entities(text)) > 1):
            by_entity = {entity: [_age_interval(s) for s in sources if entity in s.entities] for entity in entities}
            # Only reject clearly disjoint ranges. Overlapping uncertainties
            # must be left to the semantic check, not exact scalar equality.
            if all(by_entity.values()) and max(min(lo for lo, _ in ages) for ages in by_entity.values()) > min(max(hi for _, hi in ages) for ages in by_entity.values()):
                raise ScientificGroundingError("Сравнение возрастов разных серий противоречит приведённым датировкам")
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ScientificGroundingError("Числовая датировка не может быть безопасно проверена") from exc
