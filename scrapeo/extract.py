"""Fase 8: Extracción de datos puntuales."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from bs4 import BeautifulSoup
from rich.console import Console

from scrapeo.http import make_session


def _resolve_field(elem: Any, selector: str, selector_type: str) -> str | None:
    """
    Extrae un valor de `elem` usando selector CSS o XPath con fallback chains.

    Sintaxis de selector:
      - CSS:   h2.title          → get_text()
      - CSS:   a@href            → atributo href
      - CSS:   .price|.alt-price → fallback chain (prueba en orden)
      - XPath: //h2/text()       → primer resultado

    Para XPath se requiere lxml.
    """
    if selector_type == "xpath":
        try:
            from lxml import etree  # type: ignore

            # Convertir BeautifulSoup elem a lxml si es necesario
            tree = etree.fromstring(str(elem), parser=etree.HTMLParser())
            results = tree.xpath(selector)
            if results:
                return str(results[0]).strip() if not hasattr(results[0], "text") else results[0].text.strip()
        except ImportError:
            raise RuntimeError("XPath requiere lxml: pip install lxml")
        return None

    # CSS con fallback chain
    for part in selector.split("|"):
        part = part.strip()
        attr = None
        if "@" in part:
            parts = part.rsplit("@", 1)
            part, attr = parts[0], parts[1]

        try:
            found = elem.select_one(part) if part else elem
            if found:
                if attr:
                    return found.get(attr)
                return found.get_text(strip=True)
        except Exception:
            continue

    return None


def _extract_structured(html: str, url: str) -> dict:
    """Extrae JSON-LD, microdata y OpenGraph usando extruct."""
    try:
        import extruct  # type: ignore

        data = extruct.extract(html, base_url=url, uniform=True, syntaxes=["json-ld", "microdata", "opengraph"])
        return {k: v for k, v in data.items() if v}
    except ImportError:
        return {}


class DataExtractor:
    def __init__(self, url: str, timeout: int = 30) -> None:
        self.url = url
        self.timeout = timeout
        self.console = Console()

    def extract(
        self,
        selector: str,
        fields: dict[str, str],
        selector_type: str = "css",
        structured_data: bool = False,
        output: Optional[Path] = None,
        output_format: str = "json",
        auth_token: Optional[str] = None,
        tls_fingerprint: bool = False,
        rotate_ua: bool = False,
        proxy: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        headers = {}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"

        session = make_session(tls_fingerprint=tls_fingerprint, rotate_ua=rotate_ua, proxy=proxy)

        try:
            resp = session.get(self.url, headers=headers, timeout=self.timeout)
            resp.raise_for_status()
        except Exception as e:
            self.console.print(f"[red]Error: {e}[/red]")
            return []

        html = resp.text
        soup = BeautifulSoup(resp.content, "html.parser")

        results: list[dict] = []

        # Datos estructurados (JSON-LD / microdata / OG)
        if structured_data:
            structured = _extract_structured(html, self.url)
            if structured:
                self.console.print(f"[green]✓ Datos estructurados encontrados:[/green]")
                for fmt, items in structured.items():
                    self.console.print(f"  [dim]{fmt}: {len(items)} entradas[/dim]")
                results.append({"_structured": structured})

        # Selectores CSS / XPath
        if selector:
            if selector_type == "xpath":
                try:
                    from lxml import etree  # type: ignore

                    tree = etree.fromstring(html.encode(), parser=etree.HTMLParser())
                    elements = tree.xpath(selector)
                    # Envolver en objetos compatibles
                    elements_bs = []
                    for el in elements:
                        html_str = etree.tostring(el, encoding="unicode", method="html")
                        elements_bs.append(BeautifulSoup(html_str, "html.parser"))
                    elements = elements_bs
                except ImportError:
                    self.console.print("[red]XPath requiere lxml: pip install lxml[/red]")
                    return []
            else:
                elements = soup.select(selector)

            self.console.print(f"[green]✓ {len(elements)} elementos encontrados[/green]")

            for i, elem in enumerate(elements):
                if limit and i >= limit:
                    break
                item: dict[str, Any] = {}
                for field_name, field_selector in fields.items():
                    item[field_name] = _resolve_field(elem, field_selector, selector_type)
                results.append(item)

        if output:
            self._save(results, output, output_format)

        self._print_preview(results)
        return results

    def _save(self, results: list, path: Path, fmt: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "json":
            path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        elif fmt == "csv":
            import csv

            if not results:
                return
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=results[0].keys())
                writer.writeheader()
                writer.writerows(results)
        self.console.print(f"[green]✓ Guardado: {path}[/green]")

    def _print_preview(self, results: list, limit: int = 5) -> None:
        if not results:
            self.console.print("[yellow]Sin resultados[/yellow]")
            return
        self.console.print("\n[bold]Preview:[/bold]")
        for i, item in enumerate(results[:limit]):
            self.console.print(f"\n[dim]{i + 1}.[/dim]")
            for k, v in item.items():
                if k == "_structured":
                    self.console.print(f"  _structured: [dim](ver --structured-data output)[/dim]")
                    continue
                val_str = str(v)[:60] if v else "—"
                self.console.print(f"  {k}: {val_str}")
        if len(results) > limit:
            self.console.print(f"\n[dim]... ({len(results) - limit} más)[/dim]")


def run_extract(
    url: str,
    selector: str,
    fields: dict[str, str],
    selector_type: str = "css",
    structured_data: bool = False,
    output: Optional[Path] = None,
    output_format: str = "json",
    auth_token: Optional[str] = None,
    tls_fingerprint: bool = False,
    rotate_ua: bool = False,
    proxy: Optional[str] = None,
    limit: Optional[int] = None,
) -> None:
    DataExtractor(url).extract(
        selector=selector,
        fields=fields,
        selector_type=selector_type,
        structured_data=structured_data,
        output=output,
        output_format=output_format,
        auth_token=auth_token,
        tls_fingerprint=tls_fingerprint,
        rotate_ua=rotate_ua,
        proxy=proxy,
        limit=limit,
    )
