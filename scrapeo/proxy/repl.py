"""Sesión REPL: proxy mitmproxy en hilo de fondo + comandos en stdin."""

from __future__ import annotations

import asyncio
import queue
import shlex
import threading
from pathlib import Path
from typing import Optional

from mitmproxy.addons.intercept import Intercept
from mitmproxy.tools.dump import DumpMaster

from scrapeo.proxy.addon import ScrapeoCapture
from scrapeo.proxy.analyze import latency_percentiles_ms
from scrapeo.proxy.runner import build_dump_master, build_options, prepare_cert_dir
from scrapeo.proxy.session_addons import InterceptFocus, InterceptFocusAddon


def _print_help() -> None:
    print(
        """Comandos:
  help                 Esta ayuda
  status               Filtro, save, verbose, contadores, intercept mitmproxy
  stats                Percentiles de latencia y bytes (buffer circular, en vivo)
  list [N]             Últimos N flujos del buffer (default 15)
  save PATH|off        JSONL append (off = no guardar)
  filter REGEX|off     Filtro scrapeo por URL (regex)
  verbose on|off
  intercept on EXPR    Filtro mitmproxy (ej. ~d example.com). Ver docs mitmproxy flowfilter
  intercept off
  forward              Reanudar último flujo interceptado
  drop                 Matar último flujo interceptado
  analyze              Ejecutar proxy analyze --stats sobre el JSONL actual (si existe)
  quit | exit          Cerrar proxy y salir"""
    )


