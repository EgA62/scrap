from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse, urlunparse

import httpx

from scrapeo.proxy.analyze import iter_jsonl_entries


def _rewrite_base(url: str, base_url: str | None) -> str:
    if not base_url:
        return url
    try:
        p = urlparse(url)
        b = urlparse(base_url.rstrip("/"))
        if not b.scheme or not b.netloc:
            return url
        return urlunparse((b.scheme, b.netloc, p.path, p.params, p.query, p.fragment))
    except Exception:
        return url


def _headers_dict(h: Any) -> dict[str, str]:
    if not isinstance(h, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in h.items():
        if v is None:
            continue
        lk = str(k).lower()
        if lk in ("host", "content-length", "connection", "accept-encoding"):
            continue
        out[str(k)] = str(v)
    return out


def run_replay_jsonl(
    *,
    file: Path,
    base_url: str | None = None,
    filter_regex: str | None = None,
    only_method: str | None = None,
    max_requests: int | None = None,
    delay: float = 0.0,
    insecure: bool = False,
    dry_run: bool = False,
    on_result: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    """Re-ejecuta requests desde JSONL scrapeo vía httpx."""
    if not file.is_file():
        raise SystemExit(f"No existe: {file}")
    pat = re.compile(filter_regex) if filter_regex else None
    om = only_method.upper().strip() if only_method else None
    results: list[dict[str, Any]] = []
    n = 0

    client_kw: dict[str, Any] = {"timeout": 60.0, "follow_redirects": True}
    if insecure:
        client_kw["verify"] = False

    with httpx.Client(**client_kw) as client:
        for obj, lineno in iter_jsonl_entries(file):
            if obj is None:
                continue
            if max_requests is not None and n >= max_requests:
                break
            req = obj.get("request")
            if not isinstance(req, dict):
                continue
            method = str(req.get("method") or "GET").upper()
            url = str(req.get("url") or "")
            if not url:
                continue
            if om and method != om:
                continue
            url = _rewrite_base(url, base_url)
            if pat and not pat.search(url):
                continue

            headers = _headers_dict(req.get("headers"))
            body = req.get("body")
            content: str | bytes | None = None
            if isinstance(body, str) and body.strip() and method in ("POST", "PUT", "PATCH", "DELETE"):
                content = body

            n += 1
            rec: dict[str, Any] = {
                "lineno": lineno,
                "method": method,
                "url": url,
                "dry_run": dry_run,
            }
            if dry_run:
                rec["status"] = None
                rec["note"] = "dry-run"
                results.append(rec)
                if on_result:
                    on_result(rec)
                if delay:
                    time.sleep(delay)
                continue

            try:
                r = client.request(method, url, headers=headers, content=content)
                rec["status"] = r.status_code
                rec["bytes"] = len(r.content)
            except Exception as e:
                rec["error"] = str(e)
                rec["status"] = None
            results.append(rec)
            if on_result:
                on_result(rec)
            if delay:
                time.sleep(delay)

    return results
