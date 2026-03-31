import os
import socket
import httpx
from urllib.parse import urlparse


def normalize_proxy(raw: str):
    value = raw.strip().strip('"').strip("'")
    if not value:
        return None
    if value.startswith("socks://"):
        return "socks5://" + value[len("socks://") :]
    if "://" in value:
        return value
    return f"socks5://{value}"


def probe_proxy(url: str):
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    if port is None:
        return False, "missing port"

    try:
        with socket.create_connection((host, port), timeout=2):
            pass
    except OSError as exc:
        return False, f"port unreachable: {exc}"

    try:
        with httpx.Client(
            proxy=url,
            trust_env=False,
            timeout=httpx.Timeout(connect=8, read=8, write=8, pool=8),
            follow_redirects=True,
        ) as client:
            response = client.get("https://api.telegram.org")
        return True, f"telegram reachable: HTTP {response.status_code}"
    except Exception as exc:
        return False, f"telegram probe failed: {type(exc).__name__}: {exc}"


def probe_direct_network():
    try:
        with httpx.Client(
            trust_env=False,
            timeout=httpx.Timeout(connect=8, read=8, write=8, pool=8),
            follow_redirects=True,
        ) as client:
            response = client.get("https://api.telegram.org")
        return True, f"telegram reachable directly: HTTP {response.status_code}"
    except Exception as exc:
        return False, f"direct probe failed: {type(exc).__name__}: {exc}"


class ProxyManager:
    def __init__(self, override_url=None):
        self.override_url = override_url

    def iter_proxy_candidates(self):
        if self.override_url:
            proxy = normalize_proxy(self.override_url)
            if proxy:
                yield proxy, "manual/env:TG_PROXY"
                return

        seen = set()
        env_keys = ["ALL_PROXY", "all_proxy", "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"]
        for key in env_keys:
            raw = os.getenv(key)
            if not raw:
                continue
            proxy = normalize_proxy(raw)
            if proxy and proxy not in seen:
                seen.add(proxy)
                yield proxy, f"env:{key}"

        common_ports = [7897, 7891, 7890, 10808, 1080]
        for port in common_ports:
            for scheme in ("socks5", "http"):
                proxy = f"{scheme}://127.0.0.1:{port}"
                if proxy in seen:
                    continue
                seen.add(proxy)
                yield proxy, f"auto:{scheme}:127.0.0.1:{port}"

    def pick_proxy(self):
        diagnostics = []
        for proxy, source in self.iter_proxy_candidates():
            ok, detail = probe_proxy(proxy)
            diagnostics.append((proxy, source, ok, detail))
            if ok:
                return proxy, source, diagnostics
        return None, None, diagnostics
