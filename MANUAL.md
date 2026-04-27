# Manual — scrapeo

CLI de scraping y auditoría web. Captura tráfico HTTP(S) vía proxy, escanea sitios, extrae datos y hace crawling masivo.

---

## Instalación

### Requisitos

- Python 3.11+
- pip / pipx

### Opción 1 — desarrollo (recomendado si vas a tocar el código)

```bash
git clone <repo>
cd scrapeo
pip install -e .
```

### Opción 2 — comando global con pipx

```bash
pipx install -e /ruta/absoluta/al/proyecto/scrapeo
```

Si cambias el código y usas pipx, recarga:

```bash
pipx install -e /ruta/absoluta/al/proyecto/scrapeo --force
```

### Verificar instalación

```bash
scrapeo --help
```

Si no aparece, activa el venv:

```bash
source .venv/bin/activate
scrapeo --help
```

O ejecuta sin instalar:

```bash
python -m scrapeo --help
```

---

## Resumen de comandos

```
scrapeo
├── scan          Crawl de un sitio, agrupa resultados por subdominio
├── extract       Extrae datos puntuales con selectores CSS
├── crawl         Crawl masivo con paginación y extracción de datos
├── watch         Vigilar cambios en una URL (extracción periódica + webhook)
├── dashboard     Mini servidor HTTP que muestra JSON de progreso (--dashboard-state)
└── proxy
    ├── listen            Proxy HTTP(S) que captura tráfico a JSONL
    ├── session / repl    Mismo proxy + REPL interactivo
    ├── analyze           Analiza un JSONL capturado
    ├── diff              Compara dos JSONL (antes/después de un deploy)
    ├── export-postman    Colección Postman 2.1 desde JSONL
    ├── replay            Re-ejecuta requests del JSONL (httpx, MVP)
    └── generate-config   Genera YAML de endpoints desde un JSONL
```

---

## `scrapeo scan`

Crawlea un sitio, scrape cada página encontrada y guarda los resultados organizados **por subdominio**.

```bash
scrapeo scan <URL> [OPCIONES]
```

**Opciones:**

| Opción | Default | Descripción |
|--------|---------|-------------|
| `--check-tech` | off | Detecta servidor, CMS, framework |
| `--check-security` | off | Verifica headers de seguridad (CORS, CSP, HSTS, etc.) |
| `--list-endpoints` | off | Lista endpoints encontrados |
| `--max-pages N` | 30 | Máximo de páginas a crawlear |
| `-o / --output RUTA` | auto | Ruta de guardado manual (override del default) |
| `--no-save` | off | Solo muestra en consola, no guarda nada |
| `--respect-robots` / `--ignore-robots` | respetar | Por defecto se consulta `robots.txt`; `--ignore-robots` desactiva la comprobación. |
| `--dry-run` | off | Lista URLs que se intentarían (un salto desde la raíz), sin crawl completo. |
| `--output-format` | `json` | Con `-o`: `json` o `parquet` (Parquet requiere `pip install pyarrow`). |
| `--dashboard-state RUTA` | — | Archivo JSON actualizado durante el scan (para `scrapeo dashboard --state`). |
| `--dashboard-port N` | — | Con `--dashboard-state`, abre `http://127.0.0.1:N/` en segundo plano. |

**Guardado automático:**

Sin `-o`, crea una carpeta en el directorio donde ejecutas el comando:

```
./<dominio>_<timestamp>/
    dominio.com.json          ← páginas del dominio principal
    cdn.dominio.com.json      ← subdominio separado (si existe)
```

Cada archivo JSON contiene: URL, status, título, tamaño y links de cada página.

**Ejemplos:**

```bash
# Scan básico — guarda en ./sportflex.cl_2026-04-18_22-30-00/
scrapeo scan https://sportflex.cl

# Con detección de tech y seguridad
scrapeo scan https://sportflex.cl --check-tech --check-security

# Limitar páginas
scrapeo scan https://sportflex.cl --max-pages 10

# Guardar en ruta específica
scrapeo scan https://sportflex.cl -o ./reportes/sportflex.json

# Solo consola, sin guardar
scrapeo scan https://sportflex.cl --no-save
```

**Output de consola:**

```
◆ sportflex.cl   6/7 OK
  200  https://sportflex.cl           153.5KB · 7 links · "sportflex"
  200  https://sportflex.cl/proyectos  107.3KB · 7 links · "Proyectos – sportflex"
  404  https://sportflex.cl/admin       0.1KB  · 0 links · "—"
```

> **Nota:** Los sitios con JS pesado (React, Next.js, WooCommerce) renderizan contenido dinámicamente. El scan captura el HTML estático. Para el contenido JS, usa `proxy listen` y navega el sitio.

