"""Small local checks for article identifiers and publication dates."""
from datetime import datetime
import re

DOI = re.compile(r'10\.\d{4,9}/[-._;()/:A-Z0-9]+', re.I)
YEAR = re.compile(r'\b(19\d{2}|20\d{2})\b')
REFERENCES = re.compile(r'^\s*(?:\d+[.)]?\s*)?(?:references(?:\s+and\s+notes)?|bibliography|literature\s+cited|список\s+(?:использованной\s+)?литературы|литература)\s*[:.]?\s*$', re.I | re.M)
BODY_START = re.compile(r'^\s*(?:(?:\d+\.?\s*)?(?:abstract|аннотация|введение|introduction)|keywords|ключевые\s+слова)\b', re.I)


def before_references(text: str) -> str:
    match = REFERENCES.search(text)
    return text[:match.start()] if match else text


def header_text(text: str) -> str:
    lines = []
    for line in before_references(text)[:8000].splitlines()[:100]:
        if BODY_START.match(line):
            break
        lines.append(line)
    return '\n'.join(lines)


def normalize_doi(value: str | None) -> str | None:
    match = DOI.search(value or '')
    if not match:
        return None
    result = match[0].rstrip('.,;:]')
    while result.endswith(')') and result.count(')') > result.count('('):
        result = result[:-1]
    return result.casefold() or None


def _publisher_footer(line: str) -> bool:
    if re.match(r'^\s*(?:copyright\b|©)', line, re.I):
        return True
    # Require a complete journal/year/volume/page line, with no prose after
    # the identifier. A sentence mentioning another paper is not a footer.
    citation = re.sub(r'\s+(?:https?://|www\.)\S+\s*$', '', line, flags=re.I)
    citation = DOI.sub('', citation)
    citation = re.sub(r'\bdoi\s*:?\s*|https?://(?:dx\.)?doi\.org/', '', citation, flags=re.I)
    return bool(re.fullmatch(
        r'\s*[A-ZА-ЯЁ][A-Za-zА-Яа-яЁё .&():/-]{0,99}\s+(?:19|20)\d{2}\s*,\s*'
        r'\d+(?:\s*\(\d+\))?\s*,\s*\d+(?:[-–]\d+)?\s*[.;]?\s*', citation,
    ))


def article_dois(text: str) -> list[str]:
    text = re.sub(r'(10\.\d{4,9}/)\s*\n\s*(?=[a-z0-9])', r'\1', text, flags=re.I)
    header = header_text(text)
    candidates = [normalize_doi(match[0]) for match in DOI.finditer(header)]
    if not candidates:
        # Publisher footers may follow first-page body text. Accept a DOI
        # label/URL on its own line, never an arbitrary in-text citation.
        for line in before_references(text)[:8000].splitlines():
            if re.match(r'^\s*(?:doi\s*:?\s*|https?://(?:dx\.)?doi\.org/)', line, re.I) or _publisher_footer(line):
                candidates.extend(normalize_doi(m[0]) for m in DOI.finditer(line))
    return list(dict.fromkeys(candidate for candidate in candidates if candidate))


def valid_years(text: str) -> set[int]:
    text = DOI.sub('', text)
    return {int(m[1]) for m in YEAR.finditer(text) if 1900 <= int(m[1]) <= datetime.now().year + 1}


def publication_years(text: str) -> set[int]:
    values = set()
    footer_lines = [line for line in before_references(text)[:8000].splitlines() if _publisher_footer(line)]
    for line in header_text(text).splitlines() + footer_lines:
        published = re.search(r'\b(?:published(?:\s+online)?|publication\s+date|опубликован\w*)\s*[:.]?', line, re.I)
        if published:
            values.update(valid_years(line[published.end():]))
        elif re.search(r'received|accepted|revised|поступил|принят|одобрен', line, re.I):
            continue
        elif '©' in line or re.search(r'\bcopyright\b', line, re.I):
            values.update(valid_years(line))
        elif re.search(r'\b(?:vol(?:ume)?\.?|issue|том)\b|№|\b(?:19|20)\d{2}\s*[,;]\s*\d', line, re.I):
            values.update(valid_years(line))
        elif re.fullmatch(r'\s*(?:19|20)\d{2}\s*(?:г\.?)?\s*', line):
            values.update(valid_years(line))
    # Some native decoders/OCR place a publisher footer after the abstract.
    # A standalone year directly beside the article's unique DOI is useful
    # evidence; an arbitrary isolated number in the body is not.
    lines = before_references(text)[:8000].splitlines()
    dois = article_dois(text)
    if len(dois) == 1:
        for index, line in enumerate(lines):
            if re.fullmatch(r'\s*(?:19|20)\d{2}\s*(?:г\.?)?\s*', line):
                neighbors = lines[max(0, index-1):index] + lines[index+1:index+2]
                if any(normalize_doi(nearby) == dois[0] for nearby in neighbors):
                    values.update(valid_years(line))
    return values


def article_year(text: str, filename: str | None = None) -> int | None:
    years = publication_years(text)
    if not years and filename:
        years = valid_years(filename)
    return next(iter(years)) if len(years) == 1 else None
