"""Fase 7: Auditoría y descubrimiento de sitios."""

from __future__ import annotations

import json
import re
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from rich.console import Console
from rich.panel import Panel

from scrapeo.http import ProxyPool, RobotsChecker, make_session

_STATIC_EXT = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico",
    ".css", ".woff", ".woff2", ".ttf", ".eot",
    ".mp4", ".mp3", ".pdf", ".zip",
}

_SKIP_PREFIXES = ("#", "javascript:", "mailto:", "tel:", "data:")


def _normalize(url: str) -> str:
    parsed = urlparse(url)
    path = re.sub(r"/+", "/", parsed.path)
    return parsed._replace(path=path).geturl().rstrip("/")


def _is_static(url: str) -> bool:
    return any(urlparse(url).path.lower().endswith(ext) for ext in _STATIC_EXT)


def _subdomain_key(url: str, base_netloc: str) -> str:
    netloc = urlparse(url).netloc
    return netloc if netloc else base_netloc


def _page_filename(url: str) -> str:
    path = urlparse(url).path.strip("/")
    if not path:
        return "inicio"
    segments = [s for s in path.split("/") if s]
    name = segments[-1]
    name = re.sub(r"\.(html?|php)$", "", name, flags=re.I)
    name = re.sub(r"[^\w\-]", "_", name)
    return name or "pagina"


def _extract_content(soup: BeautifulSoup, url: str, base_netloc: str) -> dict:
    meta: dict[str, str] = {}
    for tag in soup.find_all("meta"):
        name = tag.get("name") or tag.get("property") or tag.get("http-equiv")
        value = tag.get("content")
        if name and value:
            meta[name] = value

    headings = []
    for level in range(1, 7):
        for tag in soup.find_all(f"h{level}"):
            text = tag.get_text(strip=True)
            if text:
                headings.append({"level": level, "text": text})

    paragraphs = [
        p.get_text(strip=True)
        for p in soup.find_all("p")
        if len(p.get_text(strip=True)) > 10
    ]

    images = []
    for img in soup.find_all("img"):
        src = img.get("src", "")
        if src and not src.startswith("data:"):
            images.append({
                "src": urljoin(url, src) if not src.startswith("http") else src,
                "alt": img.get("alt", ""),
                "width": img.get("width"),
                "height": img.get("height"),
            })

    links_internal, links_external = [], []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        text = a.get_text(strip=True)
        if any(href.startswith(p) for p in _SKIP_PREFIXES):
            continue
        if href.startswith("http"):
            entry = {"url": href, "text": text}
            if urlparse(href).netloc.endswith(base_netloc):
                links_internal.append(entry)
            else:
                links_external.append(entry)
        elif href.startswith("/"):
            links_internal.append({"url": _normalize(urljoin(url, href)), "text": text})

    forms = []
    for form in soup.find_all("form"):
        fields = [
            {
                "tag": inp.name,
                "name": inp.get("name"),
                "type": inp.get("type", "text"),
                "placeholder": inp.get("placeholder"),
            }
            for inp in form.find_all(["input", "textarea", "select"])
        ]
        forms.append({
            "action": form.get("action", ""),
            "method": form.get("method", "get").upper(),
            "fields": fields,
        })

    scripts = [s["src"] for s in soup.find_all("script", src=True)]

    body = soup.find("body")
    text = " ".join(body.get_text(separator=" ", strip=True).split()) if body else ""

    return {
        "meta": meta,
        "headings": headings,
        "paragraphs": paragraphs,
        "images": images,
        "links_internal": links_internal,
        "links_external": links_external,
        "forms": forms,
        "scripts": scripts,
        "text": text,
    }


