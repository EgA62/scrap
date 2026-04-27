from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse, urlunparse

import yaml

from scrapeo.proxy.analyze import iter_jsonl_entries


def _normalize_url(url: str) -> str:
    try:
        p = urlparse(url)
        return urlunparse((p.scheme, p.netloc, p.path, "", "", ""))
    except Exception:
        return url


def _pagination_hints(urls: list[str]) -> list[dict[str, Any]]:
    """Heurística v0: parámetros de query repetidos en URLs del mismo path."""
    by_path: dict[str, list[str]] = defaultdict(list)
    for u in urls:
        try:
            p = urlparse(u)
            key = f"{p.scheme}://{p.netloc}{p.path}"
            by_path[key].append(u)
        except Exception:
            continue
    hints: list[dict[str, Any]] = []
    pag_keys = frozenset({"page", "offset", "cursor", "limit", "per_page", "start", "from"})
    for path_key, full_urls in by_path.items():
        if len(full_urls) < 2:
            continue
        key_counts: Counter[str] = Counter()
        for u in full_urls:
            try:
                q = parse_qs(urlparse(u).query)
                for k in q:
                    kl = k.lower()
                    if kl in pag_keys:
                        key_counts[kl] += 1
            except Exception:
                continue
        for k, c in key_counts.items():
            if c >= 2:
                hints.append(
                    {
                        "path": path_key,
                        "query_param": k,
                        "occurrences": c,
                        "note": "suspected_pagination (heuristic, verify manually)",
                    }
                )
    return hints


def run_generate_config(
    *,
    file: Path,
    out: Path,
    include_auth: bool,
) -> None:
    if not file.is_file():
        raise SystemExit(f"No existe el archivo: {file}")

    endpoints: dict[str, dict[str, Any]] = {}
    all_urls_by_norm: dict[str, list[str]] = defaultdict(list)
    global_auth = {"authorization_seen": False, "cookie_seen": False}

    for obj, _lineno in iter_jsonl_entries(file):
        if obj is None:
            continue
        req = obj.get("request")
        resp = obj.get("response")
        if not isinstance(req, dict):
            continue
        method = str(req.get("method") or "?")
        full_url = str(req.get("url") or "")
        norm = _normalize_url(full_url)
        ep_key = f"{method} {norm}"
        all_urls_by_norm[norm].append(full_url)

        if ep_key not in endpoints:
            endpoints[ep_key] = {
                "method": method,
                "url_template": norm,
                "sample_urls": [],
                "content_type_counts": Counter(),
                "flows": 0,
            }
        ep = endpoints[ep_key]
        ep["flows"] += 1
        if len(ep["sample_urls"]) < 5 and full_url not in ep["sample_urls"]:
            ep["sample_urls"].append(full_url)

        if isinstance(resp, dict):
            rh = resp.get("headers")
            if isinstance(rh, dict):
                for hk, hv in rh.items():
                    if str(hk).lower() == "content-type" and hv:
                        ep["content_type_counts"][str(hv).split(";")[0].strip()] += 1

        if include_auth:
            hdrs = req.get("headers")
            if isinstance(hdrs, dict):
                for hk, hv in hdrs.items():
                    lk = str(hk).lower()
                    if lk == "authorization" and hv:
                        global_auth["authorization_seen"] = True
                        ep.setdefault("auth", {})["authorization"] = True
                    if lk == "cookie" and hv:
                        global_auth["cookie_seen"] = True
                        ep.setdefault("auth", {})["cookie"] = True

    ep_list: list[dict[str, Any]] = []
    for _k, ep in sorted(endpoints.items(), key=lambda x: -x[1]["flows"]):
        row: dict[str, Any] = {
            "method": ep["method"],
            "url": ep["url_template"],
            "flows_observed": ep["flows"],
            "sample_urls": ep["sample_urls"],
            "response_content_types": dict(ep["content_type_counts"].most_common(10)),
        }
        if include_auth and "auth" in ep:
            row["auth_headers"] = {k: True for k in ep["auth"]}
        ep_list.append(row)

    doc: dict[str, Any] = {
        "scrapeo_config_version": 1,
        "source_jsonl": str(file.resolve()),
        "endpoints": ep_list,
        "suspected_pagination": _pagination_hints(
            [u for urls in all_urls_by_norm.values() for u in urls]
        ),
    }
    if include_auth:
        doc["auth_observed_globally"] = global_auth

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, default_flow_style=False),
        encoding="utf-8",
    )
