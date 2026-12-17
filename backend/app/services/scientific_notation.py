"""Shared decimal notation; interpretation and dimensions belong to callers."""
from decimal import Decimal, ROUND_HALF_UP
import re

NUMBER = r"(?:\d{1,3}(?:[ \u00a0\u202f,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
PLUS_MINUS = r"(?:±|\+\s*[-−–—])"
ASYMMETRIC_ERROR = rf"\s*\(?\s*\+\s*(?P<upper>{NUMBER})\s*/?\s*[-−–—]\s*(?P<lower>{NUMBER})\s*\)?"
GEOLOGICAL_UNIT = r"(?:[MМ](?:[aа]|[yу](?:[aа]|r))|G(?:[aа]|[yу](?:[aа]|r))|million\s+years?|billion\s+years?|млн\.?(?:\s*лет)?|млрд\.?(?:\s*лет)?)"
LENGTH_UNIT = r"(?-i:mm|cm|km|m|мм|см|км|м)"
TIME_UNIT = r"(?:years?|yrs?|год(?:а|ов)?|лет|г\.?(?!\w)|Myr|Ma|млн\.?\s*лет)"
ANGLE_UNIT = r"(?:°(?!\s*(?:[CFKСФК]\b|Celsius|Fahrenheit|Kelvin))|degrees?\b|градус(?:ов|а)?\b)"
INVERSE_UNIT = r"(?:\^\s*\{?\s*[-−]\s*1\}?|⁻¹|[-−]\s*1)"
PHYSICAL_UNIT = rf"(?:{ANGLE_UNIT}|{LENGTH_UNIT}\b(?:\s*(?:/|per\s+)\s*{TIME_UNIT}\b|\s*[·⋅]?\s*{TIME_UNIT}\s*{INVERSE_UNIT})?)"


def _decimal_text(raw, context):
    # A decimal comma may follow space-grouped thousands, never precede them.
    if "," in raw and re.search(r"\d\s+\d", raw.split(",", 1)[1]):
        raise ValueError("Inconsistent numeric grouping separators")
    compact = re.sub(r"\s", "", raw)
    if re.fullmatch(r"[-−]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?", compact):
        russian = bool(re.search(r"[А-Яа-яЁё]", context))
        english = bool(re.search(r"\b(?:the|and|of|at|is|are|was|were|sample|samples|height|depth|age|duration|latitude|longitude)\b", context, re.I))
        if english and not russian:
            return compact.replace(",", "")
        if english and russian:
            raise ValueError("Mixed numeric conventions require an unambiguous representation")
        if not russian:
            raise ValueError("Ambiguous comma separator without a numeric convention")
    return compact.replace(",", ".")


def decimal_number(raw, *, context=""):
    compact = _decimal_text(raw, context)
    if len(compact) > 28:
        raise ValueError("Numeric value exceeds decimal precision limit")
    return Decimal(compact)


def decimal_quantum(raw, factor=Decimal(1), *, context=""):
    compact = _decimal_text(raw, context)
    precision = len(compact.rsplit(".", 1)[1]) if "." in compact else 0
    return factor * Decimal(1).scaleb(-precision)


def equal_at_precision(value, other, quantum):
    return (other / quantum).quantize(Decimal(1), rounding=ROUND_HALF_UP) * quantum == value