---

## `scrapeo extract`

Extrae datos puntuales de una página usando selectores CSS.

```bash
scrapeo extract <URL> --selector <CSS> --fields <campos> [OPCIONES]
```

**Opciones:**

| Opción | Default | Descripción |
|--------|---------|-------------|
| `--selector CSS` | requerido | Selector CSS para los elementos contenedores |
| `--fields 'nombre:selector,...'` | `""` | Campos a extraer en formato `nombre:selector` separados por coma |
| `-o / --output RUTA` | — | Guardar resultado en archivo |
| `--format json\|csv` | `json` | Formato del archivo de salida |
| `--auth-token TOKEN` | — | Bearer token para `Authorization` header |
| `--limit N` | — | Máximo de items a extraer |

**Formato de `--fields`:**

```
nombre:selector_css
```

Para extraer atributos (ej: `href` de un `<a>`):

```
url:a@href
imagen:img@src
```

**Ejemplos:**

```bash
# Extraer productos de una tienda
scrapeo extract https://tienda.com/productos \
  --selector "div.product" \
  --fields "nombre:h2,precio:.price,url:a@href" \
  -o productos.json

# Extraer en CSV con límite
scrapeo extract https://tienda.com/productos \
  --selector ".item" \
  --fields "title:h3,price:span.price" \
  --format csv \
  --limit 50 \
  -o productos.csv

# Con autenticación
scrapeo extract https://api.ejemplo.com/items \
  --selector ".row" \
  --fields "id:.id,nombre:.name" \
  --auth-token "mi-token-secreto"
```

---

## `scrapeo crawl`

Crawl masivo siguiendo paginación y extrayendo datos de cada página.

```bash
scrapeo crawl <URL> [OPCIONES]
```

**Opciones:**

| Opción | Default | Descripción |
|--------|---------|-------------|
| `--selector CSS` | `""` | Selector CSS para los elementos a extraer |
| `--fields 'nombre:selector,...'` | `""` | Campos a extraer (mismo formato que `extract`) |
| `--pagination SELECTOR` | — | Selector del botón/link "siguiente página" (ej: `a.next@href`) |
| `--max-pages N` | — | Máximo de páginas a recorrer |
| `--max-items N` | — | Máximo de items totales |
| `--delay SEGUNDOS` | `0.0` | Pausa entre requests (para no sobrecargar el servidor) |
| `--auth-token TOKEN` | — | Bearer token |
| `-o / --output RUTA` | — | Salida JSONL o Parquet (`--output-format`) |
| `--respect-robots` / `--ignore-robots` | respetar | `robots.txt` por defecto. |
| `--dry-run` | off | GET de cada página pero sin acumular items ni escribir salida. |
| `--strict-selectors` | off | Sale con error si el selector no matchea en la primera página. |
| `--output-format` | `jsonl` | `jsonl` o `parquet` (requiere `pyarrow`). |
| `--checkpoint` / `--resume` | — | Estado SQLite para reanudación (ver código). |
| `--dashboard-state` / `--dashboard-port` | — | Progreso JSON y servidor local opcional. |
| `--preset` | — | `shopify` o `woocommerce` (rellena selector/fields por defecto). |

**Ejemplos:**

```bash
# Crawl con paginación automática
scrapeo crawl https://tienda.com/productos \
  --selector "div.product" \
  --fields "nombre:h2,precio:.price" \
  --pagination "a.next@href" \
  --max-pages 20 \
  -o productos.jsonl

# Con delay para no ser bloqueado
scrapeo crawl https://sitio.com/lista \
  --selector ".item" \
  --fields "titulo:h3,link:a@href" \
  --pagination ".paginacion a.siguiente@href" \
  --delay 1.5 \
  --max-items 200 \
  -o datos.jsonl
```

El output JSONL agrega `_page` (número de página) y `_url` (URL de origen) a cada item.

---

## `scrapeo proxy`

Intercepta tráfico HTTP(S) actuando como proxy entre el cliente y el servidor. Útil para ver exactamente qué requests hace una app o sitio web (incluye JS).

### Instalación de la CA (para HTTPS)

Para interceptar HTTPS sin advertencias del navegador, instala el certificado CA de mitmproxy:

```bash
# El cert se genera en ~/.scrapeo/certs/ la primera vez que arrancas el proxy
# Ruta típica del cert:
~/.mitmproxy/mitmproxy-ca-cert.pem

# Instalar en sistema (Linux)
sudo cp ~/.mitmproxy/mitmproxy-ca-cert.pem /usr/local/share/ca-certificates/mitmproxy.crt
sudo update-ca-certificates

# O importar manualmente en el navegador:
# Firefox: Ajustes → Privacidad → Certificados → Importar
# Chrome:  Ajustes → Seguridad → Gestionar certificados → Importar
```

