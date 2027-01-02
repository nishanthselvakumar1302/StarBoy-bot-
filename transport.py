"""Bounded public publisher GETs. Authenticated calls never use this client."""

import ipaddress
import socket
import threading
import time
from collections import Counter, defaultdict
from urllib.parse import urljoin, urlsplit

import requests

_counts = Counter()
_lock = threading.Lock()
_hosts = defaultdict(lambda: threading.BoundedSemaphore(3))
_local = threading.local()


def count(reason):
    with _lock:
        _counts[reason] += 1


def snapshot():
    with _lock:
        return dict(_counts)


def check_url(url):
    target = urlsplit(url)
    host = target.hostname
    if (
        target.scheme not in ("http", "https")
        or not host
        or target.username is not None
        or target.port not in (None, 80, 443)
        or "." not in host
        or host.rstrip(".").endswith((".local", ".internal", ".localhost"))
    ):
        raise ValueError("Invalid publisher address")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(host, 443)]
        except socket.gaierror:
            # Some managed environments resolve names exclusively at the proxy.
            if not requests.utils.select_proxy(url, requests.utils.get_environ_proxies(url)):
                raise
            addresses = []
    if any(not a.is_global or a.is_multicast for a in addresses):
        raise ValueError("Non-public destination")
    return host


def get(url, *, headers, timeout, limit=6_000_000):
    if not hasattr(_local, "session"):
        _local.session = requests.Session()
    for _ in range(5):
        host = check_url(url)
        for attempt in range(2):
            try:
                with (
                    _hosts[host],
                    _local.session.get(
                        url,
                        headers=headers,
                        stream=True,
                        allow_redirects=False,
                        timeout=(4, min(timeout, 10)),
                    ) as response,
                ):
                    status = response.status_code
                    if response.is_redirect:
                        url = urljoin(url, response.headers["Location"])
                        break
                    if status != 200:
                        count("http_" + str(status))
                        if status not in (502, 503, 504) or attempt:
                            return response
                    else:
                        buf = bytearray()
                        for chunk in response.iter_content(65536):
                            if len(buf) + len(chunk) > limit:
                                count("oversize")
                                raise ValueError("Response too large")
                            buf.extend(chunk)
                        response._content = bytes(buf)
                        return response
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError):
                count("connection_error")
                if attempt:
                    raise
            time.sleep(0.5)
    raise ValueError("Too many redirects")
