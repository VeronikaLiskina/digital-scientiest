import pytest
from app.models.author import Author
from tests.conftest import TestingSessionLocal


@pytest.mark.asyncio
async def test_roster_import_links_existing_authors_without_creating_people(client):
    # Exact initials, transliteration and mixed-alphabet OCR spellings are
    # supported; a matching surname alone must never establish membership.
    names = [
        "Михеева Е.А.", "Михеева Е.В.", "Михеева Е.",
        "Аржанников С.Г.", "Аржанникова А.В.",
        "San’kov V.A.", "Smekalin O.P.", "Stanevich A.M.",
        "Turutanov E.Kh.", "Туpутанов Е.X.",
        "Жиличева А.Н.", "Мальцев А.С.", "Иванов А.В.", "Данилова Ю.В.",
        "Михеева Елена Андреевна",
    ]
    for name in names:
        await client.post("/api/authors", json={"full_name": name})
    before = (await client.get("/api/authors")).json()

    from app.services.laboratory_roster import import_laboratory_roster
    async with TestingSessionLocal() as db:
        await import_laboratory_roster(db)
        await db.commit()
    async with TestingSessionLocal() as db:
        await import_laboratory_roster(db)
        await db.commit()

    response = await client.get("/api/laboratories")
    assert response.status_code == 200
    labs = response.json()
    assert len(labs) == 9
    by_name = {lab["name"]: {a["full_name"] for a in lab["authors"]} for lab in labs}
    assert by_name["Лаборатория орогенеза"] == {"Михеева Е.А."}
    assert by_name["Лаборатория современной геодинамики"] == {
        "Аржанников С.Г.", "Аржанникова А.В.", "San’kov V.A.", "Smekalin O.P.",
    }
    assert by_name["Лаборатория комплексной геофизики"] == {"Turutanov E.Kh.", "Туpутанов Е.X."}
    assert by_name["Лаборатория геологии нефти и газа"] == {"Stanevich A.M."}
    # These three people occur only in a centre, which is outside this import.
    assert by_name["Лаборатория комплексных исследований Арктики"] == set()
    linked_names = {name for names in by_name.values() for name in names}
    assert linked_names.isdisjoint({"Жиличева А.Н.", "Мальцев А.С.", "Иванов А.В."})
    assert by_name["Лаборатория инженерной геологии и геоэкологии"] == set()
    assert (await client.get("/api/authors")).json() == before


@pytest.mark.asyncio
async def test_author_can_belong_to_multiple_laboratories_and_delete_cleans_links(client):
    from app.models.laboratory import Laboratory

    response = await client.post("/api/authors", json={"full_name": "Юрьев Антон Александрович"})
    author_id = response.json()["id"]
    async with TestingSessionLocal() as db:
        author = await db.get(Author, author_id)
        db.add_all([
            Laboratory(name="Лаборатория Арктики", authors=[author]),
            Laboratory(name="Лаборатория геоэкологии", authors=[author]),
        ])
        await db.commit()
    labs = (await client.get("/api/laboratories")).json()
    assert [a["id"] for lab in labs for a in lab["authors"]] == [author_id, author_id]

    assert (await client.delete(f"/api/authors/{author_id}")).status_code == 204
    labs = (await client.get("/api/laboratories")).json()
    assert len(labs) == 2
    assert all(lab["authors"] == [] for lab in labs)


@pytest.mark.asyncio
async def test_import_preserves_existing_memberships(client):
    from app.models.laboratory import Laboratory
    from app.services.laboratory_roster import import_laboratory_roster

    response = await client.post("/api/authors", json={"full_name": "Ручной Автор"})
    author_id = response.json()["id"]
    async with TestingSessionLocal() as db:
        author = await db.get(Author, author_id)
        db.add(Laboratory(name="Лаборатория орогенеза", authors=[author]))
        await db.commit()
        await import_laboratory_roster(db)
        await db.commit()
    labs = (await client.get("/api/laboratories")).json()
    lab = next(lab for lab in labs if lab["name"] == "Лаборатория орогенеза")
    assert [author["id"] for author in lab["authors"]] == [author_id]


@pytest.mark.asyncio
async def test_roster_match_requires_both_initials_and_rejects_conflicting_full_names(client):
    from app.services.laboratory_roster import roster_names_match

    assert roster_names_match("Михеева Е.А.", "Михеева Екатерина Андреевна")
    assert not roster_names_match("Михеева Е.В.", "Михеева Екатерина Андреевна")
    assert not roster_names_match("Михеева Е.", "Михеева Екатерина Андреевна")
    assert not roster_names_match("Михеева Елена Андреевна", "Михеева Екатерина Андреевна")
    assert not roster_names_match("Михеева Елена А.", "Михеева Екатерина Андреевна")
    assert not roster_names_match("Mikheeva Elena A.", "Михеева Екатерина Андреевна")
    assert not roster_names_match("Михеева Елена Андреевна.", "Михеева Екатерина Андреевна")
    assert roster_names_match("Михеева Екатерина А.", "Михеева Екатерина Андреевна")
    assert roster_names_match("Мальцев А.С.", "Мальцев Артем Сергеевич")


