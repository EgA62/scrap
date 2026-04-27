from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from scrapeo.extract import DataExtractor


def _snapshot_hash(data: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def run_watch(
    *,
    url: str,
    selector: str,
    fields: dict[str, str],
    selector_type: str = "css",
    interval: float = 60.0,
    notify: Optional[str] = None,
    max_runs: Optional[int] = None,
    tls_fingerprint: bool = False,
    rotate_ua: bool = False,
    proxy: Optional[str] = None,
) -> None:
    key = hashlib.sha256(f"{url}|{selector}|{json.dumps(fields, sort_keys=True)}".encode()).hexdigest()[:20]
    state_dir = Path.home() / ".scrapeo" / "watch" / key
    state_dir.mkdir(parents=True, exist_ok=True)
    snap_path = state_dir / "snapshot.json"
    prev_hash: str | None = None
    if snap_path.is_file():
        try:
            prev = json.loads(snap_path.read_text(encoding="utf-8"))
            prev_hash = prev.get("hash")
        except json.JSONDecodeError:
            pass

    runs = 0
    console = DataExtractor(url, timeout=30).console
    console.print(f"[bold]watch[/bold] → {url}  (estado: {state_dir})")

    while True:
        runs += 1
        ex = DataExtractor(url)
        data = ex.extract(
            selector=selector,
            fields=fields,
            selector_type=selector_type,
            structured_data=False,
            output=None,
            output_format="json",
            auth_token=None,
            tls_fingerprint=tls_fingerprint,
            rotate_ua=rotate_ua,
            proxy=proxy,
            limit=None,
        )
        h = _snapshot_hash(data)
        if prev_hash is not None and h != prev_hash:
            console.print("[yellow]Cambio detectado[/yellow]")
            payload = {
                "changed": True,
                "url": url,
                "previous_hash": prev_hash,
                "current_hash": h,
                "items_preview": data[:5],
            }
            if notify:
                try:
                    httpx.post(notify, json=payload, timeout=30.0)
                    console.print(f"[green]Notificación enviada a {notify}[/green]")
                except Exception as e:
                    console.print(f"[red]notify error: {e}[/red]")
        elif prev_hash is None:
            console.print("[dim]Primera captura (baseline)[/dim]")

        snap_path.write_text(
            json.dumps({"hash": h, "data": data, "ts": time.time()}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        prev_hash = h

        if max_runs is not None and runs >= max_runs:
            break
        time.sleep(interval)