Configura el proxy en el cliente (navegador/curl/app):

```
Host: 127.0.0.1
Puerto: 8080
```

---

### `scrapeo proxy listen`

Arranca el proxy en segundo plano capturando todo el tráfico.

```bash
scrapeo proxy listen [OPCIONES]
```

**Opciones:**

| Opción | Default | Descripción |
|--------|---------|-------------|
| `--listen HOST:PUERTO` | `127.0.0.1:8080` | Dónde escucha el proxy |
| `--save RUTA.jsonl` | — | Archivo JSONL donde guardar cada request/response |
| `--filter REGEX` | — | Solo registra URLs que coincidan con la regex |
| `-v / --verbose` | off | Muestra cada request/response en consola |
| `--max-body BYTES` | `65536` | Máximo de bytes del body en el JSONL |
| `--upstream-proxy URL` | — | Encadenar a otro proxy (ej: Burp Suite) |
| `--cert-dir RUTA` | `~/.scrapeo/certs` | Carpeta para la CA y certificados |
| `--cert-key-size N` | `2048` | Tamaño de clave RSA |

**Ejemplos:**

```bash
# Captura básica
scrapeo proxy listen --save traffic.jsonl -v

# Solo APIs (filtrar por patrón)
scrapeo proxy listen --filter 'api\.' --save apis.jsonl -v

# Puerto diferente
scrapeo proxy listen --listen 127.0.0.1:9090 --save traffic.jsonl

# Encadenar con Burp Suite
scrapeo proxy listen --upstream-proxy http://127.0.0.1:8181 --save traffic.jsonl

# Probar con curl
curl -x http://127.0.0.1:8080 https://example.com \
  --cacert ~/.mitmproxy/mitmproxy-ca-cert.pem
```

---

### `scrapeo proxy session` / `scrapeo proxy repl`

Igual que `listen` pero abre un **REPL interactivo** en la misma terminal. `repl` es alias de `session`.

```bash
scrapeo proxy session --save traffic.jsonl -v
```

**Comandos del REPL:**

| Comando | Descripción |
|---------|-------------|
| `help` | Muestra ayuda |
| `status` | Estado actual: filtro, JSONL activo, verbose, contadores |
| `stats` | Percentiles de latencia (p50/p95/p99) y bytes desde el buffer |
| `list [N]` | Últimos N flujos (default: 15) |
| `save RUTA` / `save off` | Cambiar archivo JSONL en caliente |
| `filter REGEX` / `filter off` | Cambiar filtro de URL |
| `verbose on` / `off` | Activar/desactivar logs en consola |
| `intercept on EXPR` / `intercept off` | Pausar flujos que coincidan (ej: `~d ejemplo.com`) |
| `forward` | Reenviar el flujo interceptado |
| `drop` | Descartar el flujo interceptado |
| `analyze` | Stats del JSONL actual |
| `quit` | Cerrar el proxy |

**Flujo típico:**

```bash
# Terminal 1
scrapeo proxy session --save traffic.jsonl

# Terminal 2 (mientras la sesión está activa)
curl -x http://127.0.0.1:8080 http://ejemplo.com

# De vuelta en Terminal 1
scrapeo> list
scrapeo> stats
scrapeo> intercept on ~d ejemplo.com
scrapeo> forward
scrapeo> quit
```

---

### `scrapeo proxy analyze`

Analiza un archivo JSONL capturado con `proxy listen --save`.

```bash
scrapeo proxy analyze <archivo.jsonl> [OPCIONES]
```

Si no se pasa ninguna opción, se asume `--stats`.

**Opciones:**

| Opción | Descripción |
|--------|-------------|
| `--stats` | Resumen: flujos, endpoints únicos, bytes, latencias (p50/p95/p99), histograma HTTP, heurística REST/GraphQL |
| `--extract-endpoints` | Lista `METHOD URL` de todos los flujos, ordenada |
| `--find-secrets` | Busca tokens, API keys, JWTs, cookies de sesión (valores truncados) |
| `--export-har RUTA` | Exporta todo a formato HAR 1.2 (compatible con DevTools) |

**Ejemplos:**

```bash
scrapeo proxy analyze traffic.jsonl
scrapeo proxy analyze traffic.jsonl --stats
scrapeo proxy analyze traffic.jsonl --extract-endpoints
scrapeo proxy analyze traffic.jsonl --find-secrets
scrapeo proxy analyze traffic.jsonl --export-har captura.har
scrapeo proxy analyze traffic.jsonl --stats --extract-endpoints --find-secrets
```

---

### `scrapeo proxy generate-config`

