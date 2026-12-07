"""Explicit import of the laboratory personnel lists supplied by the user.

Never creates authors or modifies their names. Re-running only adds missing
memberships, so manually maintained links are preserved.
"""

import json
from pathlib import Path
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.author import Author
from app.models.laboratory import Laboratory
from app.utils.normalization import author_identity_signature, normalize_author_identity_token


ROSTER_PATH = Path(__file__).resolve().parents[1] / "data" / "laboratory_roster.json"
_LOOKALIKE_LETTERS = str.maketrans("ABCEHKMOPTXaceopxy", "АВСЕНКМОРТХасеорху")


def _clean_mixed_alphabet(value: str) -> str:
    # Correct visual OCR substitutions only in words containing Cyrillic;
    # genuine Latin transliterations must retain their pronunciation.
    return " ".join(
        token.translate(_LOOKALIKE_LETTERS) if re.search(r"[А-Яа-яЁё]", token) else token
        for token in value.split()
    )


def roster_names_match(author_name: str, employee_name: str) -> bool:
    author_name = _clean_mixed_alphabet(author_name)
    employee_name = _clean_mixed_alphabet(employee_name)
    left = author_identity_signature(author_name)
    right = author_identity_signature(employee_name)
    if left is None or right is None or len(left[1]) != 2 or left != right:
        return False
    words = re.findall(r"[A-Za-zА-Яа-яЁё]+(?:[-’'][A-Za-zА-Яа-яЁё]+)*", author_name)
    employee_words = employee_name.split()
    if len(words) != 3 or len(employee_words) != 3:
        return False
    # Supported catalogue formats put the surname first or last. Preserve
    # explicit first names and patronymics before accepting equal initials.
    if normalize_author_identity_token(words[0]) == right[0]:
        written_names = words[1:]
    elif normalize_author_identity_token(words[-1]) == right[0]:
        written_names = words[:-1]
    else:
        return False
    for written, expected in zip(written_names, employee_words[1:]):
        if len(written) == 1 or written.casefold() in {"yu", "ya", "yo", "zh", "kh", "ch", "sh"}:
            continue
        if normalize_author_identity_token(written) != normalize_author_identity_token(expected):
            return False
    return True


async def import_laboratory_roster(db: AsyncSession) -> dict:
    roster = json.loads(ROSTER_PATH.read_text(encoding="utf-8"))
    authors = list((await db.scalars(select(Author))).all())
    laboratories = {
        lab.name: lab for lab in (await db.scalars(select(Laboratory))).all()
    }
    added_links = []
    for entry in roster:
        lab = laboratories.get(entry["name"])
        if lab is None:
            lab = Laboratory(name=entry["name"], authors=[])
            db.add(lab)
            laboratories[lab.name] = lab
        linked_ids = {author.id for author in lab.authors}
        for author in authors:
            matches = [name for name in entry["employees"] if roster_names_match(author.full_name, name)]
            if len(matches) == 1 and author.id not in linked_ids:
                lab.authors.append(author)
                linked_ids.add(author.id)
                added_links.append({"author_id": author.id, "author": author.full_name, "laboratory": lab.name})
    await db.flush()
    return {"laboratories": len(roster), "added_links": added_links}
