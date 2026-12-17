"""Conservative coverage for explicit angles, lengths and length/time rates.

This checks stated measurements, not arbitrary mathematical expressions. It
does not calculate a rate from a ratio or infer a unit from a bare number.
"""
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
import re

from app.services.scientific_notation import (
    NUMBER, PLUS_MINUS, ASYMMETRIC_ERROR, LENGTH_UNIT, TIME_UNIT, PHYSICAL_UNIT,
    decimal_number, decimal_quantum, equal_at_precision,
)
from app.services.scientific_tables import mentions_row, table_values

MEASUREMENT = re.compile(
    rf"(?<![\w.,/+\-−–—])(?P<value>[-−]?{NUMBER})"
    rf"(?:\s*{PLUS_MINUS}\s*(?P<error>{NUMBER})|\s*(?:[-–—]|\bto\b|\bдо\b)\s*(?P<end>[-−]?{NUMBER})|"
    rf"{ASYMMETRIC_ERROR})?"
    rf"\s*(?:[-‑]\s*)?(?P<unit>{PHYSICAL_UNIT})(?!\w)", re.I,
)


@dataclass(frozen=True)
class Quantity:
    value: Decimal
    error: Decimal | None
    end: Decimal | None
    upper: Decimal | None
    lower: Decimal | None
    dimension: str
    quantum: Decimal
    error_quantum: Decimal | None
    end_quantum: Decimal | None
    label: str | None = None
    row_label: str | None = None
    table_rows: tuple[str, ...] = ()


def _unit(unit):
    normalized = re.sub(r"\s", "", unit).casefold()
    if normalized.startswith("°") or re.match(r"degrees?|градус", normalized):
        return "angle", Decimal(1)
    length = re.match(LENGTH_UNIT, normalized)[0]
    denominator = normalized[len(length):].lstrip("/·⋅")
    denominator = denominator.removeprefix("per")
    factor = {"m": "1", "м": "1", "km": "1000", "км": "1000",
              "cm": ".01", "см": ".01", "mm": ".001", "мм": ".001"}[length]
    factor = Decimal(factor)
    if not denominator:
        return "length", factor
    if denominator.startswith(("myr", "ma", "млн")):
        factor /= 1000000
    return "length/time", factor


def quantities(text, *, include_tables=True, number_context=None):
    result = []
    for match in MEASUREMENT.finditer(text):
        suffix = text[match.end():]
        if re.match(rf"\s*(?:\^|[²³⁻¹]|/\s*[A-Za-zА-Яа-я]|[·⋅\-‑]?\s*{TIME_UNIT}\s*(?:\^|[-−]|⁻))", suffix, re.I):
            continue
        # A ratio with a numeric denominator is a length and a duration, not a
        # scalar rate. The temporal parser checks that denominator separately.
        dimension, factor = _unit(match["unit"])
        line_end = text.find("\n", match.end())
        numeric_context = (text[text.rfind("\n", 0, match.start())+1:line_end if line_end >= 0 else len(text)]
                           if number_context is None else number_context)
        values = {key: decimal_number(match[key].replace("−", "-"), context=numeric_context) * factor if match[key] else None
                  for key in ("value", "error", "end", "upper", "lower")}
        label = re.search(r"([\w]+)\s*(?:=|:|\bis\b|составляет)\s*$", text[:match.start()], re.I)
        result.append(Quantity(**values, dimension=dimension, label=label[1].casefold() if label else None,
            quantum=decimal_quantum(match["value"], factor, context=numeric_context),
            error_quantum=decimal_quantum(match["error"], factor, context=numeric_context) if match["error"] else None,
            end_quantum=decimal_quantum(match["end"], factor, context=numeric_context) if match["end"] else None))
    if include_tables:
        for cell in table_values(text):
            if cell.kind == "quantity":
                result.extend(replace(value, row_label=cell.row_label, table_rows=cell.row_labels)
                    for value in quantities(f"{cell.raw} {cell.unit}", include_tables=False,
                                           number_context=text[cell.header_start:cell.header_end]))
    return result


def _matches(claim, source):
    if claim.dimension != source.dimension:
        return False
    if claim.end is not None:
        return source.end is not None and all(equal_at_precision(a, b, q) for (a, q), b in zip(
            sorted(((claim.value, claim.quantum), (claim.end, claim.end_quantum))), sorted((source.value, source.end))))
    if source.end is not None or not equal_at_precision(claim.value, source.value, claim.quantum):
        return False
    if claim.error is not None:
        return source.error is not None and equal_at_precision(claim.error, source.error, claim.error_quantum)
    if claim.upper is not None:
        return source.upper == claim.upper and source.lower == claim.lower
    return True


def validate_quantity_evidence(text, quotations):
    from app.services.scientific_grounding import ABSENCE, ScientificGroundingError, _clauses
    try:
        sources = [value for quote in quotations for value in quantities(quote)]
        labels = {source.label for source in sources if source.label}
        for clause in _clauses(text):
            if ABSENCE.search(clause):
                continue
            for claim in quantities(clause):
                rows = {row for source in sources for row in source.table_rows if mentions_row(clause, row)}
                if not any(_matches(claim, source) and (claim.label not in labels or source.label == claim.label)
                           and (not source.row_label or not rows or source.row_label in rows) for source in sources):
                    raise ScientificGroundingError("Величина, размерность, диапазон или погрешность не подтверждаются выбранными цитатами")
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ScientificGroundingError("Физическая величина не может быть безопасно проверена") from exc
