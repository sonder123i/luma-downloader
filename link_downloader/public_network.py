"""Public-only outbound guard for the yt-dlp video channel.

The web-media path has its own transport with a strict public-address boundary.
The ordinary video channel delegates transport to yt-dlp, whose default handlers
follow arbitrary redirects and resolve hostnames themselves.  This module gives
that channel the same boundary:

* only ``http``/``https`` with no userinfo;
* every hostname is resolved before any request and *all* answers must be
  public addresses (reusing :func:`web_media.resolve_public_host`, so offline
  fixtures keep their single resolver seam);
* the validated address list is pinned to the socket connection, so a DNS
  rebinding answer cannot replace it between validation and connect;
* proxies and alternate handlers (curl_cffi/websockets) are disabled.

No request may leave this module without going through :func:`validate_url`.
"""

from __future__ import annotations

import http.client
import socket
from urllib.parse import urlsplit

from . import web_media

BLOCKED = "该地址不允许访问，请更换公开的 http/https 链接。"


class BlockedAddress(ValueError):
    """Raised before a request or connection to a non-public destination."""


def parse_target(url):
    """Validate URL syntax and return ``(scheme, host, port, request_target)``."""
    if not isinstance(url, str):
        raise BlockedAddress(BLOCKED)
    try:
        parts = urlsplit(url.strip())
        scheme = parts.scheme.lower()
        host = parts.hostname
        port = parts.port
    except ValueError as error:
        raise BlockedAddress(BLOCKED) from error
    if scheme not in ("http", "https") or not host or not host.isascii():
        raise BlockedAddress(BLOCKED)
    if parts.username is not None or parts.password is not None:
        raise BlockedAddress(BLOCKED)
    if port is None:
        port = 443 if scheme == "https" else 80
    if not 1 <= port <= 65535:
        raise BlockedAddress(BLOCKED)
    target = parts.path or "/"
    if parts.query:
        target = f"{target}?{parts.query}"
    if not all(0x20 < ord(char) < 0x7f for char in target):
        raise BlockedAddress(BLOCKED)
    return scheme, host.lower(), port, target


def check_syntax(url):
    """Validate URL syntax and reject private/loopback/reserved IP literals.

    Unlike :func:`validate_url`, this does not resolve hostnames: the transport
    layer resolves and pins public addresses immediately before every request.
    This entry check is safe for callers whose engine is stubbed in offline
    tests, while still refusing obviously unsafe literal destinations.
    """
    _scheme, host, _port, _target = parse_target(url)
    if host in ("localhost", "localhost.localdomain"):
        raise BlockedAddress(BLOCKED)
    try:
        import ipaddress
        address = ipaddress.ip_address(host)
    except ValueError:
        return  # A DNS name; resolved and checked in the transport.
    if not web_media._is_public_address(address):
        raise BlockedAddress(BLOCKED)


def validate_url(url):
    """Validate a URL and pin its public addresses.

    Returns ``(url, (host, port), addresses)`` where each address is a
    ``(family, sockaddr)`` pair from :func:`web_media.resolve_public_host`.
    """
    scheme, host, port, _target = parse_target(url)
    addresses = web_media.resolve_public_host(host, port)
    if not addresses:
        raise BlockedAddress(BLOCKED)
    return url, (host, port), tuple(addresses)


