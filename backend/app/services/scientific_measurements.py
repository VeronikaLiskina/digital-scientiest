"""Evidence-bound geological ages, converted to Ma without inferring OCR data."""
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
import re

from app.services.scientific_notation import (
    NUMBER, PLUS_MINUS, ASYMMETRIC_ERROR, LENGTH_UNIT, GEOLOGICAL_UNIT as UNIT,
    decimal_number as _number, decimal_quantum as _quantum,
    equal_at_precision as _equal_at_precision,
)
from app.services.scientific_tables import mentions_row, table_values

# Only known unit glyphs are normalized; numbers and source quotations stay intact.
MODIFIER = (rf"(?:\s*{PLUS_MINUS}\s*{NUMBER}|\s*(?:[-–—]|\bto\b|\bдо\b)\s*{NUMBER}|"
            rf"\s*\+\s*{NUMBER}\s*[-−]\s*{NUMBER})?")
AGE_MEASUREMENT = re.compile(
    rf"(?<![\w.,/+\-−–—])(?P<value>{NUMBER})"
    rf"(?:\s*{PLUS_MINUS}\s*(?P<error>{NUMBER})|\s*(?:[-–—]|\bto\b|\bдо\b)\s*(?P<end>{NUMBER})|"
    rf"{ASYMMETRIC_ERROR})?"
    rf"\s*(?P<unit>{UNIT})\b", re.I,
)
TEMPORAL_DENOMINATOR = re.compile(
    rf"(?<![\w.,/+\-−–—]){NUMBER}\s*{LENGTH_UNIT}\s*/\s*"
    rf"(?P<value>{NUMBER})(?:\s*{PLUS_MINUS}\s*(?P<error>{NUMBER})|"
    rf"\s*[-–—]\s*(?P<end>{NUMBER})|{ASYMMETRIC_ERROR})?\s*(?P<unit>{UNIT})\b", re.I,
)
PAIR = rf"{NUMBER}\s*{PLUS_MINUS}\s*{NUMBER}"
SHARED_UNIT_LIST = re.compile(rf"(?P<items>(?:{PAIR}\s*(?:,|и|and)\s*)+{PAIR})\s*(?P<unit>{UNIT})\b", re.I)
SCALAR_UNIT_LIST = re.compile(rf"(?P<items>(?:{NUMBER}\s*(?:,|и|and)\s*)+{NUMBER})\s*(?P<unit>{UNIT})\b", re.I)
SERIES = {
    "Mg": re.compile(r"\bMg\b|магнези\w*\s+(?:пироксенит\w*[- ]перидотит\w*\s+)?сери\w*", re.I),
    "Phl-Ilm": re.compile(r"\bPhl\s*[-–—‑]\s*I[lI]m\b|флогопит\w*[- ]ильменит\w*", re.I),
}
SAME_AGE = re.compile(r"(?:аналогич|одинаков|одновремен|равн\w*\s+возраст|\bsame\b|\bsimilar\b)", re.I)
AGE_CONTEXT = re.compile(r"\b(?:ages?|dated|dating|old|ago)\b|возраст|датир|назад", re.I)
DURATION_CONTEXT = re.compile(r"\b(?:duration|lasted|hiatus|elapsed)\b|продолжительност|длительност|перерыв|промежут", re.I)
RATE_SUFFIX = re.compile(
    rf"\s*(?:/(?!\s*{NUMBER}{MODIFIER}\s*{UNIT}\b)|\bper\b|\^\s*\{{?\s*[-−]\s*1\b|[-−]\s*1\b|⁻¹)", re.I,
)


def _factor(unit):
    normalized = unit.casefold().translate(str.maketrans({"м": "m", "а": "a", "у": "y"}))
    if normalized in {"ga", "gya", "gyr"} or re.match(r"billion|млрд", unit, re.I):
        return Decimal(1000)
    if normalized in {"ma", "mya", "myr"} or re.match(r"million|млн", unit, re.I):
        return Decimal(1)
    raise ValueError("Unknown geological unit")


