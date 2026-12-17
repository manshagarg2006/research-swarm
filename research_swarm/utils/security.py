"""Security helpers: URL validation, SSRF protection, prompt-injection screening."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlsplit


class UnsafeURLError(ValueError):
    pass


BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal", "metadata"}


def _ip_is_private(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return (
        addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast
        or addr.is_reserved or addr.is_unspecified or (isinstance(addr, ipaddress.IPv4Address) and addr in ipaddress.ip_network("100.64.0.0/10"))
    )


def resolve_host(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def validate_url(url: str, *, allowed_schemes: tuple[str, ...] = ("http", "https"),
                 block_private: bool = True, resolver=resolve_host) -> str:
    """Validate an external URL before fetching it.

    Rejects non-http(s) schemes, credentials in the URL, blocked host names and
    any host that resolves to a private, loopback, link-local or reserved
    address (SSRF protection). Must be called again for every redirect hop.
    """
    if not url or len(url) > 2048:
        raise UnsafeURLError("empty or overlong URL")
    parts = urlsplit(url)
    if parts.scheme.lower() not in allowed_schemes:
        raise UnsafeURLError(f"scheme not allowed: {parts.scheme!r}")
    if parts.username or parts.password:
        raise UnsafeURLError("credentials in URL are not allowed")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeURLError("missing host")
    if not block_private:
        return url
    if host in BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        raise UnsafeURLError(f"blocked host: {host}")
    try:
        ipaddress.ip_address(host)
        candidates = [host]
    except ValueError:
        try:
            candidates = resolver(host)
        except OSError as exc:
            raise UnsafeURLError(f"cannot resolve host {host}: {exc}") from exc
    for ip in candidates:
        if _ip_is_private(ip):
            raise UnsafeURLError(f"host {host} resolves to non-public address {ip}")
    return url


INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts)",
    r"disregard (the|all|your) (previous|prior|system)",
    r"you are now (a|an|in) ",
    r"system prompt",
    r"act as (a|an) ",
    r"<\s*/?\s*(system|assistant|instructions?)\s*>",
    r"do not (tell|inform) the user",
    r"new instructions?:",
]
_INJ = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def detect_prompt_injection(text: str) -> list[str]:
    return [m.group(0) for m in _INJ.finditer(text or "")][:10]


def sanitize_for_prompt(text: str, max_chars: int = 4000) -> str:
    """Neutralise retrieved text before it goes into a local-model prompt.

    Retrieved content is always wrapped as quoted data by the caller; this
    additionally strips role tags and defangs instruction-like phrases.
    """
    text = (text or "")[:max_chars]
    text = re.sub(r"<\s*/?\s*(system|assistant|user|instructions?)\s*>", "[tag removed]", text, flags=re.I)
    return _INJ.sub(lambda m: f"[possible injected instruction: {m.group(0)[:40]}]", text)


def safe_filename(name: str, max_len: int = 80) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return (name or "file")[:max_len]
