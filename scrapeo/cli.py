from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer

from scrapeo.proxy.analyze import run_analyze
from scrapeo.proxy.diff_capture import run_diff_captures
from scrapeo.proxy.generate_config import run_generate_config
from scrapeo.proxy.postman_export import run_export_postman
from scrapeo.proxy.replay_http import run_replay_jsonl
from scrapeo.proxy.repl import run_proxy_session
from scrapeo.proxy.runner import run_proxy_listen
from scrapeo.scan import run_scan
from scrapeo.extract import run_extract
from scrapeo.crawl import run_crawl

app = typer.Typer(help="scrapeo — CLI de scraping y captura de tráfico (ver context.md).")
proxy_app = typer.Typer(help="Proxy HTTP(S) vía mitmproxy. HTTPS: instala la CA de mitmproxy en el cliente.")
app.add_typer(proxy_app, name="proxy")


def _not_implemented(name: str) -> None:
    typer.secho(f"{name}: no implementado en esta fase (ver MANUAL.md / context.md).", fg=typer.colors.YELLOW, err=True)
    raise typer.Exit(2)


@app.command()
def scan(
    url: Annotated[str, typer.Argument(help="URL a scannear (ej. https://example.com)")],
    check_tech: Annotated[bool, typer.Option("--check-tech", help="Detectar tecnologías.")] = False,
    check_security: Annotated[bool, typer.Option("--check-security", help="Verificar headers de seguridad.")] = False,
    list_endpoints: Annotated[bool, typer.Option("--list-endpoints", help="Listar endpoints encontrados.")] = False,
    max_pages: Annotated[int, typer.Option("--max-pages", help="Máximo de páginas a crawlear.")] = 30,
    concurrency: Annotated[int, typer.Option("--concurrency", help="Páginas en paralelo.")] = 5,
    render: Annotated[bool, typer.Option("--render", help="Activar Playwright para SPAs (React/Vue/Next).")] = False,
    tls_fingerprint: Annotated[bool, typer.Option("--tls", help="TLS fingerprinting con curl_cffi (evasión Cloudflare).")] = False,
    rotate_ua: Annotated[bool, typer.Option("--rotate-ua", help="Rotar User-Agent por request.")] = False,
    proxy_pool: Annotated[Optional[Path], typer.Option("--proxy-pool", help="Archivo con lista de proxies (uno por línea).")] = None,
    output: Annotated[Optional[Path], typer.Option("-o", "--output", help="Ruta de guardado (override del default).")] = None,
    no_save: Annotated[bool, typer.Option("--no-save", help="No guardar resultado en disco.")] = False,
    respect_robots: Annotated[bool, typer.Option("--respect-robots", help="Respetar robots.txt (default: sí).")] = True,
    ignore_robots: Annotated[bool, typer.Option("--ignore-robots", help="Ignorar robots.txt.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Solo listar URLs (1 salto desde la raíz), sin crawl completo.")] = False,
    output_format: Annotated[str, typer.Option("--output-format", help="Con -o: json | parquet.")] = "json",
    dashboard_state: Annotated[
        Optional[Path],
        typer.Option("--dashboard-state", help="Archivo JSON actualizado durante el scan (para scrapeo dashboard)."),
    ] = None,
    dashboard_port: Annotated[
        Optional[int],
        typer.Option("--dashboard-port", help="Si se indica con --dashboard-state, abre servidor HTTP en este puerto."),
    ] = None,
) -> None:
    """Crawl completo de un sitio: extrae todo el contenido, organiza por subdominio.

    Guarda en ./<dominio>/<subdominio>/<pagina>.json + html/ con el HTML raw.
    """
    if dashboard_port is not None and dashboard_state is not None:
        from scrapeo.dashboard_server import start_dashboard_background

        start_dashboard_background(dashboard_state, port=dashboard_port)
        typer.echo(f"Dashboard en http://127.0.0.1:{dashboard_port}/", err=True)
    run_scan(
        url=url,
        check_tech=check_tech,
        check_security=check_security,
        list_endpoints=list_endpoints,
        max_pages=max_pages,
        concurrency=concurrency,
        render=render,
        tls_fingerprint=tls_fingerprint,
        rotate_ua=rotate_ua,
        proxy_pool_file=proxy_pool,
        output=output,
        no_save=no_save,
        respect_robots=respect_robots,
        ignore_robots=ignore_robots,
        dry_run=dry_run,
        output_format=output_format,
        dashboard_state=dashboard_state,
    )