def _fetch_page(
    url: str,
    base_netloc: str,
    session,
    render: bool,
    timeout: int,
    robots: RobotsChecker | None = None,
    on_robots_skip: Any = None,
) -> dict:
    """Descarga y extrae una página. Usa Playwright si render=True o SPA detectado."""
    result: dict = {
        "url": url,
        "status": None,
        "title": None,
        "size": 0,
        "encoding": None,
        "rendered": False,
        "content": {},
        "_html": "",
        "crawl_links": [],
    }

    if robots is not None:
        ok, reason = robots.can_fetch(url)
        if not ok:
            if on_robots_skip:
                on_robots_skip(url, reason)
            result["error"] = reason
            result["robots_blocked"] = True
            return result

    try:
        resp = session.get(url, allow_redirects=True, timeout=timeout)
        result["status"] = resp.status_code
        result["size"] = len(resp.content)
        result["encoding"] = resp.encoding
        html = resp.text

        # Modo híbrido: si es SPA vacío y --render, usar Playwright
        if render:
            from scrapeo.browser import is_spa, render as pw_render
            if is_spa(html):
                html = pw_render(url, timeout=timeout)
                result["rendered"] = True
                result["size"] = len(html.encode())

        result["_html"] = html
        soup = BeautifulSoup(html, "html.parser")

        tag = soup.find("title")
        if tag:
            result["title"] = tag.get_text(strip=True)

        result["content"] = _extract_content(soup, url, base_netloc)

        crawl_links: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if any(href.startswith(p) for p in _SKIP_PREFIXES):
                continue
            if href.startswith("http"):
                if urlparse(href).netloc.endswith(base_netloc) and not _is_static(href):
                    crawl_links.add(_normalize(href))
            elif href.startswith("/"):
                abs_url = _normalize(urljoin(url, href))
                if not _is_static(abs_url):
                    crawl_links.add(abs_url)
        result["crawl_links"] = sorted(crawl_links)

    except Exception as e:
        result["error"] = str(e)

    return result


