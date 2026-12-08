import io
import json
import pytest
from scripts.evaluate_assistant import AssistantClient, require_generation_permission


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


class Response:
    def __init__(self, value):
        self.body = io.BytesIO(json.dumps(value).encode())
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self): return self.body.read()


class FakeOpener:
    def __init__(self): self.requests = []
    def open(self, request, timeout):
        self.requests.append(request)
        return Response({'csrf_token': 'token'} if request.full_url.endswith('/api/auth/local-login') else {})


def test_local_login_is_fixed_local_target_and_sends_csrf():
    client = AssistantClient('http://127.0.0.1:8000')
    client.opener = FakeOpener()
    client.local_login()
    client.request('POST', '/assistant/ask', {'question': 'catalog'})
    assert client.opener.requests[0].full_url.endswith('/api/auth/local-login')
    assert client.opener.requests[0].get_header('Origin') == 'http://localhost:5173'
    assert client.opener.requests[1].get_header('X-csrf-token') == 'token'


@pytest.mark.parametrize('url', ['http://localhost.evil.example:8000', 'http://example.org', 'http://localhost@evil.example'])
def test_local_login_refuses_nonlocal_urls(url):
    client = AssistantClient(url)
    client.opener = FakeOpener()
    with pytest.raises(ValueError): client.local_login()
    assert not client.opener.requests


@pytest.mark.parametrize('denied', ['server_external_permission', 'enabled', 'external_transmission_enabled'])
def test_generation_uses_connection_enabled_flag_and_ignores_legacy_permissions(denied):
    class Client:
        def request(self, method, path):
            assert (method, path) == ('GET', '/api/ai-settings')
            flags = {'server_external_permission': True, 'enabled': True, 'external_transmission_enabled': True}
            flags[denied] = False
            return flags
    if denied == 'enabled':
        with pytest.raises(PermissionError): require_generation_permission(Client())
    else:
        require_generation_permission(Client())
