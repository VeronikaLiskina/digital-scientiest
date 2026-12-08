"""Evidence-scoped terminology hints and checks, without rewriting answers.

This detects known mistranslations only. It does not establish entailment or
validate the composition of fluids when the evidence names multiple fluids.
All scientific term mappings live in the JSON dictionary used by both APIs.
"""

import json
import re
from functools import lru_cache
from pathlib import Path


_CLAUSE_BOUNDARY = re.compile(r"[.!?;,\n]")
_DIRECT_NEGATION = re.compile(
    r"\b(?:не|not|no)\s+(?:(?:a|an|the|является|был|была|были)\s+)?[«\"'‘“]*$",
    re.I,
)
_ABSENCE_BEFORE = re.compile(
    r"\b(?:нет\s+(?:доказательств|подтверждени\w*|признаков)|"
    r"no\s+(?:evidence|indication)\s+of|absence\s+of|отсутствие)"
    r"\s+(?:(?:присутствия|наличия|the|a|an)\s+)?[«\"'‘“]*$", re.I,
)
_ABSENCE_AFTER = re.compile(
    r"^[»\"'’”\s-]*(?:(?:флюид\w*|пород\w*|fluid|rock)\s+)?"
    r"(?:(?:в\s+источнике|в\s+статье|is|was|were|has\s+been)\s+)?"
    r"(?:не\s+(?:упомянут|указан|описан|подтвержд|обнаружен)|"
    r"not\s+(?:mentioned|reported|described|supported|detected|confirmed))", re.I,
)
_TRANSLATION = re.compile(r"перев[еёо]д\w*|перевод\w*|translat\w*", re.I)
_INCORRECT = re.compile(r"ошибоч\w*|невер\w*|некоррект\w*|incorrect\w*|wrong\w*|mistranslat\w*", re.I)


@lru_cache(maxsize=1)
def _terms():
    path = Path(__file__).resolve().parents[1] / "data" / "scientific_glossary.json"
    with path.open(encoding="utf-8") as source:
        entries = json.load(source)["terms"]
    return tuple({
        **entry,
        **{key: tuple(re.compile(pattern, re.I) for pattern in entry[key])
           for key in ("evidence_patterns", "rejected_patterns", "distinct_evidence_patterns")},
    } for entry in entries)


def _relevant_terms(evidence):
    return [entry for entry in _terms()
            if any(pattern.search(evidence) for pattern in entry["evidence_patterns"])]


def _nonassertive_mention(text, match):
    """Recognize a local denial/correction, never a distant block-wide negation."""
    left = 0
    right = len(text)
    for boundary in _CLAUSE_BOUNDARY.finditer(text):
        if boundary.end() <= match.start():
            left = boundary.end()
        elif boundary.start() >= match.end():
            right = boundary.start()
            break
    before = text[max(left, match.start() - 150):match.start()]
    after = text[match.end():min(right, match.end() + 150)]
    if _DIRECT_NEGATION.search(before) or _ABSENCE_BEFORE.search(before):
        return True
    if _ABSENCE_AFTER.search(after):
        return True
    local = before + match.group() + after
    return bool(_TRANSLATION.search(local) and _INCORRECT.search(local))


def render_glossary_hints(evidence: str, language: str = "ru") -> str:
    """Render only terminology relevant to supplied evidence, in ru or en."""
    selected = _relevant_terms(evidence)
    if not selected:
        return ""
    lang = "en" if language.lower().split("-")[0] == "en" else "ru"
    instruction = (
        "Use these scientific terms only where supported by the evidence; preserve original names and negation."
        if lang == "en" else
        "Используйте эти научные термины только по данным источников; сохраняйте исходные названия и отрицания."
    )
    lines = [instruction]
    for entry in selected:
        original = entry["preferred"]["en"]
        preferred = entry["preferred"][lang]
        lines.append(f"- {original}: {preferred}. {entry['note'][lang]}")
    return "\n".join(lines)


def validate_glossary_terms(text: str, evidence: str, language: str = "ru") -> None:
    """Reject known positive mistranslations; never modify text or add facts.

    Language selects the diagnostic language, not which scripts are checked:
    quoted original names can occur in either Russian or English answers.
    """
    for entry in _relevant_terms(evidence):
        if any(not _nonassertive_mention(evidence, match)
               for pattern in entry["distinct_evidence_patterns"]
               for match in pattern.finditer(evidence)):
            continue
        for pattern in entry["rejected_patterns"]:
            for match in pattern.finditer(text):
                if _nonassertive_mention(text, match):
                    continue
                # Import only on failure, so grounding can import this service.
                from app.services.scientific_grounding import ScientificGroundingError

                preferred = entry["preferred"].get(language, entry["preferred"]["ru"])
                raise ScientificGroundingError(
                    f"Scientific term is not supported by the cited evidence: use {preferred}."
                    if language == "en" else
                    f"Искажён научный термин в указанной цитате; используйте «{preferred}» и сохраните смысл источника."
                )