@pytest.mark.asyncio
async def test_manage_laboratory_and_memberships_without_deleting_authors(client):
    first = (await client.post("/api/authors", json={"full_name": "Первый Автор"})).json()
    second = (await client.post("/api/authors", json={"full_name": "Второй Автор"})).json()
    created = await client.post("/api/laboratories", json={
        "name": "  Лаборатория   геофизики  ", "author_ids": [first["id"], first["id"]],
    })
    assert created.status_code == 201
    lab = created.json()
    assert lab["name"] == "Лаборатория геофизики"
    assert [a["id"] for a in lab["authors"]] == [first["id"]]
    lab_url = f"/api/laboratories/{lab['id']}"

    renamed = await client.patch(lab_url, json={"name": "Лаборатория исследований"})
    assert renamed.status_code == 200
    assert [a["id"] for a in renamed.json()["authors"]] == [first["id"]]
    changed = await client.patch(lab_url, json={"author_ids": [second["id"]]})
    assert changed.status_code == 200
    assert [a["id"] for a in changed.json()["authors"]] == [second["id"]]
    assert (await client.get(lab_url)).json()["name"] == "Лаборатория исследований"

    other = await client.post("/api/laboratories", json={"name": "Другая лаборатория", "author_ids": [second["id"]]})
    assert other.status_code == 201
    assert (await client.delete(lab_url)).status_code == 204
    assert (await client.get(lab_url)).status_code == 404
    assert len((await client.get("/api/authors")).json()) == 2
    remaining = (await client.get(f"/api/laboratories/{other.json()['id']}")).json()
    assert [a["id"] for a in remaining["authors"]] == [second["id"]]
    cleared = await client.patch(f"/api/laboratories/{remaining['id']}", json={"author_ids": []})
    assert cleared.status_code == 200
    assert cleared.json()["authors"] == []


@pytest.mark.asyncio
async def test_missing_author_does_not_partially_save_laboratory(client):
    invalid = await client.post("/api/laboratories", json={"name": "Новая лаборатория", "author_ids": [999999]})
    assert invalid.status_code == 400
    assert (await client.get("/api/laboratories")).json() == []
    author = (await client.post("/api/authors", json={"full_name": "Существующий Автор"})).json()
    created = await client.post("/api/laboratories", json={"name": "Сохранённое название", "author_ids": [author["id"]]})
    lab_url = f"/api/laboratories/{created.json()['id']}"
    response = await client.patch(lab_url, json={"name": "Другое название", "author_ids": [999999]})
    assert response.status_code == 400
    saved = (await client.get(lab_url)).json()
    assert saved["name"] == "Сохранённое название"
    assert [a["id"] for a in saved["authors"]] == [author["id"]]


@pytest.mark.asyncio
async def test_laboratory_duplicate_names_are_rejected_after_normalization(client):
    first = await client.post("/api/laboratories", json={"name": "Лаборатория геофизики"})
    assert first.status_code == 201
    duplicate = await client.post("/api/laboratories", json={"name": "  лаборатория   ГЕОФИЗИКИ  "})
    assert duplicate.status_code == 409
    second = (await client.post("/api/laboratories", json={"name": "Лаборатория Арктики"})).json()
    response = await client.patch(f"/api/laboratories/{second['id']}", json={"name": "ЛАБОРАТОРИЯ ГЕОФИЗИКИ"})
    assert response.status_code == 409
    assert (await client.get(f"/api/laboratories/{second['id']}")).json()["name"] == "Лаборатория Арктики"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["", "   ", "я" * 256, None])
async def test_invalid_laboratory_name_is_rejected(client, name):
    assert (await client.post("/api/laboratories", json={"name": name})).status_code == 422
    valid = (await client.post("/api/laboratories", json={"name": "Лаборатория"})).json()
    assert (await client.patch(f"/api/laboratories/{valid['id']}", json={"name": name})).status_code == 422


@pytest.mark.asyncio
async def test_null_author_list_is_rejected_and_missing_laboratories_return_404(client):
    assert (await client.post("/api/laboratories", json={"name": "Лаборатория", "author_ids": None})).status_code == 422
    valid = (await client.post("/api/laboratories", json={"name": "Лаборатория"})).json()
    assert (await client.patch(f"/api/laboratories/{valid['id']}", json={"author_ids": None})).status_code == 422
    assert (await client.get("/api/laboratories/999999")).status_code == 404
    assert (await client.patch("/api/laboratories/999999", json={"name": "Другая"})).status_code == 404
    assert (await client.delete("/api/laboratories/999999")).status_code == 404


@pytest.mark.asyncio
async def test_database_rejects_case_variant_after_preflight_race(client):
    from sqlalchemy.exc import IntegrityError
    from app.models.laboratory import Laboratory

    async with TestingSessionLocal() as first:
        first.add(Laboratory(name="Лаборатория геофизики", authors=[]))
        await first.commit()
    # A second request may have checked before the first transaction committed.
    # PostgreSQL must still prevent the case variant independently of the API.
    async with TestingSessionLocal() as second:
        second.add(Laboratory(name="ЛАБОРАТОРИЯ ГЕОФИЗИКИ", authors=[]))
        with pytest.raises(IntegrityError):
            await second.commit()
        await second.rollback()
