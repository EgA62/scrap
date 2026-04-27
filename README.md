# scrapeo

CLI de scraping y captura de tráfico. Ver [context.md](context.md) para la visión del producto.

## Instalación

```bash
pip install -e .
```

Si la ruta del proyecto contiene un carácter `}` (por ejemplo `scrapeo}`), `pip install -e .` puede fallar al construir dependencias. En ese caso usa `PYTHONPATH=. python -m scrapeo` desde el directorio del proyecto o clona el repo en una ruta sin ese carácter.

## Proxy (MVP)

Instala la CA de mitmproxy para HTTPS sin avisos del navegador: `mitmproxy --version` y sigue la documentación oficial de mitmproxy sobre certificados.

```bash
scrapeo proxy listen --listen 127.0.0.1:8080 --save traffic.jsonl -v
# En otra terminal:
curl -x http://127.0.0.1:8080 http://example.com
```

Opciones útiles: `--filter REGEX`, `--upstream-proxy URL`, `--max-body BYTES`.
