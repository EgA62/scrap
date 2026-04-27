from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from scrapeo.proxy.analyze import _normalize_url, iter_jsonl_entries


def _slug(s: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", s, flags=re.ASCII)[:60].strip("-")
    return s or "item"


def build_postman_collection_v21(
    *,
    file: Path,
    name: str = "scrapeo capture",
) -> dict[str, Any]:
    """Construye Postman Collection 2.1 desde JSONL scrapeo."""
    by_key: dict[str, dict[str, Any]] = {}

    for obj, _lineno in iter_jsonl_entries(file):
        if obj is None:
            continue
        req = obj.get("request")
        if not isinstance(req, dict):
            continue
        method = str(req.get("method") or "GET").upper()
        full_url = str(req.get("url") or "")
        if not full_url:
            continue
        norm = _normalize_url(full_url)
        key = f"{method} {norm}"
        if key in by_key:
            continue
        headers = req.get("headers")
        hdr_list: list[dict[str, str]] = []
        if isinstance(headers, dict):
            for hk, hv in headers.items():
                if hv is None:
                    continue
                lk = str(hk).lower()
                if lk in ("host", "content-length", "connection"):
                    continue
                hdr_list.append({"key": str(hk), "value": str(hv), "type": "text"})

        body_raw = req.get("body")
        body_obj: dict[str, Any] | None = None
        if isinstance(body_raw, str) and body_raw.strip():
            body_obj = {"mode": "raw", "raw": body_raw}

        item: dict[str, Any] = {
            "name": _slug(f"{method} {norm}")[:80],
            "request": {
                "method": method,
                "header": hdr_list,
                "url": full_url,
                "description": f"Normalized: {norm}",
            },
        }
        if body_obj:
            item["request"]["body"] = body_obj
        by_key[key] = item

    items = list(by_key.values())
    return {
        "info": {
            "_postman_id": str(uuid.uuid4()),
            "name": name,
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
            "description": f"Generated from {file.name} ({len(items)} unique requests).",
        },
        "item": items,
    }


def run_export_postman(*, file: Path, out: Path) -> None:
    if not file.is_file():
        raise SystemExit(f"No existe: {file}")
    coll = build_postman_collection_v21(file=file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(coll, indent=2, ensure_ascii=False), encoding="utf-8")
