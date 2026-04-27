"""Renderizado JS con Playwright — modo híbrido (estático primero, headless si SPA)."""
from __future__ import annotations

from bs4 import BeautifulSoup


_SPA_ROOTS = ("root", "app", "__next", "vue-app", "nuxt")


def is_spa(html: str) -> bool:
    """True si el HTML parece un SPA vacío (root div sin contenido visible)."""
    soup = BeautifulSoup(html, "html.parser")
    body = soup.find("body")
    if not body:
        return True
    for root_id in _SPA_ROOTS:
        root = soup.find(id=root_id)
        if root and not root.get_text(strip=True):
            return True
    return len(body.get_text(strip=True)) < 150


def render(url: str, timeout: int = 30) -> str:
    """Renderiza una página con Playwright y devuelve el HTML final del DOM."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(
            "Playwright no instalado.\n"
            "  pip install playwright\n"
            "  playwright install chromium"
        )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/121.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
        )
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="networkidle", timeout=timeout * 1000)
            page.wait_for_timeout(1500)
            return page.content()
        finally:
            browser.close()