@app.command()
def extract(
    url: Annotated[str, typer.Argument(help="URL de donde extraer datos")],
    selector: Annotated[str, typer.Option("--selector", help="Selector CSS/XPath para elementos.")] = "",
    selector_type: Annotated[str, typer.Option("--selector-type", help="Tipo de selector: css (default) | xpath.")] = "css",
    fields: Annotated[
        str,
        typer.Option(
            "--fields",
            help="Campos: 'nombre:selector' con fallback chains (ej. 'precio:.price|.alt-price|[data-price]').",
        ),
    ] = "",
    structured_data: Annotated[bool, typer.Option("--structured-data", help="Extraer JSON-LD / microdata / OpenGraph.")] = False,
    output: Annotated[Optional[Path], typer.Option("-o", "--output", help="Guardar en JSON/CSV")] = None,
    format: Annotated[str, typer.Option("--format", help="Formato de salida (json|csv)")] = "json",
    auth_token: Annotated[Optional[str], typer.Option("--auth-token", help="Bearer token")] = None,
    tls_fingerprint: Annotated[bool, typer.Option("--tls", help="TLS fingerprinting con curl_cffi.")] = False,
    rotate_ua: Annotated[bool, typer.Option("--rotate-ua", help="Rotar User-Agent.")] = False,
    proxy: Annotated[Optional[str], typer.Option("--proxy", help="Proxy HTTP (ej. http://127.0.0.1:8080).")] = None,
    limit: Annotated[Optional[int], typer.Option("--limit", help="Máximo de items")] = None,
    preset: Annotated[Optional[str], typer.Option("--preset", help="shopify | woocommerce (rellena selector/fields).")] = None,
) -> None:
    """Extrae datos de una página con selectores CSS/XPath y fallback chains."""
    fields_dict: dict[str, str] = {}
    if fields:
        for pair in fields.split(","):
            if ":" in pair:
                name, sel = pair.strip().split(":", 1)
                fields_dict[name.strip()] = sel.strip()
    if preset:
        from scrapeo.presets import apply_preset

        pconf = apply_preset(preset)
        if not selector:
            selector = pconf["selector"]
        if not fields_dict:
            for pair in pconf["fields"].split(","):
                if ":" in pair:
                    n, s = pair.strip().split(":", 1)
                    fields_dict[n.strip()] = s.strip()

    run_extract(
        url=url,
        selector=selector,
        fields=fields_dict,
        selector_type=selector_type,
        structured_data=structured_data,
        output=output,
        output_format=format,
        auth_token=auth_token,
        tls_fingerprint=tls_fingerprint,
        rotate_ua=rotate_ua,
        proxy=proxy,
        limit=limit,
    )