Genera un YAML de endpoints a partir de un JSONL capturado. Útil para documentar una API observada.

```bash
scrapeo proxy generate-config <archivo.jsonl> [OPCIONES]
```

| Opción | Default | Descripción |
|--------|---------|-------------|
| `-o / --out RUTA` | `scraper-config.yaml` | Archivo de salida |
| `--include-auth` | off | Incluye en el YAML si se vieron headers `Authorization` o `Cookie` |

**Ejemplo:**

```bash
scrapeo proxy generate-config traffic.jsonl -o endpoints.yaml --include-auth
```

---

## Flujo de trabajo típico

### Auditar un sitio desconocido

```bash
# 1. Scan rápido
scrapeo scan https://objetivo.com --check-tech --check-security

# 2. Revisar el JSON generado
cat ./objetivo.com_*/objetivo.com.json | python -m json.tool | less
```

### Reverse engineering de una API JS

```bash
# 1. Levantar proxy
scrapeo proxy listen --save traffic.jsonl -v

# 2. Navegar el sitio en el navegador (configurado con el proxy)

# 3. Analizar lo capturado
scrapeo proxy analyze traffic.jsonl --stats --extract-endpoints

# 4. Buscar tokens
scrapeo proxy analyze traffic.jsonl --find-secrets

# 5. Generar config de endpoints
scrapeo proxy generate-config traffic.jsonl -o api.yaml
```

### `scrapeo proxy diff` / `export-postman` / `replay`

- **`proxy diff A.jsonl B.jsonl`** — Tablas Rich: flujos solo en A, solo en B, y cambios de `status` / `response.size` / `duration_ms` en endpoints comunes (clave `METHOD + URL` sin query). Opción **`--json-out informe.json`**.
- **`proxy export-postman capture.jsonl -o coleccion.postman_collection.json`** — Colección Postman **2.1** con un ítem por endpoint único (primera URL completa vista, cabeceras y body si constan en el JSONL).
- **`proxy replay capture.jsonl`** — Reenvía cada request del JSONL con **httpx** (HTTP/1.1 típico; sin garantizar HTTP/2, WebSockets ni estado de sesión complejo). Opciones útiles:
  - `--base-url https://staging.example.com` — sustituye solo `scheme://netloc` de cada URL.
  - `--filter-regex PATTERN`, `--only GET`, `--max-requests N`, `--delay 0.5`, `--insecure`, `--dry-run`.

### `robots.txt` en `scan` y `crawl`

Por defecto **`--respect-robots`** (implícito). Las URLs bloqueadas aparecen en el informe (`robots_skipped` en JSON de scan) o en consola (crawl). Usa **`--ignore-robots`** solo cuando tengas permiso explícito.

### `scrapeo watch` y `scrapeo dashboard`

```bash
scrapeo watch https://ejemplo.com/precio \
  --selector ".price" --fields "p:.price" \
  --interval 120 --notify https://hooks.example.com/notify

# En otra terminal, mientras scan/crawl escriben --dashboard-state /tmp/progreso.json:
scrapeo dashboard --state /tmp/progreso.json --port 8765
```

### Logs JSON (stderr)

```bash
SCRAPEO_LOG_JSON=1 scrapeo scan https://example.com --max-pages 3
```

Cada línea es un objeto JSON con `ts`, `level`, `logger`, `msg`.

### Scraping de datos con paginación

```bash
# 1. Identificar el selector con DevTools del navegador
# 2. Probar extracción en una página
scrapeo extract https://tienda.com/productos \
  --selector ".product-card" \
  --fields "nombre:h3,precio:.price,url:a@href" \
  --limit 5

# 3. Crawl completo
scrapeo crawl https://tienda.com/productos \
  --selector ".product-card" \
  --fields "nombre:h3,precio:.price,url:a@href" \
  --pagination "a[aria-label='Next']@href" \
  --delay 1 \
  -o productos.jsonl
```

---

## Ayuda integrada

```bash
scrapeo --help
scrapeo scan --help
scrapeo extract --help
scrapeo crawl --help
scrapeo proxy --help
scrapeo proxy listen --help
scrapeo proxy session --help
scrapeo proxy analyze --help
scrapeo proxy diff --help
scrapeo proxy export-postman --help
scrapeo proxy replay --help
scrapeo proxy generate-config --help
scrapeo watch --help
scrapeo dashboard --help
```

## Autocompletado de shell (opcional)

```bash
scrapeo --install-completion
```

Sigue las instrucciones de Typer para tu shell (bash / zsh / fish).

---

## Códigos de salida

| Código | Significado |
|--------|-------------|
| `0` | Éxito |
| `2` | Comando no implementado o argumento inválido |