def _temporal_kind(clause, match, previous_end, next_start):
    # Bind each measurement to its own preceding cue: one sentence may contain
    # both a sample age and a hiatus duration. Look ahead only without a cue.
    preceding = [(cue.end(), kind) for kind, pattern in (("age", AGE_CONTEXT), ("duration", DURATION_CONTEXT))
                 for cue in pattern.finditer(clause[previous_end:match.start()])]
    if preceding:
        return max(preceding)[1]
    following = [(cue.start(), kind) for kind, pattern in (("age", AGE_CONTEXT), ("duration", DURATION_CONTEXT))
                 for cue in pattern.finditer(clause[match.end():next_start])]
    if following:
        return min(following)[1]
    # Lists of dates often state the temporal role only before the first item.
    inherited = [(cue.end(), kind) for kind, pattern in (("age", AGE_CONTEXT), ("duration", DURATION_CONTEXT))
                 for cue in pattern.finditer(clause[:previous_end])]
    if inherited:
        return max(inherited)[1]
    if match["unit"].casefold().translate(str.maketrans({"м": "m", "а": "a", "у": "y"})) in {"mya", "gya"}:
        return "age"
    # Ma/Myr notation alone is not reliable evidence of age versus duration.
    return "unspecified"


def _expand_shared_units(text):
    def expand(match):
        if RATE_SUFFIX.match(text[match.end():]):
            return match[0]
        unit = match["unit"]
        return re.sub(PAIR, lambda pair: pair[0] + " " + unit, match["items"])
    expanded = SHARED_UNIT_LIST.sub(expand, text)
    return SCALAR_UNIT_LIST.sub(lambda m: m[0] if RATE_SUFFIX.match(expanded[m.end():]) else
        re.sub(NUMBER, lambda n: n[0] + " " + m["unit"], m["items"]), expanded)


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
    kind: str = "unspecified"
    row_label: str | None = None
    table_rows: tuple[str, ...] = ()


def _entities(text):
    return {name for name, pattern in SERIES.items() if pattern.search(text)}


def age_measurements(text, *, include_tables=True, number_context=None):
    from app.services.scientific_grounding import _clauses
    result = []
    # Never borrow a unit across a sentence, newline or source boundary.
    for original_clause in _clauses(text):
        clause = _expand_shared_units(original_clause)
        numeric_context = original_clause if number_context is None else number_context
        denominators = list(TEMPORAL_DENOMINATOR.finditer(clause))
        ages = [m for m in AGE_MEASUREMENT.finditer(clause)
                if not any(d.start() <= m.start() and m.end() <= d.end() for d in denominators)]
        matches = sorted([m for m in [*ages, *denominators] if not RATE_SUFFIX.match(clause[m.end():])],
                         key=lambda m: m.start())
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
            values = {key: _number(match[key], context=numeric_context) * factor if match.groupdict().get(key) is not None else None
                      for key in ("value", "error", "end", "upper", "lower")}
            result.append(AgeMeasurement(match[0], **values, factor=factor,
                quantum=_quantum(match["value"], factor, context=numeric_context),
                error_quantum=_quantum(match["error"], factor, context=numeric_context) if match["error"] else None,
                end_quantum=_quantum(match["end"], factor, context=numeric_context) if match["end"] else None,
                approximate=bool(re.search(r"около|примерно|~|about|approximately", clause[max(0, match.start()-25):match.start()], re.I)),
                entities=frozenset(entities), clause=clause,
                kind="duration" if match.re is TEMPORAL_DENOMINATOR else
                    _temporal_kind(clause, match, matches[index-1].end() if index else 0,
                                   matches[index+1].start() if index+1 < len(matches) else len(clause))))
    if include_tables:
        for cell in table_values(text):
            if cell.kind not in {"age", "duration"}:
                continue
            parsed = age_measurements(f"{cell.kind} {cell.raw} {cell.unit}", include_tables=False,
                                      number_context=text[cell.header_start:cell.header_end])
            result.extend(replace(value, raw=cell.raw, clause=text[max(0, cell.header_start-60):cell.end], row_label=cell.row_label,
                                  table_rows=cell.row_labels, kind=cell.kind) for value in parsed)
    return result


def _age_interval(age):
    if age.end is not None:
        return min(age.value, age.end), max(age.value, age.end)
    return age.value - (age.error or age.lower or 0), age.value + (age.error or age.upper or 0)


def _matches(claim, source):
    if claim.kind != "unspecified" and source.kind != "unspecified" and claim.kind != source.kind:
        return False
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
        quotations = [evidence] if isinstance(evidence, str) else evidence
        sources = [value for quote in quotations for value in age_measurements(quote)]
        source_entities = set().union(*(s.entities for s in sources)) if sources else set()
        for claim in claims:
            if ABSENCE.search(claim.clause):
                continue
            mentioned_rows = {row for s in sources for row in s.table_rows if mentions_row(claim.clause, row)}
            matching = [s for s in sources if _matches(claim, s) and
                        (not claim.entities or not source_entities or claim.entities <= s.entities)
                        and (not s.row_label or not mentioned_rows or s.row_label in mentioned_rows)]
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