@app.command()
def crawl(
    url: Annotated[str, typer.Argument(help="URL base para crawlear")],
    selector: Annotated[str, typer.Option("--selector", help="Selector CSS para elementos.")] = "",
    fields: Annotated[
        str,
        typer.Option("--fields", help="Campos con fallback chains (ej. 'precio:.price|.alt-price')."),
    ] = "",
    pagination: Annotated[Optional[str], typer.Option("--pagination", help="Selector next page (ej. 'a.next@href').")] = None,
    max_pages: Annotated[Optional[int], typer.Option("--max-pages", help="Máximo de páginas.")] = None,
    max_items: Annotated[Optional[int], typer.Option("--max-items", help="Máximo de items totales.")] = None,
    delay: Annotated[float, typer.Option("--delay", help="Delay entre requests (segundos).")] = 0.0,
    concurrency: Annotated[int, typer.Option("--concurrency", help="Requests en paralelo (sin paginación).")] = 1,
    tls_fingerprint: Annotated[bool, typer.Option("--tls", help="TLS fingerprinting con curl_cffi.")] = False,
    rotate_ua: Annotated[bool, typer.Option("--rotate-ua", help="Rotar User-Agent.")] = False,
    proxy_pool: Annotated[Optional[Path], typer.Option("--proxy-pool", help="Archivo con proxies (uno por línea).")] = None,
    checkpoint: Annotated[Optional[Path], typer.Option("--checkpoint", help="Archivo SQLite para guardar estado.")] = None,
    resume: Annotated[bool, typer.Option("--resume", help="Reanudar desde checkpoint existente.")] = False,
    auth_token: Annotated[Optional[str], typer.Option("--auth-token", help="Bearer token.")] = None,
    output: Annotated[Optional[Path], typer.Option("-o", "--output", help="Guardar en JSONL o Parquet.")] = None,
    respect_robots: Annotated[bool, typer.Option("--respect-robots", help="Respetar robots.txt (default: sí).")] = True,
    ignore_robots: Annotated[bool, typer.Option("--ignore-robots", help="Ignorar robots.txt.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Listar URLs/páginas sin guardar items extraídos.")] = False,
    strict_selectors: Annotated[bool, typer.Option("--strict-selectors", help="Fallar si el selector no matchea en la 1ª página.")] = False,
    output_format: Annotated[str, typer.Option("--output-format", help="jsonl | parquet")] = "jsonl",
    dashboard_state: Annotated[
        Optional[Path],
        typer.Option("--dashboard-state", help="JSON de progreso para scrapeo dashboard."),
    ] = None,
    dashboard_port: Annotated[
        Optional[int],
        typer.Option("--dashboard-port", help="Sirve dashboard en este puerto (con --dashboard-state)."),
    ] = None,
    preset: Annotated[Optional[str], typer.Option("--preset", help="shopify | woocommerce")] = None,
) -> None:
    """Crawl masivo con paginación, concurrencia, checkpoint y anti-bot."""
    fields_dict: dict[str, str] = {}
    if fields:
        for pair in fields.split(","):
            if ":" in pair:
                name, sel = pair.strip().split(":", 1)
                fields_dict[name.strip()] = sel.strip()

    if dashboard_port is not None and dashboard_state is not None:
        from scrapeo.dashboard_server import start_dashboard_background

        start_dashboard_background(dashboard_state, port=dashboard_port)
        typer.echo(f"Dashboard en http://127.0.0.1:{dashboard_port}/", err=True)

    run_crawl(
        url=url,
        selector=selector,
        fields=fields_dict,
        pagination_selector=pagination,
        max_pages=max_pages,
        max_items=max_items,
        delay=delay,
        concurrency=concurrency,
        tls_fingerprint=tls_fingerprint,
        rotate_ua=rotate_ua,
        proxy_pool_file=proxy_pool,
        checkpoint_file=checkpoint,
        resume=resume,
        auth_token=auth_token,
        output=output,
        respect_robots=respect_robots,
        ignore_robots=ignore_robots,
        dry_run=dry_run,
        strict_selectors=strict_selectors,
        output_format=output_format,
        dashboard_state=dashboard_state,
        preset=preset,
    )


@proxy_app.command("listen")
def proxy_listen(
    listen: Annotated[
        str,
        typer.Option(
            "--listen",
            help="Dirección IPv4 y puerto del proxy (ej. 127.0.0.1:8080).",
        ),
    ] = "127.0.0.1:8080",
    save: Annotated[
        Optional[Path],
        typer.Option("--save", help="Archivo JSONL donde añadir cada request/response."),
    ] = None,
    filter_pattern: Annotated[
        Optional[str],
        typer.Option("--filter", help="Regex sobre la URL; solo coincide se registra y muestra."),
    ] = None,
    verbose: Annotated[bool, typer.Option("-v", "--verbose", help="Log de requests/responses en consola.")] = False,
    max_body: Annotated[
        int,
        typer.Option("--max-body", help="Máximo de bytes del body a incluir en JSONL (preview)."),
    ] = 65536,
    upstream_proxy: Annotated[
        Optional[str],
        typer.Option(
            "--upstream-proxy",
            help="Encadenar todo el tráfico saliente a este proxy HTTP(S) (modo upstream de mitmproxy).",
        ),
    ] = None,
    cert_dir: Annotated[
        Optional[Path],
        typer.Option(
            "--cert-dir",
            help="Directorio para almacenar CA y certs (default: ~/.scrapeo/certs).",
        ),
    ] = None,
    cert_key_size: Annotated[
        int,
        typer.Option(
            "--cert-key-size",
            help="Tamaño de clave RSA para certificados (default: 2048).",
        ),
    ] = 2048,
) -> None:
    """Arranca el proxy a la escucha y opcionalmente guarda tráfico en JSONL."""
    typer.echo(
        "Nota: para HTTPS sin avisos de cert, instala la CA de scrapeo en el sistema/navegador (ver MANUAL.md).",
        err=True,
    )
    run_proxy_listen(
        listen=listen,
        save=save,
        filter_pattern=filter_pattern,
        verbose=verbose,
        max_body=max_body,
        upstream_proxy=upstream_proxy,
        cert_dir=cert_dir,
        cert_key_size=cert_key_size,
    )


