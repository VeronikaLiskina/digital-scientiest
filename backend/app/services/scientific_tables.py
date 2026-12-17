"""Interpret explicit temporal table headers without changing source text.

Delimited tables preserve row/column identity. Flattened one-unit tables can
establish units for uncertainty pairs, but never manufacture a row mapping.
"""
from dataclasses import dataclass
import re

from app.services.scientific_notation import GEOLOGICAL_UNIT, NUMBER, PLUS_MINUS, ASYMMETRIC_ERROR, PHYSICAL_UNIT

ROLE = r"(?:ages?|duration|возраст\w*|продолжительност\w*|длительност\w*)"
HEADER = re.compile(rf"(?P<role>{ROLE})\s*[,:(]?\s*(?P<unit>{GEOLOGICAL_UNIT})\b\)?", re.I)
PHYSICAL_HEADER = re.compile(rf"(?P<role>[^\d|\t]+?)\s*[,:(]\s*(?P<unit>{PHYSICAL_UNIT})\s*\)?", re.I)
CELL = re.compile(rf"(?:~|about\s+|approximately\s+|около\s+)?{NUMBER}(?:\s*{PLUS_MINUS}\s*{NUMBER}|\s*[-–—]\s*{NUMBER}|{ASYMMETRIC_ERROR})?", re.I)
PAIR_CELL = re.compile(rf"(?<![\w.,/+\-−–—]){NUMBER}\s*{PLUS_MINUS}\s*{NUMBER}(?![\d.,])")
OTHER_UNIT = re.compile(rf"(?<!\w)(?:{PHYSICAL_UNIT}|[GMk]?Pa\b|K\b|%|ppm\b|ppb\b|kg\b)(?!\w)|\b(?:ratios?|отношени\w*|concentration|концентраци\w*)\b", re.I)
TABLE_CUE = re.compile(r"\b(?:samples?|objects?|образц\w*|объект\w*|типы|этап)\b", re.I)


@dataclass(frozen=True)
class TableValue:
    raw: str
    unit: str
    kind: str
    row_label: str | None
    row_labels: tuple[str, ...]
    start: int
    end: int
    header_start: int
    header_end: int


def _kind(role):
    return "age" if re.match(r"ages?|возраст", role, re.I) else "duration"


def _cells(line, delimiter):
    result, offset = [], 0
    for part in line.split(delimiter):
        value = part.strip()
        start = offset + len(part) - len(part.lstrip())
        result.append((value, start, start + len(value)))
        offset += len(part) + len(delimiter)
    if delimiter == "|":
        if result and not result[0][0]:
            result.pop(0)
        if result and not result[-1][0]:
            result.pop()
    return result


def table_values(text):
    values = []
    lines = text.splitlines(keepends=True)
    offsets, offset = [], 0
    for line in lines:
        offsets.append(offset)
        offset += len(line)
    structured_ranges = []
    index = 0
    while index < len(lines):
        line = lines[index]
        delimiter = "|" if "|" in line else "\t" if "\t" in line else None
        header_cells = _cells(line, delimiter) if delimiter else []
        headers = [cell[0] for cell in header_cells]
        columns = [(col, match) for col, cell in enumerate(headers)
                   if (match := HEADER.fullmatch(cell) or PHYSICAL_HEADER.fullmatch(cell))]
        if not columns:
            index += 1
            continue
        rows, following = [], index + 1
        while following < len(lines) and delimiter in lines[following] and lines[following].strip():
            cells = _cells(lines[following], delimiter)
            if len(cells) != len(headers):
                break
            if all(re.fullmatch(r"[:\- ]+", cell[0]) for cell in cells):
                following += 1
                continue
            rows.append((following, cells))
            following += 1
        labels = tuple(cells[0][0] for _, cells in rows if cells[0][0])
        for row, cells in rows:
            for col, header in columns:
                raw, cell_start, cell_end = cells[col]
                if col == 0 or not CELL.fullmatch(raw):
                    continue
                start = offsets[row] + cell_start
                header_start = offsets[index] + header_cells[col][1]
                kind = _kind(header["role"]) if header.re is HEADER else "quantity"
                values.append(TableValue(raw, header["unit"], kind, cells[0][0], labels,
                    start, offsets[row] + cell_end, header_start, header_start + len(headers[col])))
        structured_ranges.append((offsets[index], offsets[following] if following < len(offsets) else len(text)))
        index = max(index + 1, following)

    # A flattened table loses geometry. Allow only an explicit single temporal
    # unit column and uncertainty pairs, not scalar numbers or guessed rows.
    for paragraph in re.finditer(r"\S(?:.*?\S)?(?=\n\s*\n|\Z)", text, re.S):
        if any(start <= paragraph.start() < end for start, end in structured_ranges):
            continue
        part = paragraph[0]
        matches = list(HEADER.finditer(part))
        if len(matches) != 1 or not TABLE_CUE.search(part[:matches[0].start()]):
            continue
        header = matches[0]
        if OTHER_UNIT.search(part):
            continue
        # A sentence ends the table scope; decimal points do not end it.
        tail = re.split(r"(?<=[.!?])\s+(?=[A-ZА-ЯЁ])", part[header.end():], maxsplit=1)[0]
        for match in PAIR_CELL.finditer(tail):
            # Explicit units belong to prose/another column, not this header.
            after = tail[match.end():]
            if re.match(r"\s*(?:[A-Za-zА-Яа-яЁё]+|°)", after) and re.match(r"\s*(?:Ma|Myr|Ga|млн|млрд|MPa|GPa|mm|km|cm|m|K|°)\b", after):
                continue
            start = paragraph.start() + header.end() + match.start()
            values.append(TableValue(match[0], header["unit"], _kind(header["role"]), None, (),
                start, start + len(match[0]), paragraph.start() + header.start(), paragraph.start() + header.end()))
    return values


def mentions_row(text, label):
    # Literal row names only. Translation/transliteration and ambiguous flattened
    # object assignments still require the independent semantic verifier.
    return bool(re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", text, re.I))
