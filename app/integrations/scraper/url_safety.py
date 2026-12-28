import asyncio
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.core.net import ALLOWED_PORTS, IpAddress, is_obviously_internal_host, is_public_ip, parse_ip

ALLOWED_SCHEMES = {"http": 80, "https": 443}
MAX_REDIRECTS = 5


class UnsafeUrlError(ValueError):
    pass


@dataclass(frozen=True)
class SafeTarget:
    url: str
    host: str
    port: int
    ip: IpAddress


async def _resolve(host: str, port: int) -> list[IpAddress]:
    loop = asyncio.get_running_loop()  # getaddrinfo petli zdarzen nie blokuje serwera
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [parse_ip(info[4][0].split("%")[0]) for info in infos]


async def check_url(url: str) -> SafeTarget:
    parts = urlsplit(url)
    if parts.scheme not in ALLOWED_SCHEMES:
        raise UnsafeUrlError(f"Scheme not allowed: {parts.scheme!r}")
    host = parts.hostname
    if not host:
        raise UnsafeUrlError("URL has no host")
    try:
        port = parts.port or ALLOWED_SCHEMES[parts.scheme]
    except ValueError:
        raise UnsafeUrlError("Invalid port") from None
    if port not in ALLOWED_PORTS:
        raise UnsafeUrlError(f"Port not allowed: {port}")
    if parts.username or parts.password:
        raise UnsafeUrlError("Credentials in URL are not allowed")
    if is_obviously_internal_host(host):
        raise UnsafeUrlError(f"Internal host: {host}")

    try:
        ips = await _resolve(host, port)
    except OSError as e:
        raise UnsafeUrlError(f"Cannot resolve {host}: {e}") from None
    if not ips or any(ip is None or not is_public_ip(ip) for ip in ips):
        # WSZYSTKIE adresy musza byc publiczne - inaczej klient moglby wybrac ten prywatny
        raise UnsafeUrlError(f"{host} resolves to a non-public address")
    return SafeTarget(url=url, host=host, port=port, ip=ips[0])


def _pinned_request_url(target: SafeTarget) -> str:
    parts = urlsplit(target.url)
    ip = f"[{target.ip}]" if target.ip.version == 6 else str(target.ip)
    return urlunsplit((parts.scheme, f"{ip}:{target.port}", parts.path or "/", parts.query, ""))


def _host_header(target: SafeTarget, scheme: str) -> str:
    host = f"[{target.host}]" if ":" in target.host else target.host
    return host if target.port == ALLOWED_SCHEMES[scheme] else f"{host}:{target.port}"


async def fetch_public(
    url: str,
    *,
    headers: dict[str, str],
    timeout: float,
    verify,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.Response:
    async with httpx.AsyncClient(timeout=timeout, verify=verify, follow_redirects=False, transport=transport) as client:
        for _ in range(MAX_REDIRECTS + 1):
            target = await check_url(url)
            scheme = urlsplit(url).scheme
            response = await client.get(
                _pinned_request_url(target),
                headers={**headers, "Host": _host_header(target, scheme)},
                extensions={"sni_hostname": target.host},
            )
            if not response.is_redirect:
                return response
            url = urljoin(url, response.headers["location"])
        raise UnsafeUrlError("Too many redirects")