@proxy_app.command("session")
def proxy_session(
    listen: Annotated[
        str,
        typer.Option(
            "--listen",
            help="Dirección IPv4 y puerto del proxy (ej. 127.0.0.1:8080).",
        ),
    ] = "127.0.0.1:8080",
    save: Annotated[
        Optional[Path],
        typer.Option("--save", help="Archivo JSONL donde añadir cada request/response."),
    ] = None,
    filter_pattern: Annotated[
        Optional[str],
        typer.Option("--filter", help="Regex sobre la URL; solo coincide se registra y muestra."),
    ] = None,
    verbose: Annotated[bool, typer.Option("-v", "--verbose", help="Log de requests/responses en consola.")] = False,
    max_body: Annotated[
        int,
        typer.Option("--max-body", help="Máximo de bytes del body a incluir en JSONL (preview)."),
    ] = 65536,
    upstream_proxy: Annotated[
        Optional[str],
        typer.Option(
            "--upstream-proxy",
            help="Encadenar todo el tráfico saliente a este proxy HTTP(S) (modo upstream de mitmproxy).",
        ),
    ] = None,
    cert_dir: Annotated[
        Optional[Path],
        typer.Option(
            "--cert-dir",
            help="Directorio para almacenar CA y certs (default: ~/.scrapeo/certs).",
        ),
    ] = None,
    cert_key_size: Annotated[
        int,
        typer.Option(
            "--cert-key-size",
            help="Tamaño de clave RSA para certificados (default: 2048).",
        ),
    ] = 2048,
) -> None:
    """Proxy + REPL interactivo (filtros, save, intercept mitmproxy, forward/drop)."""
    typer.echo(
        "Nota: para HTTPS sin avisos de cert, instala la CA de scrapeo en el sistema/navegador (ver MANUAL.md).",
        err=True,
    )
    run_proxy_session(
        listen=listen,
        save=save,
        filter_pattern=filter_pattern,
        verbose=verbose,
        max_body=max_body,
        upstream_proxy=upstream_proxy,
        cert_dir=cert_dir,
        cert_key_size=cert_key_size,
    )


@proxy_app.command("repl", help="Alias de `scrapeo proxy session`.")
def proxy_repl(
    listen: Annotated[
        str,
        typer.Option(
            "--listen",
            help="Dirección IPv4 y puerto del proxy (ej. 127.0.0.1:8080).",
        ),
    ] = "127.0.0.1:8080",
    save: Annotated[
        Optional[Path],
        typer.Option("--save", help="Archivo JSONL donde añadir cada request/response."),
    ] = None,
    filter_pattern: Annotated[
        Optional[str],
        typer.Option("--filter", help="Regex sobre la URL; solo coincide se registra y muestra."),
    ] = None,
    verbose: Annotated[bool, typer.Option("-v", "--verbose", help="Log de requests/responses en consola.")] = False,
    max_body: Annotated[
        int,
        typer.Option("--max-body", help="Máximo de bytes del body a incluir en JSONL (preview)."),
    ] = 65536,
    upstream_proxy: Annotated[
        Optional[str],
        typer.Option(
            "--upstream-proxy",
            help="Encadenar todo el tráfico saliente a este proxy HTTP(S) (modo upstream de mitmproxy).",
        ),
    ] = None,
    cert_dir: Annotated[
        Optional[Path],
        typer.Option(
            "--cert-dir",
            help="Directorio para almacenar CA y certs (default: ~/.scrapeo/certs).",
        ),
    ] = None,
    cert_key_size: Annotated[
        int,
        typer.Option(
            "--cert-key-size",
            help="Tamaño de clave RSA para certificados (default: 2048).",
        ),
    ] = 2048,
) -> None:
    typer.echo(
        "Nota: para HTTPS sin avisos de cert, instala la CA de scrapeo en el sistema/navegador (ver MANUAL.md).",
        err=True,
    )
    run_proxy_session(
        listen=listen,
        save=save,
        filter_pattern=filter_pattern,
        verbose=verbose,
        max_body=max_body,
        upstream_proxy=upstream_proxy,
        cert_dir=cert_dir,
        cert_key_size=cert_key_size,
    )


