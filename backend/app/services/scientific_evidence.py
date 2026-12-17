"""Immutable, request-local proof spans resolved only from the visible corpus."""
from dataclasses import asdict, dataclass
import hashlib
import json
import re

from app.services.llm.base import LLMGenerationError
from app.services.prompt_builder import clean_rag_chunk_text


class EvidenceExtractionError(LLMGenerationError):
    """The server cannot bind a proof span to its original source snapshot."""


@dataclass(frozen=True)
class EvidenceSpan:
    evidence_id: str
    source_id: str
    publication_id: int | None
    source_file_id: int | None
    source_file_hash: str | None
    page_number: int | None
    start: int
    end: int
    text: str

    def quotation(self):
        fields = asdict(self)
        fields["quote"] = fields.pop("text")
        return fields


def _ranges(text, start, end):
    # Short paragraphs retain all their context. Long prose is grouped along
    # sentence boundaries, never split inside a number, initial or quotation.
    boundaries = [start]
    for match in re.finditer(r"(?<=[.!?])\s+(?=[A-ZА-ЯЁ])", text[start:end]):
        position = start + match.start()
        if re.search(r"(?:^|[^\w])(?:[A-ZА-ЯЁ]\.\s*)+$|\bоз\.$", text[start:position], re.I):
            continue
        boundaries.append(start + match.end())
    boundaries.append(end)
    left = start
    for index in range(1, len(boundaries)):
        right = boundaries[index]
        if right - left > 1600 and boundaries[index-1] > left:
            yield left, boundaries[index-1]
            left = boundaries[index-1]
    if end > left:
        yield left, end


def _paragraph_ranges(text):
    """Keep OCR connectors with adjacent measurements, preserving exact slices."""
    pending = None
    for match in re.finditer(r"\S(?:.*?\S)?(?=\n\s*\n|\Z)", text, re.S):
        start, end = match.span()
        if pending is None:
            pending = (start, end)
            continue
        left, right = pending
        previous = text[left:right].rstrip()
        fragment = (len(previous) < 80 and not previous.endswith((".", "!", "?"))
                    or len(match[0]) < 32 and not match[0].endswith((".", "!", "?")))
        if fragment and end - left <= 1600:
            pending = (left, end)
        else:
            yield pending
            pending = (start, end)
    if pending is not None:
        yield pending


def build_evidence_spans(sources, *, preserve_bibliography=False):
    spans = {}
    seen_sources = set()
    for source in sources:
        sid = source["source_id"]
        if sid in seen_sources:
            raise EvidenceExtractionError("Duplicate source identity in evidence catalog")
        seen_sources.add(sid)
        original = source.get("quote") or ""
        visible = original.strip() if preserve_bibliography else clean_rag_chunk_text(original)
        if not visible:
            continue
        offset = original.find(visible)
        if offset < 0:
            raise EvidenceExtractionError("Visible text is not an original source slice")
        for paragraph_start, paragraph_end in _paragraph_ranges(visible):
            for start, end in _ranges(original, offset + paragraph_start, offset + paragraph_end):
                while start < end and original[start].isspace():
                    start += 1
                while end > start and original[end-1].isspace():
                    end -= 1
                text = original[start:end]
                if not text:
                    continue
                identity = [sid, source.get("publication_id"), source.get("source_file_hash"),
                            source.get("page_number"), start, end, text]
                digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:24]
                evidence_id = f"ev-{digest}"
                span = EvidenceSpan(evidence_id, sid, source.get("publication_id"),
                    source.get("source_file_id"), source.get("source_file_hash"), source.get("page_number"),
                    start, end, text)
                if evidence_id in spans:
                    raise EvidenceExtractionError("Duplicate evidence identity")
                spans[evidence_id] = span
    return spans


def validate_evidence_catalog(spans, sources):
    source_by_id = {s["source_id"]: s for s in sources}
    for evidence_id, span in spans.items():
        source = source_by_id.get(span.source_id)
        if (evidence_id != span.evidence_id or not source or not span.text
                or not 0 <= span.start < span.end <= len(source.get("quote") or "")
                or span.text != source["quote"][span.start:span.end]
                or any(getattr(span, field) != source.get(field) for field in
                       ("publication_id", "page_number", "source_file_id", "source_file_hash"))):
            raise EvidenceExtractionError("Evidence provenance does not match the original source")


def evidence_payload(spans, source_ids):
    return {sid: {"evidence": [s.quotation() for s in spans.values() if s.source_id == sid]}
            for sid in sorted(source_ids)}


def anchored_evidence_sources(evidence, source_by_id):
    """Keep disjoint proofs disjoint; never invent adjacency across omitted text."""
    by_source = {}
    for item in evidence:
        source = source_by_id.get(item["source_id"])
        start, end = item.get("start"), item.get("end")
        if (source is None or not isinstance(start, int) or not isinstance(end, int)
                or not 0 <= start < end <= len(source["quote"])
                or source["quote"][start:end] != item["quote"]):
            raise EvidenceExtractionError("Selected proof is not an original source slice")
        by_source.setdefault(item["source_id"], []).append((start, end))
    result = []
    for sid, ranges in by_source.items():
        source = source_by_id[sid]
        runs = []
        for start, end in sorted(ranges):
            if runs and (start <= runs[-1][1] or not source["quote"][runs[-1][1]:start].strip()):
                runs[-1] = (runs[-1][0], max(runs[-1][1], end))
            else:
                runs.append((start, end))
        segments = [source["quote"][start:end] for start, end in runs]
        result.append({**source, "quote": "\n\n".join(segments), "quote_segments": segments})
    return result