class SiteScanner:
    def __init__(self, url: str, timeout: int = 30) -> None:
        self.url = _normalize(url)
        self.timeout = timeout
        self.console = Console()

    def scan(
        self,
        check_tech: bool = False,
        check_security: bool = False,
        list_endpoints: bool = False,
        max_pages: int = 30,
        concurrency: int = 5,
        render: bool = False,
        tls_fingerprint: bool = False,
        rotate_ua: bool = False,
        proxy_pool_file: Optional[Path] = None,
        output: Optional[Path] = None,
        no_save: bool = False,
        respect_robots: bool = True,
        ignore_robots: bool = False,
        dry_run: bool = False,
        output_format: str = "json",
        dashboard_state: Optional[Path] = None,
    ) -> dict:
        base_netloc = urlparse(self.url).netloc
        domain_short = base_netloc.replace("www.", "")

        proxy_pool = ProxyPool.from_file(proxy_pool_file) if proxy_pool_file else None
        use_robots = respect_robots and not ignore_robots

        self.console.print(f"\n[bold blue]SCRAPEO SCAN → {self.url}[/bold blue]")
        if render:
            self.console.print("[dim]  modo render: híbrido (Playwright si SPA)[/dim]")
        if tls_fingerprint:
            self.console.print("[dim]  TLS fingerprint: curl_cffi[/dim]")
        if proxy_pool:
            self.console.print(f"[dim]  proxy pool: {len(proxy_pool)} proxies[/dim]")
        if use_robots:
            self.console.print("[dim]  robots.txt: respetado (usa --ignore-robots para omitir)[/dim]")
        self.console.print()

        def _make_session():
            proxy = proxy_pool.next() if proxy_pool else None
            return make_session(tls_fingerprint=tls_fingerprint, rotate_ua=rotate_ua, proxy=proxy)

        session = _make_session()
        robots: RobotsChecker | None = None
        robots_skipped: list[dict[str, str]] = []
        skip_lock = threading.Lock()

        def on_robots_skip(u: str, reason: str) -> None:
            with skip_lock:
                robots_skipped.append({"url": u, "reason": reason})

        if use_robots:
            robots = RobotsChecker(session)

        try:
            if use_robots and robots is not None:
                ok, reason = robots.can_fetch(self.url)
                if not ok:
                    on_robots_skip(self.url, reason)
                    self.console.print(f"[yellow]robots.txt bloquea la URL inicial: {reason}[/yellow]")
                    return {
                        "base_url": self.url,
                        "scanned_at": datetime.now().isoformat(timespec="seconds"),
                        "pages_visited": 0,
                        "tech": {},
                        "security": {},
                        "by_subdomain": {},
                        "robots_skipped": robots_skipped,
                    }
            root_resp = session.get(self.url, allow_redirects=True, timeout=self.timeout)
        except Exception as e:
            self.console.print(f"[red]Error conectando: {e}[/red]")
            return {}

        tech = self._detect_tech(root_resp) if check_tech else {}
        security = self._check_security(root_resp) if check_security else {}

        if dry_run:
            soup = BeautifulSoup(root_resp.content, "html.parser")
            links: set[str] = set()
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if any(href.startswith(p) for p in _SKIP_PREFIXES):
                    continue
                if href.startswith("http"):
                    if urlparse(href).netloc.endswith(base_netloc) and not _is_static(href):
                        links.add(_normalize(href))
                elif href.startswith("/"):
                    au = _normalize(urljoin(self.url, href))
                    if not _is_static(au):
                        links.add(au)
            preview = [self.url] + sorted(links)[: max(0, max_pages - 1)]
            self.console.print("[bold]Dry-run[/bold] (1 salto desde la raíz, sin GET adicionales):")
            for u in preview:
                self.console.print(f"  - {u}")
            return {
                "base_url": self.url,
                "scanned_at": datetime.now().isoformat(timespec="seconds"),
                "pages_visited": 0,
                "tech": tech,
                "security": security,
                "by_subdomain": {},
                "dry_run_urls": preview,
                "robots_skipped": robots_skipped,
            }

        visited: set[str] = set()
        queue: list[str] = [self.url]
        by_subdomain: dict[str, list[dict]] = defaultdict(list)

        def _write_dashboard() -> None:
            if not dashboard_state:
                return
            try:
                dashboard_state.parent.mkdir(parents=True, exist_ok=True)
                dashboard_state.write_text(
                    json.dumps(
                        {
                            "visited": len(visited),
                            "queued": len(queue),
                            "max_pages": max_pages,
                            "ts": datetime.now().isoformat(timespec="seconds"),
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass

        while queue and len(visited) < max_pages:
            # Tomar batch de URLs para procesar en paralelo
            batch = []
            while queue and len(batch) < concurrency and len(visited) + len(batch) < max_pages:
                url = queue.pop(0)
                norm = _normalize(url)
                if norm not in visited:
                    visited.add(norm)
                    batch.append(url)

            if not batch:
                break

            self.console.print(
                f"[dim]  procesando {len(batch)} páginas "
                f"[{len(visited)}/{max_pages}]...[/dim]"
            )

            with ThreadPoolExecutor(max_workers=len(batch)) as ex:
                futures = {
                    ex.submit(
                        _fetch_page,
                        url,
                        base_netloc,
                        _make_session() if rotate_ua or proxy_pool else session,
                        render,
                        self.timeout,
                        robots if use_robots else None,
                        on_robots_skip if use_robots else None,
                    ): url
                    for url in batch
                }
                for future in as_completed(futures):
                    page = future.result()
                    key = _subdomain_key(page["url"], base_netloc)
                    by_subdomain[key].append(page)
                    rendered_tag = " [cyan][rendered][/cyan]" if page.get("rendered") else ""
                    self.console.print(
                        f"[dim]    ✓ {page['url']}[/dim]{rendered_tag}"
                    )
                    for link in page.get("crawl_links", []):
                        if _normalize(link) not in visited and link not in queue:
                            queue.append(link)
            _write_dashboard()

        results = {
            "base_url": self.url,
            "scanned_at": datetime.now().isoformat(timespec="seconds"),
            "pages_visited": len(visited),
            "tech": tech,
            "security": security,
            "by_subdomain": {k: v for k, v in sorted(by_subdomain.items())},
            "robots_skipped": robots_skipped,
        }
        _write_dashboard()

        if not no_save:
            if output:
                outp = Path(output)
                if output_format.lower() == "parquet":
                    self._save_single_parquet(results, outp)
                else:
                    self._save_single(results, outp)
            else:
                folder = Path.cwd() / domain_short
                self._save_by_page(results, folder)

        self._print_report(results)
        return results

    def _save_single_parquet(self, results: dict, path: Path) -> None:
        from scrapeo.io_parquet import write_parquet_rows

        rows: list[dict] = []
        for subdomain, pages in results.get("by_subdomain", {}).items():
            for page in pages:
                rows.append(
                    {
                        "subdomain": subdomain,
                        "url": page.get("url"),
                        "status": page.get("status"),
                        "title": page.get("title"),
                        "size": page.get("size"),
                        "error": page.get("error"),
                        "robots_blocked": page.get("robots_blocked", False),
                    }
                )
        write_parquet_rows(rows, path)
        self.console.print(f"[green]✓ Parquet: {path}[/green]")

    def _save_single(self, results: dict, path: Path) -> None:
        clean = self._strip_internals(results)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
        self.console.print(f"[green]✓ Guardado: {path}[/green]")

    def _save_by_page(self, results: dict, folder: Path) -> None:
        meta = {k: v for k, v in results.items() if k != "by_subdomain"}

        for subdomain, pages in results["by_subdomain"].items():
            sub = folder / subdomain
            html_dir = sub / "html"
            sub.mkdir(parents=True, exist_ok=True)
            html_dir.mkdir(parents=True, exist_ok=True)

            index = {**meta, "subdomain": subdomain, "pages": []}

            for page in pages:
                filename = _page_filename(page["url"])
                html_raw = page.pop("_html", "")
                page.pop("crawl_links", None)

                json_path = sub / f"{filename}.json"
                if json_path.exists():
                    i = 2
                    while json_path.exists():
                        json_path = sub / f"{filename}_{i}.json"
                        i += 1
                    filename = json_path.stem

                page_data = {
                    "url": page["url"],
                    "status": page["status"],
                    "title": page["title"],
                    "size_bytes": page["size"],
                    "encoding": page.get("encoding"),
                    "rendered": page.get("rendered", False),
                    **page.get("content", {}),
                }
                json_path.write_text(
                    json.dumps(page_data, indent=2, ensure_ascii=False), encoding="utf-8"
                )

                if html_raw:
                    (html_dir / f"{filename}.html").write_text(html_raw, encoding="utf-8")

                index["pages"].append({
                    "file": f"{filename}.json",
                    "url": page["url"],
                    "title": page["title"],
                    "status": page["status"],
                })
                self.console.print(
                    f"[green]✓[/green] [bold]{filename}.json[/bold]  [dim]{page['url']}[/dim]"
                )

            (sub / "_index.json").write_text(
                json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8"
            )

        self.console.print(f"\n[dim]Carpeta: {folder.resolve()}[/dim]")

    def _strip_internals(self, results: dict) -> dict:
        import copy
        clean = copy.deepcopy(results)
        for pages in clean["by_subdomain"].values():
            for page in pages:
                page.pop("_html", None)
                page.pop("crawl_links", None)
        return clean

    def _detect_tech(self, resp) -> dict:
        tech = {}
        if "Server" in resp.headers:
            tech["server"] = resp.headers["Server"]
        text = resp.text[:3000]
        if "wp-content" in text or "wp-includes" in text:
            tech["cms"] = "WordPress"
        elif "Shopify" in text:
            tech["cms"] = "Shopify"
        elif "Django" in text:
            tech["framework"] = "Django"
        elif "Laravel" in text:
            tech["framework"] = "Laravel"
        elif "__next" in text or "_next/static" in text:
            tech["framework"] = "Next.js"
        elif "nuxt" in text.lower():
            tech["framework"] = "Nuxt.js"
        return tech

    def _check_security(self, resp) -> dict:
        h = resp.headers
        return {
            "cors": "Access-Control-Allow-Origin" in h,
            "csp": "Content-Security-Policy" in h,
            "x_frame_options": "X-Frame-Options" in h,
            "https": self.url.startswith("https://"),
            "hsts": "Strict-Transport-Security" in h,
        }

    def _print_report(self, results: dict) -> None:
        self.console.print(
            Panel(
                f"[bold]{results['base_url']}[/bold]  —  {results['pages_visited']} páginas",
                border_style="blue",
            )
        )
        if results.get("tech"):
            tech_str = "  ".join(f"{k}: [cyan]{v}[/cyan]" for k, v in results["tech"].items())
            self.console.print(f"[bold]🔧 Tech:[/bold] {tech_str}")
        if results.get("security"):
            flags = [
                f"[{'green' if v else 'red'}]{k}[/{'green' if v else 'red'}]"
                for k, v in results["security"].items()
            ]
            self.console.print(f"[bold]🚨 Seguridad:[/bold] {' · '.join(flags)}")

        if results.get("robots_skipped"):
            self.console.print(
                f"\n[bold yellow]robots.txt omitidas:[/bold yellow] {len(results['robots_skipped'])} URLs"
            )
            for row in results["robots_skipped"][:15]:
                self.console.print(f"  [dim]{row['url']}[/dim] — {row['reason']}")
            if len(results["robots_skipped"]) > 15:
                self.console.print(f"  [dim]… +{len(results['robots_skipped']) - 15} más[/dim]")

        for subdomain, pages in results["by_subdomain"].items():
            ok = sum(1 for p in pages if p.get("status") == 200)
            self.console.print(
                f"\n[bold yellow]◆ {subdomain}[/bold yellow]  [dim]{ok}/{len(pages)} OK[/dim]"
            )
            for page in pages:
                status = page.get("status")
                color = "green" if status == 200 else "red" if status and status >= 400 else "yellow"
                title = page.get("title") or "—"
                size_kb = (page.get("size") or 0) / 1024
                n_imgs = len(page.get("content", {}).get("images", []))
                n_links = len(page.get("content", {}).get("links_internal", []))
                rendered = " [cyan][JS][/cyan]" if page.get("rendered") else ""
                err = f"  [red]{page['error']}[/red]" if page.get("error") else ""
                self.console.print(
                    f"  [{color}]{status}[/{color}]  {page['url']}  "
                    f"[dim]{size_kb:.1f}KB · {n_links} links · {n_imgs} imgs · \"{title}\"[/dim]"
                    f"{rendered}{err}"
                )


def run_scan(
    url: str,
    check_tech: bool = False,
    check_security: bool = False,
    list_endpoints: bool = False,
    max_pages: int = 30,
    concurrency: int = 5,
    render: bool = False,
    tls_fingerprint: bool = False,
    rotate_ua: bool = False,
    proxy_pool_file: Optional[Path] = None,
    output: Optional[Path] = None,
    no_save: bool = False,
    respect_robots: bool = True,
    ignore_robots: bool = False,
    dry_run: bool = False,
    output_format: str = "json",
    dashboard_state: Optional[Path] = None,
) -> None:
    SiteScanner(url).scan(
        check_tech=check_tech,
        check_security=check_security,
        list_endpoints=list_endpoints,
        max_pages=max_pages,
        concurrency=concurrency,
        render=render,
        tls_fingerprint=tls_fingerprint,
        rotate_ua=rotate_ua,
        proxy_pool_file=proxy_pool_file,
        output=output,
        no_save=no_save,
        respect_robots=respect_robots,
        ignore_robots=ignore_robots,
        dry_run=dry_run,
        output_format=output_format,
        dashboard_state=dashboard_state,
    )
