"""Fase 9: Crawling masivo con extracción, concurrencia y reanudación."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn

from scrapeo.checkpoint import Checkpoint
from scrapeo.http import ProxyPool, RobotsChecker, make_session


def _extract_item(
    elem: Any,
    fields: dict[str, str],
    page_url: str,
    page_num: int,
) -> dict:
    item: dict[str, Any] = {"_page": page_num, "_url": page_url}
    for field_name, field_selector in fields.items():
        try:
            # Fallback chain: precio:.price|.alt-price|[data-price]
            value = None
            for part in field_selector.split("|"):
                part = part.strip()
                attr = None
                if "@" in part:
                    sel, attr = part.rsplit("@", 1)
                else:
                    sel = part
                found = elem.select_one(sel) if sel else elem
                if found:
                    value = found.get(attr) if attr else found.get_text(strip=True)
                    break
            item[field_name] = value
        except Exception:
            item[field_name] = None
    return item


def _fetch_and_extract(
    url: str,
    selector: str,
    fields: dict[str, str],
    page_num: int,
    session,
    timeout: int,
) -> tuple[list[dict], str | None]:
    """
    Descarga url, extrae items y devuelve (items, next_page_url_or_None).
    Usado por el ThreadPoolExecutor en modo concurrente.
    """
    try:
        resp = session.get(url, allow_redirects=True, timeout=timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.content, "html.parser")
        elements = soup.select(selector) if selector else []
        items = [_extract_item(el, fields, url, page_num) for el in elements]
        return items, None  # next URL lo maneja el caller con pagination_selector
    except Exception as e:
        return [], None


class SiteCrawler:
    def __init__(self, base_url: str, timeout: int = 30, delay: float = 0.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.delay = delay
        self.console = Console()

    def crawl(
        self,
        selector: str,
        fields: dict[str, str],
        pagination_selector: Optional[str] = None,
        max_pages: Optional[int] = None,
        max_items: Optional[int] = None,
        concurrency: int = 1,
        tls_fingerprint: bool = False,
        rotate_ua: bool = False,
        proxy_pool_file: Optional[Path] = None,
        checkpoint_file: Optional[Path] = None,
        resume: bool = False,
        auth_token: Optional[str] = None,
        output: Optional[Path] = None,
        respect_robots: bool = True,
        ignore_robots: bool = False,
        dry_run: bool = False,
        strict_selectors: bool = False,
        output_format: str = "jsonl",
        dashboard_state: Optional[Path] = None,
    ) -> list[dict[str, Any]]:
        proxy_pool = ProxyPool.from_file(proxy_pool_file) if proxy_pool_file else None
        use_robots = respect_robots and not ignore_robots

        def _session():
            proxy = proxy_pool.next() if proxy_pool else None
            s = make_session(tls_fingerprint=tls_fingerprint, rotate_ua=rotate_ua, proxy=proxy)
            if auth_token:
                s.headers["Authorization"] = f"Bearer {auth_token}"
            return s

        # Checkpoint / resume
        ckpt: Optional[Checkpoint] = None
        all_items: list[dict] = []
        start_url = self.base_url
        page_count = 0

        robots: RobotsChecker | None = None
        robots_skipped: list[dict[str, str]] = []
        skip_lock = threading.Lock()
        main_session = _session()
        if use_robots:
            robots = RobotsChecker(main_session)

        def on_skip(u: str, reason: str) -> None:
            with skip_lock:
                robots_skipped.append({"url": u, "reason": reason})

        def _dash_write(pages: int, items: int, cur: str | None) -> None:
            if not dashboard_state:
                return
            try:
                dashboard_state.parent.mkdir(parents=True, exist_ok=True)
                dashboard_state.write_text(
                    json.dumps(
                        {
                            "pages": pages,
                            "items": items,
                            "current_url": cur,
                            "robots_skipped": len(robots_skipped),
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass

        if checkpoint_file:
            ckpt = Checkpoint(checkpoint_file)
            if resume and ckpt.count_visited() > 0:
                all_items = ckpt.get_items()
                page_count = ckpt.count_visited()
                queued = ckpt.restore_queue()
                start_url = queued[0] if queued else None  # type: ignore
                self.console.print(
                    f"[yellow]↩ Reanudando desde checkpoint: "
                    f"{page_count} páginas, {len(all_items)} items ya extraídos[/yellow]"
                )
                if not start_url:
                    self.console.print("[green]Crawl ya completado según checkpoint.[/green]")
                    return all_items

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            console=self.console,
        ) as progress:
            task = progress.add_task("[cyan]Crawling...", total=max_pages or 100)

            # Modo paginación lineal (concurrency=1 o pagination_selector)
            if pagination_selector or concurrency == 1:
                url: str | None = start_url
                session = main_session
                first_page_done = False

                while url and (max_pages is None or page_count < max_pages):
                    if ckpt and ckpt.is_visited(url):
                        # Saltar URL ya visitada
                        url = None
                        break

                    page_count += 1
                    if self.delay:
                        time.sleep(self.delay)

                    try:
                        if use_robots and robots is not None:
                            ok, reason = robots.can_fetch(url)
                            if not ok:
                                on_skip(url, reason)
                                self.console.print(f"[yellow]robots: omitido {url} ({reason})[/yellow]")
                                url = None
                                break

                        if dry_run:
                            self.console.print(f"[cyan][dry-run][/cyan] {url}")
                        resp = session.get(url, allow_redirects=True, timeout=self.timeout)
                        resp.raise_for_status()
                        soup = BeautifulSoup(resp.content, "html.parser")
                        elements = soup.select(selector) if selector else []

                        if strict_selectors and selector and not first_page_done:
                            first_page_done = True
                            if not elements:
                                raise SystemExit(
                                    f"strict-selectors: el selector {selector!r} no coincide en la primera página ({url})"
                                )

                        if not dry_run:
                            for el in elements:
                                if max_items and len(all_items) >= max_items:
                                    break
                                item = _extract_item(el, fields, url, page_count)
                                all_items.append(item)
                                if ckpt:
                                    ckpt.save_item(item)

                        if ckpt:
                            ckpt.mark_visited(url, resp.status_code)

                        progress.update(task, advance=1)
                        _dash_write(page_count, len(all_items), url)

                        # Siguiente página
                        next_url = None
                        if pagination_selector:
                            sel = pagination_selector
                            attr = None
                            if "@" in sel:
                                sel, attr = sel.rsplit("@", 1)
                            nxt = soup.select_one(sel)
                            if nxt:
                                next_url = nxt.get(attr or "href")
                                if next_url:
                                    next_url = urljoin(url, next_url)
                                    if ckpt:
                                        ckpt.enqueue(next_url)

                        url = next_url

                        if max_items and len(all_items) >= max_items:
                            break

                    except Exception as e:
                        self.console.print(f"[red]Error en {url}: {e}[/red]")
                        break

            else:
                # Modo concurrente sin paginación — crawl BFS de una lista de URLs
                visited: set[str] = set()
                if ckpt:
                    visited = {r[0] for r in ckpt._conn.execute("SELECT url FROM visited")}

                queue = [start_url]

                while queue and (max_pages is None or page_count < max_pages):
                    batch = []
                    while queue and len(batch) < concurrency:
                        u = queue.pop(0)
                        if u not in visited:
                            visited.add(u)
                            batch.append(u)

                    if not batch:
                        break

                    with ThreadPoolExecutor(max_workers=len(batch)) as ex:
                        futs = {
                            ex.submit(
                                _fetch_and_extract,
                                u, selector, fields, page_count + i + 1,
                                _session(), self.timeout,
                            ): u
                            for i, u in enumerate(batch)
                        }
                        for fut in as_completed(futs):
                            items, _ = fut.result()
                            for item in items:
                                if max_items and len(all_items) >= max_items:
                                    break
                                all_items.append(item)
                                if ckpt:
                                    ckpt.save_item(item)
                            page_count += 1
                            progress.update(task, advance=1)

                    if max_items and len(all_items) >= max_items:
                        break

        if ckpt:
            ckpt.close()

        # Guardar output
        if output:
            if output_format.lower() == "parquet":
                from scrapeo.io_parquet import write_parquet_rows

                write_parquet_rows(all_items, output)
                self.console.print(f"[green]✓ Parquet: {output}[/green]")
            else:
                self._save_jsonl(all_items, output)

        if robots_skipped:
            self.console.print(f"[yellow]robots omitidos: {len(robots_skipped)}[/yellow]")

        self._print_stats(page_count, len(all_items))
        return all_items

    def _save_jsonl(self, items: list[dict], path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            for item in items:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
        self.console.print(f"[green]✓ Guardado: {path} ({len(items)} items)[/green]")

    def _print_stats(self, pages: int, items: int) -> None:
        self.console.print(
            f"\n[bold]📊 Crawl completo[/bold]  "
            f"páginas: [cyan]{pages}[/cyan]  items: [cyan]{items}[/cyan]"
        )


def run_crawl(
    url: str,
    selector: str,
    fields: dict[str, str],
    pagination_selector: Optional[str] = None,
    max_pages: Optional[int] = None,
    max_items: Optional[int] = None,
    delay: float = 0.0,
    concurrency: int = 1,
    tls_fingerprint: bool = False,
    rotate_ua: bool = False,
    proxy_pool_file: Optional[Path] = None,
    checkpoint_file: Optional[Path] = None,
    resume: bool = False,
    auth_token: Optional[str] = None,
    output: Optional[Path] = None,
    respect_robots: bool = True,
    ignore_robots: bool = False,
    dry_run: bool = False,
    strict_selectors: bool = False,
    output_format: str = "jsonl",
    dashboard_state: Optional[Path] = None,
    preset: Optional[str] = None,
) -> None:
    if preset:
        from scrapeo.presets import apply_preset

        pconf = apply_preset(preset)
        if not selector:
            selector = pconf["selector"]
        if not fields:
            fd: dict[str, str] = {}
            for pair in pconf["fields"].split(","):
                if ":" in pair:
                    n, s = pair.strip().split(":", 1)
                    fd[n.strip()] = s.strip()
            fields = fd
    SiteCrawler(url, delay=delay).crawl(
        selector=selector,
        fields=fields,
        pagination_selector=pagination_selector,
        max_pages=max_pages,
        max_items=max_items,
        concurrency=concurrency,
        tls_fingerprint=tls_fingerprint,
        rotate_ua=rotate_ua,
        proxy_pool_file=proxy_pool_file,
        checkpoint_file=checkpoint_file,
        resume=resume,
        auth_token=auth_token,
        output=output,
        respect_robots=respect_robots,
        ignore_robots=ignore_robots,
        dry_run=dry_run,
        strict_selectors=strict_selectors,
        output_format=output_format,
        dashboard_state=dashboard_state,
    )
