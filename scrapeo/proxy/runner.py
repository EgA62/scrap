from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path

from mitmproxy.options import Options
from mitmproxy.tools.dump import DumpMaster

from scrapeo.proxy.addon import ScrapeoCapture
from scrapeo.proxy.tls import CertificateManager


def parse_listen(value: str) -> tuple[str, int]:
    """Parse ``host:port`` (IPv4). Default port 8080 if omitted."""
    value = value.strip()
    if ":" not in value:
        return value, 8080
    host, _, port_s = value.rpartition(":")
    if not host:
        raise ValueError("Formato esperado: host:puerto (ej. 127.0.0.1:8080)")
    return host, int(port_s)


def normalize_upstream(url: str) -> str:
    u = url.strip()
    if not u.startswith(("http://", "https://")):
        u = "http://" + u
    return u.rstrip("/")


def prepare_cert_dir(cert_dir: Path | None, cert_key_size: int) -> tuple[Path, Path]:
    if cert_dir is None:
        cert_dir = Path.home() / ".scrapeo" / "certs"
    else:
        cert_dir = Path(cert_dir)
    cert_mgr = CertificateManager(cert_dir, key_size=cert_key_size)
    ca_cert_path, _ca_key_path = cert_mgr.ensure_ca()
    print(f"[*] CA almacenada en: {ca_cert_path}")
    return cert_dir, ca_cert_path


def build_options(
    *,
    listen: str,
    upstream_proxy: str | None,
    cert_dir: Path,
) -> Options:
    host, port = parse_listen(listen)
    if upstream_proxy:
        mode = [f"upstream:{normalize_upstream(upstream_proxy)}"]
    else:
        mode = ["regular"]
    return Options(
        listen_host=host,
        listen_port=port,
        mode=mode,
        confdir=str(cert_dir),
    )


def build_dump_master(
    opts: Options,
    capture: ScrapeoCapture,
    *,
    extra_addons: Sequence[object] | None = None,
) -> DumpMaster:
    master = DumpMaster(opts, with_termlog=False, with_dumper=False)
    master.addons.add(capture)
    if extra_addons:
        for a in extra_addons:
            master.addons.add(a)
    return master


def run_proxy_listen(
    *,
    listen: str,
    save: Path | None,
    filter_pattern: str | None,
    verbose: bool,
    max_body: int,
    upstream_proxy: str | None,
    cert_dir: Path | None = None,
    cert_key_size: int = 2048,
) -> None:
    cert_dir_resolved, _ca_pem = prepare_cert_dir(cert_dir, cert_key_size)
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

    async def _run() -> None:
        master = build_dump_master(opts, capture)
        try:
            await master.run()
        finally:
            capture.done()

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        capture.done()