def _repl_loop(master: DumpMaster, capture: ScrapeoCapture, focus: InterceptFocus) -> None:
    loop = master.event_loop
    print("[*] Sesión scrapeo. Escribe 'help'. Ctrl+C o 'quit' para salir.\n")
    while True:
        try:
            line = input("scrapeo> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        try:
            parts = shlex.split(line)
        except ValueError as e:
            print(f"[!] {e}")
            continue
        cmd = parts[0].lower()
        args = parts[1:]

        if cmd in ("quit", "exit", "q"):
            break
        if cmd == "help":
            _print_help()
            continue
        if cmd == "status":
            st = capture.status_dict()
            print(f"  save: {st['save_path']}")
            print(f"  filter: {st['filter_pattern']}")
            print(f"  verbose: {st['verbose']}")
            print(f"  flujos (JSONL): {st['flows_recorded']}")
            print(f"  buffer: {st['ring_len']}")
            try:
                intr = master.options.intercept  # type: ignore[attr-defined]
            except Exception:
                intr = None
            print(f"  mitm intercept: {intr!r}")
            continue
        if cmd == "stats":
            rows = capture.snapshot_ring()
            durs = [
                float(r["duration_ms"])
                for r in rows
                if isinstance(r.get("duration_ms"), (int, float))
            ]
            print(f"  flujos en buffer: {len(rows)}")
            if len(durs) >= 2:
                pct = latency_percentiles_ms(durs)
                print(
                    f"  latencia ms: min={min(durs):.1f} p50={pct['p50']:.1f} "
                    f"p95={pct['p95']:.1f} p99={pct['p99']:.1f} max={max(durs):.1f}"
                )
            elif len(durs) == 1:
                print(f"  latencia ms: única muestra={durs[0]:.1f}")
            else:
                print("  latencia: (sin duration_ms en buffer)")
            sizes = [int(r.get("resp_size") or 0) for r in rows]
            if any(sizes):
                print(f"  bytes respuesta (suma buffer): {sum(sizes)} (n={len(sizes)})")
            else:
                print("  bytes respuesta: (sin datos en buffer)")
            continue
        if cmd == "list":
            n = int(args[0]) if args else 15
            rows = capture.snapshot_ring()[-n:]
            for r in rows:
                ms = r.get("duration_ms")
                ms_s = f"{ms:.0f}ms" if isinstance(ms, (int, float)) else "?"
                print(f"  [{r.get('id', '')[:8]}] {r.get('method')} {r.get('status')} {ms_s} {r.get('url', '')[:120]}")
            continue
        if cmd == "save":
            if not args or args[0].lower() == "off":
                capture.set_save_path(None)
                print("[+] save: off")
            else:
                p = Path(args[0]).expanduser()
                capture.set_save_path(p)
                print(f"[+] save: {p.resolve()}")
            continue
        if cmd == "filter":
            if not args or args[0].lower() == "off":
                capture.set_filter_pattern(None)
                print("[+] filter: off")
            else:
                pat = " ".join(args)
                capture.set_filter_pattern(pat)
                print(f"[+] filter: {pat!r}")
            continue
        if cmd == "verbose":
            if not args or args[0].lower() not in ("on", "off"):
                print("[!] verbose on|off")
                continue
            capture.set_verbose(args[0].lower() == "on")
            print(f"[+] verbose: {args[0].lower()}")
            continue
        if cmd == "intercept":
            if not args:
                print("[!] intercept on EXPR | intercept off")
                continue
            sub = args[0].lower()
            if sub == "off":

                def _off() -> None:
                    master.options.update(intercept=None)

                loop.call_soon_threadsafe(_off)
                print("[+] mitm intercept: off")
                continue
            if sub == "on" and len(args) >= 2:
                expr = " ".join(args[1:])

                def _on() -> None:
                    master.options.update(intercept=expr)

                loop.call_soon_threadsafe(_on)
                print(f"[+] mitm intercept: {expr!r}")
                continue
            print("[!] intercept on EXPR | intercept off")
            continue
        if cmd == "forward":
            flow = focus.get()
            if flow is None:
                print("[!] No hay flujo interceptado en foco.")
                continue

            def _fwd() -> None:
                try:
                    flow.resume()
                except Exception as e:
                    print(f"[!] resume: {e}")

            loop.call_soon_threadsafe(_fwd)
            print("[+] forward")
            continue
        if cmd == "drop":
            flow = focus.get()
            if flow is None:
                print("[!] No hay flujo interceptado en foco.")
                continue

            def _drop() -> None:
                try:
                    flow.kill()
                except Exception as e:
                    print(f"[!] kill: {e}")

            loop.call_soon_threadsafe(_drop)
            print("[+] drop")
            continue
        if cmd == "analyze":
            st = capture.status_dict()
            sp = st.get("save_path")
            if not sp:
                print("[!] Configura save PATH primero.")
                continue
            p = Path(sp)
            if not p.is_file() or p.stat().st_size == 0:
                print("[!] Archivo JSONL vacío o inexistente.")
                continue
            from scrapeo.proxy.analyze import run_analyze

            run_analyze(
                file=p,
                stats=True,
                extract_endpoints=False,
                find_secrets=False,
                export_har=None,
            )
            continue
        print(f"[!] Comando desconocido: {cmd}. Escribe 'help'.")


def run_proxy_session(
    *,
    listen: str,
    save: Optional[Path],
    filter_pattern: Optional[str],
    verbose: bool,
    max_body: int,
    upstream_proxy: Optional[str],
    cert_dir: Optional[Path],
    cert_key_size: int,
) -> None:
    cert_dir_resolved, _ = prepare_cert_dir(cert_dir, cert_key_size)
    opts = build_options(
        listen=listen,
        upstream_proxy=upstream_proxy,
        cert_dir=cert_dir_resolved,
    )
    capture = ScrapeoCapture(
        save_path=save,
        filter_pattern=filter_pattern,
        verbose=verbose,
        max_body_bytes=max_body,
    )
    focus = InterceptFocus()
    focus_addon = InterceptFocusAddon(focus)
    extras: tuple = (Intercept(), focus_addon)

    holder: dict = {}
    ready: queue.Queue[str] = queue.Queue()

    def thread_main() -> None:
        async def amain() -> None:
            master = build_dump_master(opts, capture, extra_addons=extras)
            holder["master"] = master
            ready.put("ok")
            try:
                await master.run()
            finally:
                capture.done()

        asyncio.run(amain())

    th = threading.Thread(target=thread_main, daemon=True, name="mitmproxy")
    th.start()
    try:
        ready.get(timeout=30.0)
    except queue.Empty as e:
        print("[!] Timeout arrancando mitmproxy.")
        raise SystemExit(1) from e

    master = holder["master"]
    try:
        _repl_loop(master, capture, focus)
    finally:
        master.shutdown()
        th.join(timeout=15.0)
