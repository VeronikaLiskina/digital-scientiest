"""Cached models must not require a successful Hub request on each startup."""
import sys
from types import SimpleNamespace

import pytest

from app.core.embedding_models import E5_MODEL_NAME
from app.services.embedding_service import EmbeddingService
from app.services.reranker_service import RerankerError, RerankerService


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


@pytest.mark.parametrize("kind", ["embedding", "reranker"])
@pytest.mark.parametrize("cache_present", [True, False])
def test_pretrained_model_uses_cache_before_download(monkeypatch, kind, cache_present):
    attempts = []

    def load(name, *, local_files_only=False):
        attempts.append(local_files_only)
        if local_files_only and not cache_present:
            raise OSError("Model is missing from the local cache")
        return SimpleNamespace(origin="cache" if local_files_only else "download", eval=lambda: None)

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(set_num_threads=lambda _: None))
    if kind == "embedding":
        monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=load))
        service = EmbeddingService(E5_MODEL_NAME)
    else:
        factory = SimpleNamespace(from_pretrained=load)
        monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(
            AutoTokenizer=factory, AutoModelForSequenceClassification=factory))
        service = RerankerService()
    assert service.model.origin == ("cache" if cache_present else "download")
    assert attempts == ([True] if cache_present else [True, False]) * (1 if kind == "embedding" else 2)


@pytest.mark.parametrize("kind", ["embedding", "reranker"])
def test_unrelated_model_failure_does_not_start_a_download(monkeypatch, kind):
    attempts = []

    def load(name, *, local_files_only=False):
        attempts.append(local_files_only)
        raise RuntimeError("Invalid model implementation")

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(set_num_threads=lambda _: None))
    if kind == "embedding":
        monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=load))
        with pytest.raises(RuntimeError, match="Invalid model implementation"):
            EmbeddingService(E5_MODEL_NAME)
    else:
        factory = SimpleNamespace(from_pretrained=load)
        monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(
            AutoTokenizer=factory, AutoModelForSequenceClassification=factory))
        with pytest.raises(RerankerError, match="Could not load reranker"):
            RerankerService()
    assert attempts == [True]
