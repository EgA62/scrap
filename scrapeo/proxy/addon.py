from __future__ import annotations

import json
import re
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, TextIO

from mitmproxy import http
from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text


def _preview_body(raw: bytes | None, max_bytes: int) -> str | None:
    if not raw:
        return None
    chunk = raw[:max_bytes]
    text = chunk.decode("utf-8", errors="replace")
    if len(raw) > max_bytes:
        text += f"\n… truncated ({len(raw)} bytes total)"
    return text


def _headers_as_dict(headers: http.Headers) -> dict[str, str]:
    return dict(headers)


def _human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _headers_table(title: str, headers: dict[str, str], *, max_rows: int = 14) -> Table:
    t = Table(title=title, box=box.SIMPLE, show_header=True, header_style="bold", padding=(0, 1))
    t.add_column("Header", style="cyan", overflow="fold", max_width=28)
    t.add_column("Valor", overflow="fold", max_width=72)
    for i, (k, v) in enumerate(headers.items()):
        if i >= max_rows:
            t.add_row("…", f"(+{len(headers) - max_rows} más)")
            break
        disp = v if len(v) <= 200 else v[:200] + "…"
        t.add_row(k, disp)
    return t


def _verbose_flow_panel(
    *,
    method: str,
    url: str,
    status: int,
    duration_ms: float | None,
    req_headers: dict[str, str],
    resp_headers: dict[str, str],
    req_body_preview: str | None,
    resp_body_preview: str | None,
    resp_size: int,
) -> Panel:
    ms = f"{duration_ms:.0f} ms" if duration_ms is not None else "—"
    ct = resp_headers.get("content-type", "—")
    title = Text.assemble(
        ("← ", "green"),
        (str(status), "bold green" if status < 400 else "bold red"),
        ("  ", ""),
        (ms, "dim"),
        ("  ", ""),
        (_human_size(resp_size), "yellow"),
    )
    req_t = _headers_table("Request headers", req_headers)
    resp_t = _headers_table("Response headers", resp_headers)
    bits: list = [
        Text.assemble(("→ ", "cyan"), (method + " ", "bold"), (url, "white")),
        Text(""),
        req_t,
        Text(""),
        resp_t,
        Text.assemble(("Content-Type: ", "dim"), (ct, "")),
    ]
    if req_body_preview:
        bits.extend([Text(""), Text("Body (request)", style="bold dim"), Text(req_body_preview, style="dim")])
    if resp_body_preview:
        bits.extend([Text(""), Text("Body (response)", style="bold dim"), Text(resp_body_preview, style="dim")])
    return Panel(
        Group(*bits),
        title=title,
        border_style="blue",
        padding=(0, 1),
    )


class ScrapeoCapture:
    """Addon mitmproxy: verbose + append JSONL + buffer circular (REPL) con filtros en caliente."""

    def __init__(
        self,
        *,
        save_path: Path | None,
        filter_pattern: str | None,
        verbose: bool,
        max_body_bytes: int,
        ring_maxlen: int = 200,
    ) -> None:
        self._lock = threading.Lock()
        self._save_path = save_path
        self._filter_pattern = filter_pattern
        self._filter: re.Pattern[str] | None = re.compile(filter_pattern) if filter_pattern else None
        self._verbose = verbose
        self._max_body = max_body_bytes
        self._console = Console(stderr=True)
        self._skip: set[str] = set()
        self._fh: Optional[TextIO] = None
        self._recent: deque[dict[str, Any]] = deque(maxlen=ring_maxlen)
        self._flow_count = 0
        if self._save_path is not None:
            self._save_path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = self._save_path.open("a", encoding="utf-8")

    def done(self) -> None:
        with self._lock:
            if self._fh:
                self._fh.close()
                self._fh = None

    def set_filter_pattern(self, pattern: str | None) -> None:
        with self._lock:
            self._filter_pattern = pattern
            self._filter = re.compile(pattern) if pattern else None
            self._skip.clear()

    def set_verbose(self, verbose: bool) -> None:
        with self._lock:
            self._verbose = verbose

    def set_save_path(self, path: Path | None) -> None:
        with self._lock:
            if self._fh:
                self._fh.close()
                self._fh = None
            self._save_path = path
            if path is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                self._fh = path.open("a", encoding="utf-8")

    def snapshot_ring(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._recent)

    def flow_count(self) -> int:
        with self._lock:
            return self._flow_count

    def status_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "save_path": str(self._save_path) if self._save_path else None,
                "filter_pattern": self._filter_pattern,
                "verbose": self._verbose,
                "max_body": self._max_body,
                "flows_recorded": self._flow_count,
                "ring_len": len(self._recent),
            }

    def _passes_filter(self, url: str) -> bool:
        with self._lock:
            f = self._filter
        if f is None:
            return True
        return bool(f.search(url))

    def request(self, flow: http.HTTPFlow) -> None:
        url = flow.request.pretty_url
        if not self._passes_filter(url):
            self._skip.add(flow.id)
            return
        with self._lock:
            v = self._verbose
        if v:
            self._console.print(f"[dim]→[/dim] [cyan]{flow.request.method}[/cyan] {url}")

    def response(self, flow: http.HTTPFlow) -> None:
        if flow.id in self._skip:
            self._skip.discard(flow.id)
            return
        if flow.response is None:
            return

        url = flow.request.pretty_url
        req_raw = flow.request.raw_content
        resp_raw = flow.response.raw_content

        t0 = flow.request.timestamp_start
        t1 = flow.response.timestamp_end
        duration_ms: float | None
        if t0 is not None and t1 is not None:
            duration_ms = (t1 - t0) * 1000.0
        else:
            duration_ms = None

        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "request": {
                "method": flow.request.method,
                "url": url,
                "headers": _headers_as_dict(flow.request.headers),
                "body": _preview_body(req_raw, self._max_body),
            },
            "response": {
                "status": flow.response.status_code,
                "headers": _headers_as_dict(flow.response.headers),
                "body": _preview_body(resp_raw, self._max_body),
                "size": len(resp_raw) if resp_raw is not None else 0,
            },
            "timing": {"duration_ms": duration_ms},
        }

        with self._lock:
            self._flow_count += 1
            self._recent.append(
                {
                    "id": flow.id,
                    "method": flow.request.method,
                    "url": url,
                    "status": flow.response.status_code,
                    "duration_ms": duration_ms,
                    "resp_size": len(resp_raw) if resp_raw is not None else 0,
                }
            )
            v = self._verbose
            mb = self._max_body
            fh = self._fh

        if v:
            req_h = _headers_as_dict(flow.request.headers)
            resp_h = _headers_as_dict(flow.response.headers)
            panel = _verbose_flow_panel(
                method=flow.request.method,
                url=url,
                status=flow.response.status_code,
                duration_ms=duration_ms,
                req_headers=req_h,
                resp_headers=resp_h,
                req_body_preview=_preview_body(req_raw, mb),
                resp_body_preview=_preview_body(resp_raw, mb),
                resp_size=len(resp_raw) if resp_raw is not None else 0,
            )
            self._console.print(panel)

        if fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            fh.flush()
