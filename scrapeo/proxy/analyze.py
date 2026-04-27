from __future__ import annotations

import json
import re
from collections import Counter
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse, urlunparse

from rich import box
from rich.console import Console
from rich.table import Table

JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")


def latency_percentiles_ms(durations: list[float]) -> dict[str, float]:
    """Percentiles lineales (p50/p95/p99) sobre una lista no vacía de ms."""
    if not durations:
        return {}
    s = sorted(durations)
    n = len(s)

    def pct(p: float) -> float:
        if n == 1:
            return float(s[0])
        k = (n - 1) * p / 100.0
        lo = int(k)
        hi = min(lo + 1, n - 1)
        w = k - lo
        return float(s[lo] * (1 - w) + s[hi] * w)

    return {"p50": pct(50), "p95": pct(95), "p99": pct(99)}


def _response_size_bucket(size: int) -> str:
    if size < 1024:
        return "< 1 KiB"
    if size < 10 * 1024:
        return "1 KiB – 10 KiB"
    if size < 100 * 1024:
        return "10 KiB – 100 KiB"
    if size < 1024 * 1024:
        return "100 KiB – 1 MiB"
    return "≥ 1 MiB"


SK_RE = re.compile(r"\bsk_(?:live|test)_[A-Za-z0-9]{8,}\b")
TOKEN_ASSIGN_RE = re.compile(r"(?:^|[?&])(?:access_)?token=([^&\s#]{6,})", re.IGNORECASE)


