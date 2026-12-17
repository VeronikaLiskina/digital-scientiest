import os
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.engine import make_url

from app.main import app
from app.db.database import Base, get_db
from app.core.config import settings

# Импортируем модели, чтобы SQLAlchemy знал, какие таблицы создавать
from app.models.author import Author  # noqa: F401
from app.models.topic import Topic  # noqa: F401
from app.models.keyword import Keyword  # noqa: F401
from app.models.publication import Publication  # noqa: F401
from app.models.source_file import SourceFile  # noqa: F401
from app.models.document_chunk import DocumentChunk  # noqa: F401
from app.models.processing_log import ProcessingLog  # noqa: F401
from app.models.publication_import import ImportBatch, ImportItem  # noqa: F401


_test_default = make_url(settings.database_url)
if _test_default.host == "db":
    _test_default = _test_default.set(host="127.0.0.1", port=55432)
_test_default = _test_default.set(database="digital_scientist_test")
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", _test_default.render_as_string(hide_password=False))

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    echo=False,
    connect_args={"ssl": False},
    poolclass=NullPool,
)

TestingSessionLocal = async_sessionmaker(
    bind=test_engine,
    expire_on_commit=False,
)


@pytest.fixture(autouse=True)
def isolate_runtime_ai_configuration(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    from pydantic import SecretStr
    monkeypatch.setattr(settings, 'ai_config_path', str(tmp_path / 'ai-config' / 'settings.json'))
    monkeypatch.setattr(settings, 'llm_encryption_key', SecretStr(Fernet.generate_key().decode()))
    monkeypatch.setattr(settings, 'groq_api_key', SecretStr(''))
    monkeypatch.setattr(settings, 'llm_api_key', SecretStr(''))


@pytest.fixture(autouse=True)
def disable_shared_ocr_cache(monkeypatch):
    # OCR tests often replace recognition; cached text must not hide those
    # replacements or leak between tests. Cache integration opts in explicitly.
    monkeypatch.setattr(settings, "pdf_ocr_cache_enabled", False)
    from app.api import assistant
    from collections import OrderedDict
    monkeypatch.setattr(assistant, "_translation_cache", OrderedDict())


@pytest.fixture(autouse=True)
def substitute_entailment_model(monkeypatch):
    """Legacy route tests isolate new costly model inference, not validators.

    Dedicated scientific-claims tests inject RemoteClaimVerifier with controlled
    model responses and exercise its real verdict/quotation validation.
    """
    from app.services import assistant_generation_service
    from app.services.scientific_claims import ClaimVerdict

    class ModelScores:
        async def verify(self, claims, sources, *, evidence_spans=None):
            from app.services.scientific_evidence import build_evidence_spans
            spans = evidence_spans if evidence_spans is not None else build_evidence_spans(sources)
            return [ClaimVerdict(True, "entailment", list(c["source_ids"]),
                [span.quotation() for span in spans.values() if span.source_id in c["source_ids"]]) for c in claims]

    monkeypatch.setattr(assistant_generation_service, "create_claim_verifier", lambda _: ModelScores())


@pytest.fixture
def ocr_cache(monkeypatch):
    from app.services import pdf_ocr_cache

    monkeypatch.setattr(settings, "pdf_ocr_cache_enabled", True)
    monkeypatch.setattr(pdf_ocr_cache, "_unavailable_until", 0)
    namespace = f"test:ocr:{uuid.uuid4().hex}"
    monkeypatch.setattr(pdf_ocr_cache, "CACHE_KEY", namespace + ":pages")
    monkeypatch.setattr(pdf_ocr_cache, "CACHE_ORDER_KEY", namespace + ":order")
    client = pdf_ocr_cache._client()
    client.ping()
    try:
        yield pdf_ocr_cache
    finally:
        client.delete(namespace + ":pages", namespace + ":order")


async def override_get_db():
    async with TestingSessionLocal() as session:
        yield session


@pytest_asyncio.fixture(autouse=True)
async def prepare_test_database():
    async with test_engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    yield

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def client(request):
    app.dependency_overrides[get_db] = override_get_db

    # Existing functional tests exercise curator workflows. Authentication's
    # own negative tests opt out and use genuine cookies, sessions and CSRF.
    if request.node.get_closest_marker("real_auth") is None:
        from app.models.user import User
        from app.security.dependencies import current_user
        async with TestingSessionLocal() as db:
            curator = User(username="fixture-curator", password_hash="unused-in-functional-tests", role="curator")
            db.add(curator)
            await db.commit()
        app.dependency_overrides[current_user] = lambda: curator

    transport = ASGITransport(app=app)

    try:
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as async_client:
            yield async_client
    finally:
        app.dependency_overrides.clear()