def _make_handler():
    """Build the guarded urllib handler against the installed yt-dlp version."""
    import urllib.error
    import urllib.request

    from yt_dlp.networking._urllib import (
        DataHandler,
        HTTPCookieProcessor,
        HTTPDefaultErrorHandler,
        HTTPErrorProcessor,
        HTTPHandler,
        RedirectHandler,
        UnknownHandler,
        UrllibRH,
        UrllibResponseAdapter,
        handle_response_read_exceptions,
    )
    from yt_dlp.networking.common import UnsupportedRequest
    from yt_dlp.networking.exceptions import HTTPError, ProxyError, RequestError, TransportError

    def _pin(req):
        value = getattr(req, "_luma_pinned", None)
        if not value:
            raise OSError(BLOCKED)
        return value

    def _pinned_connection(base, addresses):
        """A connection class that connects only to validated addresses."""

        class Pinned(base):
            def connect(self):
                err = None
                for family, sockaddr in addresses:
                    sock = socket.socket(family, socket.SOCK_STREAM)
                    try:
                        if self.timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                            sock.settimeout(self.timeout)
                        if getattr(self, "source_address", None):
                            sock.bind((self.source_address, 0))
                        sock.connect(sockaddr)
                        self.sock = sock
                        if isinstance(self, http.client.HTTPSConnection):
                            self.sock = self._context.wrap_socket(
                                self.sock, server_hostname=self.host)
                        return
                    except OSError as error:
                        sock.close()
                        err = error
                raise err or OSError(BLOCKED)

        return Pinned

    class GuardedHTTPHandler(HTTPHandler):
        """Pin every connection to the addresses approved by ``validate_url``."""

        def http_open(self, req):
            origin, addresses = _pin(req)
            _scheme, host, port, _ = parse_target(req.full_url)
            if (host, port) != origin:
                raise OSError(BLOCKED)
            return self.do_open(
                _pinned_connection(http.client.HTTPConnection, addresses), req)

        def https_open(self, req):
            origin, addresses = _pin(req)
            _scheme, host, port, _ = parse_target(req.full_url)
            if (host, port) != origin:
                raise OSError(BLOCKED)
            return self.do_open(
                _pinned_connection(http.client.HTTPSConnection, addresses),
                req, context=self._context)

    class GuardedRedirectHandler(RedirectHandler):
        """Validate and pin every redirect hop before urllib follows it."""

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            _url, origin, addresses = validate_url(newurl)
            result = super().redirect_request(req, fp, code, msg, headers, newurl)
            result._luma_pinned = (origin, addresses)
            return result

    class GuardedUrllibRH(UrllibRH):
        """A single-handler urllib transport with no proxy or alternate schemes."""

        _SUPPORTED_URL_SCHEMES = ("http", "https")
        _SUPPORTED_PROXY_SCHEMES = ()
        RH_NAME = "luma-public-urllib"

        def __init__(self, **kwargs):
            kwargs["proxies"] = {}
            super().__init__(**kwargs)

        def _create_instance(self, proxies, cookiejar, legacy_ssl_support=None):
            opener = urllib.request.OpenerDirector()
            handlers = [
                GuardedHTTPHandler(
                    debuglevel=int(bool(self.verbose)),
                    context=self._make_sslcontext(legacy_ssl_support=legacy_ssl_support),
                    source_address=self.source_address,
                ),
                HTTPCookieProcessor(cookiejar),
                DataHandler(),
                UnknownHandler(),
                HTTPDefaultErrorHandler(),
                HTTPErrorProcessor(),
                GuardedRedirectHandler(),
            ]
            for handler in handlers:
                opener.add_handler(handler)
            opener.addheaders = []
            return opener

        def _validate(self, request):
            self._check_url_scheme(request)
            if request.proxies:
                raise UnsupportedRequest("Proxies are not supported on the public channel")
            extensions = request.extensions.copy()
            self._check_extensions(extensions)
            if extensions:
                raise UnsupportedRequest(f"Unsupported extensions: {', '.join(extensions.keys())}")
            try:
                validate_url(request.url)
            except BlockedAddress:
                raise TransportError(BLOCKED) from None

        def _send(self, request):
            try:
                _url, origin, addresses = validate_url(request.url)
            except BlockedAddress:
                raise TransportError(BLOCKED) from None
            headers = self._get_headers(request)
            urllib_req = urllib.request.Request(
                url=request.url,
                data=request.data,
                headers=headers,
                method=request.method,
            )
            urllib_req._luma_pinned = (origin, addresses)
            opener = self._get_instance(
                proxies={},
                cookiejar=self._get_cookiejar(request),
                legacy_ssl_support=request.extensions.get("legacy_ssl"),
            )
            try:
                res = opener.open(urllib_req, timeout=self._calculate_timeout(request))
            except urllib.error.HTTPError as error:
                if isinstance(error.fp, (http.client.HTTPResponse, urllib.response.addinfourl)):
                    error._closer.close_called = True
                    raise HTTPError(UrllibResponseAdapter(error.fp),
                                    redirect_loop="redirect error" in str(error)) from error
                raise  # unexpected
            except urllib.error.URLError as error:
                cause = error.reason
                handle_response_read_exceptions(cause)
                raise TransportError(cause=cause) from error
            except (ValueError, OSError) as error:
                raise RequestError(cause=error) from error
            return UrllibResponseAdapter(res)

    return GuardedUrllibRH


def build_director(ydl):
    """Build a single-handler RequestDirector for one YoutubeDL instance."""
    from yt_dlp.networking.common import RequestDirector
    from yt_dlp.utils._utils import _YDLLogger

    logger = _YDLLogger(ydl)
    headers = ydl.params["http_headers"].copy()
    director = RequestDirector(logger=logger, verbose=ydl.params.get("debug_printtraffic"))
    director.add_handler(_make_handler()(
        logger=logger,
        headers=headers,
        cookiejar=ydl.cookiejar,
        proxies={},
        prefer_system_certs="no-certifi" in ydl.params["compat_opts"],
        verify=not ydl.params.get("nocheckcertificate"),
        verbose=ydl.params.get("debug_printtraffic"),
        source_address=ydl.params.get("source_address"),
        timeout=ydl.params.get("socket_timeout"),
        legacy_ssl_support=ydl.params.get("legacyserverconnect"),
        client_cert={
            "client_certificate": ydl.params.get("client_certificate"),
            "client_certificate_key": ydl.params.get("client_certificate_key"),
            "client_certificate_password": ydl.params.get("client_certificate_password"),
        },
    ))
    return director
