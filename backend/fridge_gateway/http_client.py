"""GET-only HTTP client.

This is the only way the gateway talks HTTP to upstream systems. It exposes no method other
than GET, bypasses system proxies (campus addresses must be reached directly), refuses
redirects and caps response size.
"""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MAX_BYTES = 16 * 1024 * 1024


class UpstreamError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise UpstreamError("redirect refused (%s)" % code, code)


def check_url(url):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("URL must be http(s)://host[:port][/path]")
    if parts.username or parts.password:
        raise ValueError("URL must not contain credentials")
    return url


class GetClient:
    def __init__(self, user_agent="fridge-gateway/0.1 (read-only)"):
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())
        self._ua = user_agent

    def get(self, url, params=None, timeout=8.0, max_bytes=MAX_BYTES):
        """Return (status, content_type, body_bytes, elapsed_ms). Raises UpstreamError."""
        check_url(url)
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params)
        request = Request(url, method="GET", headers={"Accept": "application/json", "User-Agent": self._ua,
                                                       "Cache-Control": "no-cache"})
        assert request.get_method() == "GET"
        started = time.perf_counter()
        try:
            with self._opener.open(request, timeout=timeout) as response:
                body = response.read(max_bytes + 1)
                status = response.status
                ctype = response.headers.get_content_type()
        except HTTPError as exc:
            raise UpstreamError("HTTP %s" % exc.code, exc.code) from None
        except (URLError, OSError, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            raise UpstreamError("unreachable: %s" % reason) from None
        if len(body) > max_bytes:
            raise UpstreamError("response too large")
        return status, ctype, body, round((time.perf_counter() - started) * 1000, 1)

    def get_json(self, url, params=None, timeout=8.0, max_bytes=MAX_BYTES):
        status, _, body, elapsed = self.get(url, params, timeout, max_bytes)
        try:
            return json.loads(body), elapsed
        except ValueError:
            raise UpstreamError("invalid JSON", status) from None
