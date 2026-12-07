import pytest

from app.services.ai_configuration import validate_api_url
from app.services.llm.base import LLMConfigurationError


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def test_custom_public_https_endpoint_is_accepted_without_dns_at_save():
    assert validate_api_url('https://models.institute.example/v1/') == 'https://models.institute.example/v1'


@pytest.mark.parametrize('url', [
    'https://127.0.0.1/v1', 'https://[::1]/v1', 'https://169.254.169.254/v1',
    'https://10.1.2.3/v1', 'https://192.168.1.1/v1', 'https://100.64.0.1/v1',
    'https://localhost/v1', 'https://service.local/v1', 'http://models.example/v1',
    'https://user:secret@models.example/v1', 'https://models.example/v1?key=secret',
    'https://models.example/v1#fragment', 'https://models.example/\\@127.0.0.1/v1',
])
def test_unsafe_base_urls_are_rejected(url):
    with pytest.raises(LLMConfigurationError):
        validate_api_url(url)


def test_dns_with_any_private_address_is_rejected(monkeypatch):
    from app.services.llm import safe_transport
    monkeypatch.setattr(safe_transport.socket, 'getaddrinfo', lambda *a, **k: [
        (2, 1, 6, '', ('93.184.216.34', 443)), (2, 1, 6, '', ('127.0.0.1', 443)),
    ])
    with pytest.raises(LLMConfigurationError):
        safe_transport.public_addresses('models.example', 443)


async def test_async_connection_pins_checked_dns_address(monkeypatch):
    from app.services.llm import safe_transport
    seen = []
    dns_calls = []

    def resolve(*args, **kwargs):
        dns_calls.append(args)
        return [(2, 1, 6, '', ('93.184.216.34' if len(dns_calls) == 1 else '127.0.0.1', 443))]

    class Network:
        async def connect_tcp(self, **kwargs):
            seen.append(kwargs)
            return 'stream'

    monkeypatch.setattr(safe_transport.socket, 'getaddrinfo', resolve)
    backend = safe_transport.PublicAsyncBackend()
    backend.delegate = Network()
    assert await backend.connect_tcp('models.example', 443, timeout=2) == 'stream'
    assert seen[0]['host'] == '93.184.216.34'
    assert len(dns_calls) == 1


def test_sync_connection_pins_checked_dns_address(monkeypatch):
    from app.services.llm import safe_transport
    seen = []
    monkeypatch.setattr(safe_transport.socket, 'getaddrinfo', lambda *a, **k: [(2, 1, 6, '', ('93.184.216.34', 443))])

    class Network:
        def connect_tcp(self, **kwargs):
            seen.append(kwargs)
            return 'stream'

    backend = safe_transport.PublicSyncBackend()
    backend.delegate = Network()
    assert backend.connect_tcp('models.example', 443, timeout=2) == 'stream'
    assert seen[0]['host'] == '93.184.216.34'


async def test_remote_provider_uses_public_address_guard_before_network(monkeypatch):
    from app.services.llm import safe_transport
    from app.services.llm.remote_api import RemoteAPILLMProvider

    def reject(*args):
        raise LLMConfigurationError('private address rejected')

    async def no_socket(*args, **kwargs):
        pytest.fail('A blocked endpoint must never open a connection')

    monkeypatch.setattr(safe_transport, 'public_addresses', reject)
    monkeypatch.setattr(safe_transport.AutoBackend, 'connect_tcp', no_socket)
    provider = RemoteAPILLMProvider(base_url='https://models.example/v1', api_key='test',
        model='model', timeout_seconds=2, max_completion_tokens=16)
    with pytest.raises(LLMConfigurationError, match='private address rejected'):
        await provider.generate('question', system_prompt='rules')


async def test_real_transport_keeps_tls_hostname_while_connecting_to_pinned_ip(monkeypatch):
    import httpx
    from app.services.llm import safe_transport
    seen = {}
    monkeypatch.setattr(safe_transport.socket, 'getaddrinfo', lambda *a, **k: [(2, 1, 6, '', ('93.184.216.34', 443))])
    monkeypatch.setenv('HTTPS_PROXY', 'http://127.0.0.1:9999')

    class Stream:
        sent = False
        async def start_tls(self, **kwargs):
            seen['tls_host'] = kwargs['server_hostname']
            return self
        async def read(self, *args, **kwargs):
            if self.sent:
                return b''
            self.sent = True
            return b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK'
        async def write(self, buffer, **kwargs):
            seen['request'] = seen.get('request', b'') + buffer
        async def aclose(self):
            pass
        def get_extra_info(self, name):
            return None

    class Network:
        async def connect_tcp(self, **kwargs):
            seen['tcp_host'] = kwargs['host']
            return Stream()

    transport = safe_transport.PublicAsyncTransport()
    transport._pool._network_backend.delegate = Network()
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        response = await client.get('https://models.example/v1')
    assert response.text == 'OK'
    assert seen['tcp_host'] == '93.184.216.34'
    assert seen['tls_host'] == 'models.example'
    assert b'Host: models.example' in seen['request']
