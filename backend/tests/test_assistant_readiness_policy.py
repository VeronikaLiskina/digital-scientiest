import pytest
from types import SimpleNamespace
from app.services.ai_configuration import AIConfiguration
from scripts import check_assistant_readiness as readiness


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


@pytest.mark.asyncio
async def test_global_ban_never_constructs_or_calls_api(monkeypatch):
    async def database():
        return {'publications': 1, 'statuses': {'processed': 1}, 'unsearchable_chunks': 0,
                'publications_without_chunks': [], 'missing_pdf_ids': []}
    async def dispose():
        pass
    monkeypatch.setattr(readiness, 'inspect_database', database)
    monkeypatch.setattr(readiness, 'engine', SimpleNamespace(dispose=dispose))
    monkeypatch.setattr(readiness, 'cached_model_ready', lambda _: True)
    monkeypatch.setattr(readiness.settings, 'external_ai_allowed', False)
    monkeypatch.setattr(readiness, 'get_ai_configuration', lambda: AIConfiguration(
        enabled=True, external_transmission_enabled=True, api_key='secret'))
    monkeypatch.setattr(readiness, 'create_http_llm_provider', lambda **_: pytest.fail('must not construct provider'))
    from app.celery_app import celery_app
    monkeypatch.setattr(celery_app.control, 'ping', lambda **_: [1])
    report = await readiness.inspect(True)
    assert report['api']['status'] == 'external_transmission_disabled'
    assert report['api']['checked'] is False
    assert 'external_transmission_disabled' in report['issues']
    assert report['ready'] is False
    assert 'secret' not in str(report)


@pytest.mark.asyncio
async def test_unreviewed_records_prevent_full_readiness(monkeypatch):
    async def database():
        return {'publications': 3, 'statuses': {'processed': 3}, 'review_statuses': {'verified': 1, 'needs_review': 2},
                'scientifically_approved': 1, 'external_transfer_eligible': 0,
                'unsearchable_chunks': 0, 'publications_without_chunks': [], 'missing_pdf_ids': []}
    async def dispose():
        pass
    monkeypatch.setattr(readiness, 'inspect_database', database)
    monkeypatch.setattr(readiness, 'engine', SimpleNamespace(dispose=dispose))
    monkeypatch.setattr(readiness, 'cached_model_ready', lambda _: True)
    monkeypatch.setattr(readiness.settings, 'external_ai_allowed', False)
    monkeypatch.setattr(readiness, 'get_ai_configuration', lambda: AIConfiguration())
    from app.celery_app import celery_app
    monkeypatch.setattr(celery_app.control, 'ping', lambda **_: [1])
    report = await readiness.inspect(False)
    assert 'unreviewed_publications' in report['issues']
    assert report['database']['scientifically_approved'] == 1
    assert report['ready'] is False
