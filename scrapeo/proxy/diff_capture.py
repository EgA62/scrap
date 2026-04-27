from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich import box
from rich.console import Console
from rich.table import Table

from scrapeo.proxy.analyze import _normalize_url, iter_jsonl_entries


@dataclass
class FlowSummary:
    method: str
    norm_url: str
    full_url: str
    status: int | None
    size: int | None
    duration_ms: float | None


def _summarize_entry(obj: dict[str, Any]) -> FlowSummary | None:
    req = obj.get("request")
    if not isinstance(req, dict):
        return None
    method = str(req.get("method") or "?")
    full_url = str(req.get("url") or "")
    if not full_url:
        return None
    norm = _normalize_url(full_url)
    key_method = method.upper()
    resp = obj.get("response")
    status: int | None = None
    size: int | None = None
    if isinstance(resp, dict):
        try:
            status = int(resp.get("status") or 0) or None
        except (TypeError, ValueError):
            status = None
        try:
            size = int(resp.get("size") or 0)
        except (TypeError, ValueError):
            size = None
    timing = obj.get("timing")
    dur: float | None = None
    if isinstance(timing, dict):
        dm = timing.get("duration_ms")
        if isinstance(dm, (int, float)):
            dur = float(dm)
    return FlowSummary(
        method=key_method,
        norm_url=norm,
        full_url=full_url,
        status=status,
        size=size,
        duration_ms=dur,
    )


def _entry_key(s: FlowSummary) -> str:
    return f"{s.method} {s.norm_url}"


def _load_index(path: Path) -> dict[str, FlowSummary]:
    idx: dict[str, FlowSummary] = {}
    for obj, _lineno in iter_jsonl_entries(path):
        if obj is None:
            continue
        s = _summarize_entry(obj)
        if s is None:
            continue
        k = _entry_key(s)
        if k not in idx:
            idx[k] = s
    return idx


def run_diff_captures(
    *,
    file_a: Path,
    file_b: Path,
    json_out: Path | None = None,
    console: Console | None = None,
) -> dict[str, Any]:
    console = console or Console(stderr=False)
    if not file_a.is_file() or not file_b.is_file():
        raise SystemExit("Ambos argumentos deben ser archivos JSONL existentes.")

    a = _load_index(file_a)
    b = _load_index(file_b)
    keys_a = set(a)
    keys_b = set(b)
    only_a = sorted(keys_a - keys_b)
    only_b = sorted(keys_b - keys_a)
    common = sorted(keys_a & keys_b)

    changed: list[dict[str, Any]] = []
    for k in common:
        sa, sb = a[k], b[k]
        diffs: dict[str, tuple[Any, Any]] = {}
        if sa.status != sb.status:
            diffs["status"] = (sa.status, sb.status)
        if sa.size != sb.size:
            diffs["size"] = (sa.size, sb.size)
        if sa.duration_ms != sb.duration_ms and (
            sa.duration_ms is not None or sb.duration_ms is not None
        ):
            if sa.duration_ms is None:
                diffs["duration_ms"] = (sa.duration_ms, sb.duration_ms)
            elif sb.duration_ms is None:
                diffs["duration_ms"] = (sa.duration_ms, sb.duration_ms)
            elif abs(sa.duration_ms - sb.duration_ms) > 0.01:
                diffs["duration_ms"] = (sa.duration_ms, sb.duration_ms)
        if diffs:
            changed.append(
                {
                    "key": k,
                    "url_a": sa.full_url,
                    "url_b": sb.full_url,
                    "diffs": {dk: {"a": av, "b": bv} for dk, (av, bv) in diffs.items()},
                }
            )

    report: dict[str, Any] = {
        "file_a": str(file_a.resolve()),
        "file_b": str(file_b.resolve()),
        "count_a": len(a),
        "count_b": len(b),
        "only_in_a": len(only_a),
        "only_in_b": len(only_b),
        "changed": len(changed),
        "only_a_keys": only_a[:500],
        "only_b_keys": only_b[:500],
        "changed_detail": changed[:200],
    }

    t = Table(title="Diff de capturas (JSONL scrapeo)", box=box.ROUNDED)
    t.add_column("Métrica", style="cyan")
    t.add_column("Valor", style="white")
    t.add_row("Flujos únicos en A (METHOD+URL sin query)", str(len(a)))
    t.add_row("Flujos únicos en B", str(len(b)))
    t.add_row("Solo en A", str(len(only_a)))
    t.add_row("Solo en B", str(len(only_b)))
    t.add_row("En ambos con status/size/duración distinta", str(len(changed)))
    console.print(t)

    if only_a:
        ta = Table(title="Ejemplos solo en A (máx. 20)", box=box.SIMPLE)
        ta.add_column("Endpoint", overflow="fold")
        for k in only_a[:20]:
            ta.add_row(k)
        console.print(ta)
    if only_b:
        tb = Table(title="Ejemplos solo en B (máx. 20)", box=box.SIMPLE)
        tb.add_column("Endpoint", overflow="fold")
        for k in only_b[:20]:
            tb.add_row(k)
        console.print(tb)
    if changed:
        tc = Table(title="Cambios (máx. 15)", box=box.SIMPLE)
        tc.add_column("Endpoint", overflow="fold", max_width=50)
        tc.add_column("Cambios", overflow="fold")
        for row in changed[:15]:
            parts = [f"{k}: {v['a']} → {v['b']}" for k, v in row["diffs"].items()]
            tc.add_row(row["key"], "; ".join(parts))
        console.print(tc)

    if json_out:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        console.print(f"[green]JSON:[/green] {json_out.resolve()}")

    return report
