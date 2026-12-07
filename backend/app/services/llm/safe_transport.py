"""Public HTTPS connections with DNS pinning; TLS still uses the original host."""
import asyncio
import ipaddress
import socket
import time

import httpcore
import httpx
from httpcore._backends.auto import AutoBackend
from httpcore._backends.sync import SyncBackend

from app.services.llm.base import LLMConfigurationError


def public_addresses(host: str, port: int) -> list[str]:
    try:
        records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise httpcore.ConnectError('Не удалось определить адрес API') from None
    addresses = []
    for record in records:
        address = ipaddress.ip_address(record[4][0])
        mapped = getattr(address, 'ipv4_mapped', None)
        if not address.is_global or mapped is not None and not mapped.is_global:
            raise LLMConfigurationError('API должен использовать публичный адрес; локальные сети недоступны')
        if str(address) not in addresses:
            addresses.append(str(address))
    if not addresses:
        raise httpcore.ConnectError('Не удалось определить адрес API')
    return addresses


class PublicAsyncBackend(httpcore.AsyncNetworkBackend):
    def __init__(self):
        self.delegate = AutoBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        started = time.monotonic()
        try:
            addresses = await asyncio.wait_for(asyncio.to_thread(public_addresses, host, port), timeout=timeout)
        except TimeoutError:
            raise httpcore.ConnectTimeout('Время определения адреса API истекло') from None
        for index, address in enumerate(addresses):
            remaining = None if timeout is None else max(0, timeout - (time.monotonic() - started))
            try:
                # Never pass the hostname to another resolver after validation.
                return await self.delegate.connect_tcp(host=address, port=port, timeout=remaining,
                    local_address=local_address, socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                if index == len(addresses) - 1:
                    raise

    async def sleep(self, seconds):
        await asyncio.sleep(seconds)


class PublicSyncBackend(httpcore.NetworkBackend):
    def __init__(self):
        self.delegate = SyncBackend()

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        started = time.monotonic()
        addresses = public_addresses(host, port)
        for index, address in enumerate(addresses):
            remaining = None if timeout is None else max(0, timeout - (time.monotonic() - started))
            try:
                return self.delegate.connect_tcp(host=address, port=port, timeout=remaining,
                    local_address=local_address, socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                if index == len(addresses) - 1:
                    raise

    def sleep(self, seconds):
        time.sleep(seconds)


class PublicAsyncTransport(httpx.AsyncHTTPTransport):
    def __init__(self):
        super().__init__(trust_env=False, retries=0)
        # httpx 0.28.1 exposes no network_backend constructor argument. Keep
        # its standard TLS/error/stream handling and replace only the backend.
        self._pool._network_backend = PublicAsyncBackend()


class PublicSyncTransport(httpx.HTTPTransport):
    def __init__(self):
        super().__init__(trust_env=False, retries=0)
        self._pool._network_backend = PublicSyncBackend()
