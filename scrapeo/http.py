"""Sesión HTTP con TLS fingerprinting (curl_cffi), rotación de UA, pool de proxies y robots.txt."""
from __future__ import annotations

import random
import threading
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:122.0) Gecko/20100101 Firefox/122.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14.3; rv:122.0) Gecko/20100101 Firefox/122.0",
    "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:122.0) Gecko/20100101 Firefox/122.0",
]


class ProxyPool:
    """Pool de proxies con rotación round-robin."""

    def __init__(self, proxies: list[str]) -> None:
        if not proxies:
            raise ValueError("El proxy pool está vacío.")
        self._proxies = proxies
        self._idx = 0

    @classmethod
    def from_file(cls, path: Path) -> "ProxyPool":
        lines = [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        return cls(lines)

    def next(self) -> str:
        proxy = self._proxies[self._idx % len(self._proxies)]
        self._idx += 1
        return proxy

    def __len__(self) -> int:
        return len(self._proxies)


def make_session(
    tls_fingerprint: bool = False,
    rotate_ua: bool = False,
    proxy: Optional[str] = None,
):
    """
    Crea una sesión HTTP configurada.

    - tls_fingerprint=True: usa curl_cffi (imita TLS de Chrome real).
    - rotate_ua=True: User-Agent aleatorio por sesión.
    - proxy: URL del proxy (http://host:port).
    """
    ua = random.choice(_USER_AGENTS) if rotate_ua else _USER_AGENTS[0]

    if tls_fingerprint:
        try:
            import curl_cffi.requests as cffi  # type: ignore

            session = cffi.Session(impersonate="chrome120")
            session.headers.update({"User-Agent": ua})
            if proxy:
                session.proxies = {"http": proxy, "https": proxy}
            return session
        except ImportError:
            pass  # fallback silencioso a requests

    import requests

    session = requests.Session()
    session.headers["User-Agent"] = ua
    if proxy:
        session.proxies = {"http": proxy, "https": proxy}
    return session


class RobotsChecker:
    """Consulta robots.txt por host (cache thread-safe)."""

    def __init__(
        self,
        session,
        user_agent: Optional[str] = None,
        timeout: float = 10.0,
    ) -> None:
        self._session = session
        self._ua = user_agent or session.headers.get("User-Agent", "Mozilla/5.0 (compatible; scrapeo/1.0)")
        self._timeout = timeout
        self._cache: dict[str, RobotFileParser] = {}
        self._lock = threading.Lock()

    def _parser_for(self, url: str) -> RobotFileParser:
        parsed = urlparse(url)
        host_key = f"{parsed.scheme}://{parsed.netloc}"
        with self._lock:
            if host_key in self._cache:
                return self._cache[host_key]
        robots_url = f"{host_key}/robots.txt"
        rp = RobotFileParser()
        try:
            r = self._session.get(robots_url, timeout=self._timeout)
            if r.status_code == 200 and r.text:
                rp.parse(r.text.splitlines())
            else:
                rp.parse(["User-agent: *", "Allow: /"])
        except Exception:
            rp.parse(["User-agent: *", "Allow: /"])
        with self._lock:
            self._cache[host_key] = rp
        return rp

    def can_fetch(self, url: str) -> tuple[bool, str]:
        try:
            parsed = urlparse(url)
            if not parsed.scheme or not parsed.netloc:
                return True, "no_netloc"
            rp = self._parser_for(url)
            ok = rp.can_fetch(self._ua, url)
        except Exception as e:
            return True, f"error:{e}"
        if ok:
            return True, "allowed"
        return False, "disallowed_by_robots.txt"