def iter_jsonl_entries(path: Path) -> Iterator[tuple[dict[str, Any] | None, int]]:
    with path.open(encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                yield None, lineno
                continue
            if not isinstance(obj, dict):
                yield None, lineno
                continue
            yield obj, lineno


def _normalize_url(url: str) -> str:
    try:
        p = urlparse(url)
        return urlunparse((p.scheme, p.netloc, p.path, "", "", ""))
    except Exception:
        return url


def _header_get(headers: dict[str, Any], name: str) -> str | None:
    if not isinstance(headers, dict):
        return None
    lower = name.lower()
    for k, v in headers.items():
        if str(k).lower() == lower and v is not None:
            return str(v)
    return None


def _content_type(resp: dict[str, Any]) -> str:
    h = resp.get("headers") if isinstance(resp, dict) else None
    if not isinstance(h, dict):
        return ""
    return (_header_get(h, "content-type") or "").lower()


def _req_content_type(req: dict[str, Any]) -> str:
    h = req.get("headers") if isinstance(req, dict) else None
    if not isinstance(h, dict):
        return ""
    return (_header_get(h, "content-type") or "").lower()


def is_graphql_like(entry: dict[str, Any]) -> bool:
    req = entry.get("request")
    if not isinstance(req, dict):
        return False
    url = str(req.get("url") or "")
    try:
        path = urlparse(url).path.lower()
    except Exception:
        path = ""
    if "graphql" in path:
        return True
    if "graphql" in _req_content_type(req):
        return True
    body = req.get("body")
    if not isinstance(body, str) or not body.strip():
        return False
    s = body.strip()
    if not (s.startswith("{") and "query" in s):
        return False
    try:
        j = json.loads(s)
    except json.JSONDecodeError:
        return False
    if not isinstance(j, dict):
        return False
    if "query" not in j:
        return False
    return "operationName" in j or "variables" in j


def is_rest_json_like(entry: dict[str, Any]) -> bool:
    if is_graphql_like(entry):
        return False
    resp = entry.get("response")
    if not isinstance(resp, dict):
        return False
    return "application/json" in _content_type(resp)


def truncate_secret(value: str, *, head: int = 20, tail: int = 6) -> str:
    v = value.strip()
    if len(v) <= head + tail + 3:
        return v
    return f"{v[:head]}…{v[-tail:]}"


SecretRow = tuple[str, str, str]


def collect_secrets(entry: dict[str, Any]) -> list[SecretRow]:
    req = entry.get("request")
    resp = entry.get("response")
    url = str(req.get("url") or "") if isinstance(req, dict) else ""
    out: list[SecretRow] = []

    def scan_headers(headers: Any) -> None:
        if not isinstance(headers, dict):
            return
        for raw_k, raw_v in headers.items():
            k = str(raw_k).lower()
            v = raw_v if raw_v is None else str(raw_v)
            if not v:
                continue
            if k == "authorization" and v.lower().startswith("bearer "):
                token = v[7:].strip()
                if token:
                    out.append(("Authorization Bearer", truncate_secret(token), url))
            if "api-key" in k or k.endswith("api-key"):
                out.append((f"Header {raw_k}", truncate_secret(v), url))
            if k == "set-cookie" and any(
                x in v.lower() for x in ("session=", "auth=", "jwt=", "token=")
            ):
                out.append(("Set-Cookie (session/auth-like)", truncate_secret(v, head=30, tail=8), url))

    if isinstance(req, dict):
        scan_headers(req.get("headers"))
        body = req.get("body")
        if isinstance(body, str):
            _scan_body_strings(body, url, out)
    if isinstance(resp, dict):
        scan_headers(resp.get("headers"))
        body = resp.get("body")
        if isinstance(body, str):
            _scan_body_strings(body, url, out)
    return out


def _scan_body_strings(body: str, url: str, out: list[SecretRow]) -> None:
    for m in JWT_RE.finditer(body):
        out.append(("JWT-like", truncate_secret(m.group(0)), url))
    for m in SK_RE.finditer(body):
        out.append(("Stripe-like key", truncate_secret(m.group(0)), url))
    for m in TOKEN_ASSIGN_RE.finditer(body):
        out.append(("token=…", truncate_secret(m.group(1)), url))


_STATUS_TEXT: dict[int, str] = {
    200: "OK",
    201: "Created",
    204: "No Content",
    301: "Moved Permanently",
    302: "Found",
    304: "Not Modified",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    500: "Internal Server Error",
    502: "Bad Gateway",
    503: "Service Unavailable",
}


def _har_headers(headers: Any) -> list[dict[str, str]]:
    if not isinstance(headers, dict):
        return []
    return [{"name": str(k), "value": str(v)} for k, v in headers.items()]


def entry_to_har_dict(entry: dict[str, Any]) -> dict[str, Any]:
    req = entry.get("request") if isinstance(entry.get("request"), dict) else {}
    resp = entry.get("response") if isinstance(entry.get("response"), dict) else {}
    timing = entry.get("timing") if isinstance(entry.get("timing"), dict) else {}
    ts = str(entry.get("timestamp") or "")
    dur = timing.get("duration_ms")
    try:
        t_ms = float(dur) if dur is not None else 0.0
    except (TypeError, ValueError):
        t_ms = 0.0

    method = str(req.get("method") or "GET")
    url = str(req.get("url") or "")
    req_headers = req.get("headers")
    req_body = req.get("body") if isinstance(req.get("body"), str) else None

    status = int(resp.get("status") or 0)
    resp_headers = resp.get("headers")
    resp_body = resp.get("body") if isinstance(resp.get("body"), str) else None
    size = int(resp.get("size") or 0)
    rh = resp_headers if isinstance(resp_headers, dict) else {}
    ct = _header_get(rh, "content-type") or "text/plain"

    request_obj: dict[str, Any] = {
        "method": method,
        "url": url,
        "httpVersion": "HTTP/1.1",
        "headers": _har_headers(req_headers),
        "queryString": [],
        "cookies": [],
        "headersSize": -1,
        "bodySize": len(req_body) if req_body else 0,
    }
    if req_body and method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
        mime = _req_content_type(req) or "text/plain"
        request_obj["postData"] = {"mimeType": mime, "text": req_body}

    response_obj: dict[str, Any] = {
        "status": status,
        "statusText": _STATUS_TEXT.get(status, ""),
        "httpVersion": "HTTP/1.1",
        "headers": _har_headers(resp_headers),
        "cookies": [],
        "content": {"size": size, "mimeType": ct, "text": resp_body or ""},
        "redirectURL": "",
        "headersSize": -1,
        "bodySize": size,
    }

    return {
        "startedDateTime": ts if ts else "",
        "time": t_ms,
        "request": request_obj,
        "response": response_obj,
        "cache": {},
        "timings": {
            "blocked": -1,
            "dns": -1,
            "connect": -1,
            "send": 0,
            "wait": t_ms,
            "receive": 0,
            "ssl": -1,
        },
    }


def _package_version() -> str:
    try:
        return version("scrapeo")
    except PackageNotFoundError:
        return "0.0.0"


def build_har_document(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "log": {
            "version": "1.2",
            "creator": {"name": "scrapeo", "version": _package_version()},
            "pages": [],
            "entries": [entry_to_har_dict(e) for e in entries],
        }
    }


def run_analyze(
    *,
    file: Path,
    stats: bool,
    extract_endpoints: bool,
    find_secrets: bool,
    export_har: Path | None,
    console: Console | None = None,
) -> None:
    console = console or Console(stderr=False)
    err_console = Console(stderr=True)

    if not file.is_file():
        err_console.print(f"[red]No existe el archivo:[/red] {file}")
        raise SystemExit(1)

    total = 0
    parse_errors = 0
    unique_keys: set[str] = set()
    endpoint_lines: set[str] = set()
    status_hist: Counter[int] = Counter()
    total_bytes = 0
    duration_sum = 0.0
    duration_n = 0
    duration_samples: list[float] = []
    size_bucket_hist: Counter[str] = Counter()
    graphql_n = 0
    rest_json_n = 0
    secret_rows: list[SecretRow] = []
    har_buffer: list[dict[str, Any]] = []

    for obj, lineno in iter_jsonl_entries(file):
        if obj is None:
            parse_errors += 1
            err_console.print(f"[yellow]Línea {lineno}: JSON inválido o no objeto, se omite.[/yellow]")
            continue

        total += 1
        req = obj.get("request")
        resp = obj.get("response")
        timing = obj.get("timing")

        if isinstance(req, dict):
            method = str(req.get("method") or "?")
            full_url = str(req.get("url") or "")
            unique_keys.add(f"{method} {_normalize_url(full_url)}")
            endpoint_lines.add(f"{method} {full_url}")

        if isinstance(resp, dict):
            try:
                st = int(resp.get("status") or 0)
            except (TypeError, ValueError):
                st = 0
            status_hist[st] += 1
            try:
                rsz = int(resp.get("size") or 0)
            except (TypeError, ValueError):
                rsz = 0
            total_bytes += rsz
            if rsz > 0:
                size_bucket_hist[_response_size_bucket(rsz)] += 1

        if isinstance(timing, dict):
            dm = timing.get("duration_ms")
            if isinstance(dm, (int, float)):
                fv = float(dm)
                duration_sum += fv
                duration_n += 1
                duration_samples.append(fv)

        if is_graphql_like(obj):
            graphql_n += 1
        elif is_rest_json_like(obj):
            rest_json_n += 1

        if find_secrets:
            secret_rows.extend(collect_secrets(obj))

        if export_har is not None:
            har_buffer.append(obj)

    if stats:
        t = Table(title="Estadísticas del tráfico (JSONL scrapeo)", box=box.ROUNDED)
        t.add_column("Métrica", style="cyan")
        t.add_column("Valor", style="white")
        t.add_row("Total de flujos (líneas válidas)", str(total))
        t.add_row("Líneas con error de parseo", str(parse_errors))
        t.add_row("Endpoints únicos (METHOD + URL sin query)", str(len(unique_keys)))
        t.add_row(
            "Bytes totales (response.size)",
            f"{total_bytes} ({total_bytes / (1024 * 1024):.2f} MiB)" if total_bytes else "0",
        )
        if duration_n:
            t.add_row("Tiempo medio de respuesta (ms)", f"{duration_sum / duration_n:.1f}")
        else:
            t.add_row("Tiempo medio de respuesta (ms)", "— (sin duration_ms)")
        t.add_row("Heurística GraphQL-like (flujos)", str(graphql_n))
        t.add_row("Heurística REST JSON (flujos)", str(rest_json_n))
        t.add_row("Nota", "Endpoints únicos agrupan por path sin querystring.")
        console.print(t)
        if len(duration_samples) >= 2:
            pct = latency_percentiles_ms(duration_samples)
            lat = Table(title="Latencia (duration_ms)", box=box.SIMPLE)
            lat.add_column("Percentil / extremo", style="cyan")
            lat.add_column("ms", justify="right")
            lat.add_row("mín", f"{min(duration_samples):.1f}")
            lat.add_row("p50", f"{pct.get('p50', 0):.1f}")
            lat.add_row("p95", f"{pct.get('p95', 0):.1f}")
            lat.add_row("p99", f"{pct.get('p99', 0):.1f}")
            lat.add_row("máx", f"{max(duration_samples):.1f}")
            console.print(lat)
        if size_bucket_hist:
            sz = Table(title="Tamaño de respuesta (response.size, buckets)", box=box.SIMPLE)
            sz.add_column("Rango", style="cyan")
            sz.add_column("Flujos", justify="right")
            order = [
                "< 1 KiB",
                "1 KiB – 10 KiB",
                "10 KiB – 100 KiB",
                "100 KiB – 1 MiB",
                "≥ 1 MiB",
            ]
            for label in order:
                c = size_bucket_hist.get(label, 0)
                if c:
                    sz.add_row(label, str(c))
            for label, c in size_bucket_hist.items():
                if label not in order:
                    sz.add_row(label, str(c))
            console.print(sz)
        if status_hist:
            st = Table(title="Códigos HTTP", box=box.SIMPLE)
            st.add_column("Status", style="magenta")
            st.add_column("Cantidad", justify="right")
            for code in sorted(status_hist.keys()):
                st.add_row(str(code), str(status_hist[code]))
            console.print(st)

    if extract_endpoints:
        for line in sorted(endpoint_lines):
            console.print(line)

    if find_secrets:
        seen: set[tuple[str, str, str]] = set()
        table = Table(title="Posibles secretos / credenciales", box=box.ROUNDED)
        table.add_column("Tipo", style="cyan")
        table.add_column("Valor (truncado)", style="yellow")
        table.add_column("URL", overflow="fold")
        for kind, trunc, surl in secret_rows:
            key = (kind, trunc, surl)
            if key in seen:
                continue
            seen.add(key)
            table.add_row(kind, trunc, surl or "—")
        if secret_rows:
            console.print(table)
        else:
            console.print("[dim]No se detectaron patrones de secretos en este archivo.[/dim]")

    if export_har is not None:
        doc = build_har_document(har_buffer)
        export_har.parent.mkdir(parents=True, exist_ok=True)
        export_har.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        err_console.print(f"[green]HAR escrito:[/green] {export_har} ({len(har_buffer)} entradas)")