@proxy_app.command("analyze")
def proxy_analyze(
    file: Annotated[Path, typer.Argument(help="JSONL generado por scrapeo proxy listen --save.", exists=True, readable=True)],
    stats: Annotated[bool, typer.Option("--stats", help="Resumen: flujos, endpoints únicos, bytes, tiempos, heurística REST/GraphQL.")] = False,
    extract_endpoints: Annotated[
        bool,
        typer.Option("--extract-endpoints", help="Lista ordenada de líneas METHOD URL (URL completa)."),
    ] = False,
    find_secrets: Annotated[
        bool,
        typer.Option("--find-secrets", help="Busca patrones típicos de tokens/keys en headers y bodies."),
    ] = False,
    export_har: Annotated[
        Optional[Path],
        typer.Option("--export-har", help="Escribe un HAR 1.2 con todas las entradas del JSONL."),
    ] = None,
) -> None:
    """Analiza tráfico capturado en JSONL (stats, endpoints, secretos, HAR)."""
    if not (stats or extract_endpoints or find_secrets or export_har):
        stats = True
    run_analyze(
        file=file,
        stats=stats,
        extract_endpoints=extract_endpoints,
        find_secrets=find_secrets,
        export_har=export_har,
    )


@proxy_app.command("diff")
def proxy_diff_cmd(
    file_a: Annotated[Path, typer.Argument(help="Primer JSONL.", exists=True, readable=True)],
    file_b: Annotated[Path, typer.Argument(help="Segundo JSONL.", exists=True, readable=True)],
    json_out: Annotated[
        Optional[Path],
        typer.Option("--json-out", help="Escribir informe completo en JSON."),
    ] = None,
) -> None:
    """Compara dos capturas JSONL (endpoints únicos y cambios de status/size/latencia)."""
    run_diff_captures(file_a=file_a, file_b=file_b, json_out=json_out)


@proxy_app.command("export-postman")
def proxy_export_postman(
    file: Annotated[Path, typer.Argument(help="JSONL scrapeo.", exists=True, readable=True)],
    out: Annotated[Path, typer.Option("-o", "--out", help="Salida Postman Collection v2.1 JSON.")],
) -> None:
    """Exporta una colección Postman 2.1 desde el JSONL."""
    run_export_postman(file=file, out=out)
    typer.secho(f"Colección Postman: {out.resolve()}", fg=typer.colors.GREEN)


