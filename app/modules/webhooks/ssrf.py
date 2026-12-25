"""SSRF protection guard with DNS resolution checks, private/metadata blocking, and redirect validation."""

from collections.abc import Callable
import ipaddress
import socket
from urllib.parse import urlparse

from app.core.exceptions import BadRequestError

BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
)

# Extra non-global IPv4/IPv6 ranges beyond standard library helpers (e.g. CGNAT RFC 6598).
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")

ResolverFn = Callable[[str, int], list[str]]


def _default_dns_resolver(hostname: str, port: int) -> list[str]:
    """Resolve hostname to all IPv4/IPv6 address strings using system DNS."""
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str):
            ip_str = sockaddr[0]
            if ip_str not in ips:
                ips.append(ip_str)
    return ips


def _assert_ip_is_public(ip_str: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Reject loopback, RFC1918 private, link-local/metadata, CGNAT, multicast, reserved, and unspecified IPs."""
    ip = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        # Check IPv4-mapped IPv6 addresses like ::ffff:127.0.0.1 or ::ffff:169.254.169.254.
        ip = ip.ipv4_mapped

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NETWORK)
    ):
        raise BadRequestError(
            "Webhook URL resolves to an internal, private, or reserved IP range.",
            code="SSRF_BLOCKED",
        )
    return ip


def validate_webhook_url(url: str, require_https: bool = True) -> str:
    """Synchronously validate URL scheme, hostname, and literal IP ranges."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if require_https and scheme != "https":
        raise BadRequestError("Webhook URL must use HTTPS.", code="INVALID_WEBHOOK_URL")
    if scheme not in ("http", "https"):
        raise BadRequestError("Webhook URL must use HTTP or HTTPS.", code="INVALID_WEBHOOK_URL")
    if parsed.username or parsed.password:
        raise BadRequestError("Webhook URL must not contain embedded credentials.", code="INVALID_WEBHOOK_URL")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname or hostname in BLOCKED_HOSTNAMES or hostname.endswith(".local"):
        raise BadRequestError("Webhook URL hostname is forbidden (SSRF guard).", code="SSRF_BLOCKED")

    try:
        _assert_ip_is_public(hostname)
    except ValueError:
        pass  # Hostname is a domain name; DNS check happens in validate_and_resolve_webhook_target.

    return cleaned


def validate_and_resolve_webhook_target(
    url: str,
    require_https: bool = True,
    resolver: ResolverFn | None = None,
) -> tuple[str, str]:
    """Validate URL, resolve DNS, reject if ANY returned IP is non-public, and return (url, pinned_ip).

    Binding the outbound connection to ``pinned_ip`` (while preserving the TLS SNI / Host header)
    closes the DNS-rebinding / TOCTOU window between validation and connection.
    """
    cleaned = validate_webhook_url(url, require_https=require_https)
    parsed = urlparse(cleaned)
    hostname = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)

    # Literal IP address shortcut.
    try:
        ip = _assert_ip_is_public(hostname)
        return cleaned, str(ip)
    except ValueError:
        pass

    resolve_fn = resolver or _default_dns_resolver
    try:
        resolved_ips = resolve_fn(hostname, port)
    except OSError as exc:
        raise BadRequestError(
            "Webhook URL hostname could not be resolved.",
            code="SSRF_DNS_FAILED",
        ) from exc

    if not resolved_ips:
        raise BadRequestError(
            "Webhook URL hostname resolved to no IP addresses.",
            code="SSRF_DNS_FAILED",
        )

    validated_ips: list[str] = []
    for ip_str in resolved_ips:
        validated = _assert_ip_is_public(ip_str)
        validated_ips.append(str(validated))

    # Return the first validated public IP so the transport can pin the connection target.
    return cleaned, validated_ips[0]


def validate_redirect_blocked(status_code: int, location: str | None) -> None:
    """Reject HTTP redirects on outbound webhooks to prevent redirect-based SSRF bypasses."""
    if status_code in (301, 302, 303, 307, 308):
        raise BadRequestError(
            f"Outbound webhook redirects are forbidden (HTTP {status_code} -> {location or 'unknown'}).",
            code="SSRF_REDIRECT_BLOCKED",
        )