@proxy_app.command("replay")
def proxy_replay(
    file: Annotated[Path, typer.Argument(help="JSONL scrapeo.", exists=True, readable=True)],
    base_url: Annotated[
        Optional[str],
        typer.Option("--base-url", help="Reescribir scheme+host de cada URL (fuzzing / otro entorno)."),
    ] = None,
    filter_regex: Annotated[Optional[str], typer.Option("--filter-regex", help="Solo URLs que coincidan con la regex.")] = None,
    only_method: Annotated[Optional[str], typer.Option("--only", help="Solo METHOD (GET, POST, …).")] = None,
    max_requests: Annotated[Optional[int], typer.Option("--max-requests", help="Límite de requests a reenviar.")] = None,
    delay: Annotated[float, typer.Option("--delay", help="Pausa en segundos entre requests.")] = 0.0,
    insecure: Annotated[bool, typer.Option("--insecure", help="Desactivar verificación TLS.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="No enviar; solo listar qué se haría.")] = False,
) -> None:
    """Re-ejecuta requests del JSONL con httpx (MVP; ver MANUAL.md)."""
    rows = run_replay_jsonl(
        file=file,
        base_url=base_url,
        filter_regex=filter_regex,
        only_method=only_method,
        max_requests=max_requests,
        delay=delay,
        insecure=insecure,
        dry_run=dry_run,
    )
    typer.secho(f"Replay: {len(rows)} solicitudes procesadas.", fg=typer.colors.GREEN)


@proxy_app.command("generate-config")
def proxy_generate_config(
    file: Annotated[Path, typer.Argument(help="JSONL generado por scrapeo proxy listen --save.", exists=True, readable=True)],
    out: Annotated[
        Optional[Path],
        typer.Option("-o", "--out", help="Archivo YAML de salida (default: scraper-config.yaml en el cwd)."),
    ] = None,
    include_auth: Annotated[
        bool,
        typer.Option("--include-auth", help="Incluir en YAML si se observaron cabeceras Authorization/Cookie (sin valores)."),
    ] = False,
) -> None:
    """Genera YAML de endpoints y heurísticas a partir de un JSONL capturado."""
    dest = out or Path("scraper-config.yaml")
    run_generate_config(file=file, out=dest, include_auth=include_auth)
    typer.secho(f"YAML escrito: {dest.resolve()}", fg=typer.colors.GREEN)


@proxy_app.command("certificate")
def proxy_certificate() -> None:
    _not_implemented("proxy certificate")


@app.command("watch")
def watch_cmd(
    url: Annotated[str, typer.Argument(help="URL a vigilar")],
    selector: Annotated[str, typer.Option("--selector", help="Selector CSS (igual que extract).")],
    fields: Annotated[
        str,
        typer.Option("--fields", help="Campos nombre:selector (coma)."),
    ] = "",
    selector_type: Annotated[str, typer.Option("--selector-type", help="css | xpath")] = "css",
    interval: Annotated[float, typer.Option("--interval", help="Segundos entre comprobaciones.")] = 60.0,
    notify: Annotated[Optional[str], typer.Option("--notify", help="URL webhook (POST JSON si hay cambio).")] = None,
    max_runs: Annotated[Optional[int], typer.Option("--max-runs", help="Salir tras N iteraciones (tests).")] = None,
    tls_fingerprint: Annotated[bool, typer.Option("--tls", help="curl_cffi TLS.")] = False,
    rotate_ua: Annotated[bool, typer.Option("--rotate-ua", help="Rotar User-Agent.")] = False,
    proxy: Annotated[Optional[str], typer.Option("--proxy", help="Proxy HTTP.")] = None,
) -> None:
    """Vigila cambios en extracción periódica; estado en ~/.scrapeo/watch/."""
    from scrapeo.watch import run_watch

    fd: dict[str, str] = {}
    if fields:
        for pair in fields.split(","):
            if ":" in pair:
                n, s = pair.strip().split(":", 1)
                fd[n.strip()] = s.strip()
    run_watch(
        url=url,
        selector=selector,
        fields=fd,
        selector_type=selector_type,
        interval=interval,
        notify=notify,
        max_runs=max_runs,
        tls_fingerprint=tls_fingerprint,
        rotate_ua=rotate_ua,
        proxy=proxy,
    )


@app.command("dashboard")
def dashboard_cmd(
    state: Annotated[
        Path,
        typer.Option("--state", help="Archivo JSON escrito por scan/crawl --dashboard-state."),
    ],
    port: Annotated[int, typer.Option("--port", help="Puerto HTTP local.")] = 8765,
) -> None:
    """Sirve una página simple con el contenido del archivo de estado (meta refresh 2s)."""
    from scrapeo.dashboard_server import run_dashboard_server

    run_dashboard_server(state_path=state, port=port)


def main() -> None:
    from scrapeo.logging_json import maybe_setup_json_logging

    maybe_setup_json_logging()
    app()


if __name__ == "__main__":
    main()
