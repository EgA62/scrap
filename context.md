# Contexto del proyecto: scrapeo (estilo nmap + modo proxy)

El modo proxy debe poder configurarse (dirección de escucha, proxy upstream, filtros y captura a JSONL) según lo descrito en este documento.

## Filosofía del proyecto
Construir una **herramienta CLI de scraping profesional** al estilo de **nmap**, **mitmproxy** y **Burp Suite**: instalable globalmente, sintaxis concisa, salida clara, y con capacidad de actuar como **proxy interceptor** para capturar y analizar tráfico HTTP/HTTPS.

```bash
# La visión completa:
scrapeo scan https://example.com -o results.json
scrapeo extract https://example.com/products --selector "div.product" 
scrapeo crawl https://example.com -w wordlist.txt
scrapeo proxy --listen 0.0.0.0:8080 --intercept --save traffic.jsonl  # NUEVO
```

## Modo PROXY (interceptor pasivo y activo)

### Concepto: Proxy HTTP/HTTPS transparente
Similar a **mitmproxy**, **Burp Suite** o **Fiddler**, scrapeo puede actuar como proxy intermediario para:

1. **Capturar tráfico** de navegadores/apps hacia cualquier sitio
2. **Interceptar y modificar** requests/responses en tiempo real
3. **Extraer automáticamente** datos del tráfico capturado
4. **Generar configuraciones** de scraping basadas en tráfico observado
5. **Replay attacks** repitiendo requests capturadas

### Casos de uso del modo proxy

#### Caso 1: Ingeniería inversa de SPAs/APIs
```bash
# Escenario: Una SPA (React/Vue) que carga datos via fetch/XHR
# Sin proxy: Difícil saber qué endpoints llama y con qué parámetros
# Con proxy: Capturas automáticamente todas las llamadas API

# 1. Iniciar proxy
scrapeo proxy --listen 127.0.0.1:8080 --save api-calls.jsonl

# 2. Configurar navegador para usar proxy 127.0.0.1:8080

# 3. Navegar por el sitio normalmente

# 4. scrapeo captura TODO:
#    - Headers (auth tokens, cookies)
#    - Query params
#    - POST bodies
#    - Responses JSON/XML

# 5. Analizar lo capturado
scrapeo proxy analyze api-calls.jsonl --extract-endpoints
# Output:
# [+] Found 15 unique API endpoints:
#     POST https://api.example.com/v2/auth/login
#     GET  https://api.example.com/v2/products?page={n}&sort={field}
#     GET  https://api.example.com/v2/products/{id}
#     ...

# 6. Auto-generar config de scraping
scrapeo proxy generate-config api-calls.jsonl -o scraper-config.yaml
```

#### Caso 2: Capturar autenticación compleja
```bash
# Escenario: Login con OAuth, JWT, CSRF tokens, multi-step auth

# 1. Proxy en modo intercept
scrapeo proxy --listen 8080 --intercept --filter "*/login*"

# 2. Realizar login manualmente en navegador

# 3. scrapeo captura:
#    - CSRF token del formulario
#    - Cookies de sesión
#    - JWT token en response
#    - Refresh token flow

# 4. Exportar sesión autenticada
scrapeo proxy export-session api-calls.jsonl -o session.json

# 5. Usar sesión en scraping
scrapeo extract https://api.example.com/private/data \
  --session session.json \
  --selector "..."
```

#### Caso 3: Debugging y testing de scrapers
```bash
# Escenario: Tu scraper falla, quieres ver qué está enviando realmente

# 1. Proxy en modo passthrough + logging
scrapeo proxy --listen 8080 --passthrough --verbose

# 2. Configurar tu scraper para usar el proxy
export HTTP_PROXY=http://127.0.0.1:8080
export HTTPS_PROXY=http://127.0.0.1:8080
python mi_scraper.py

# 3. scrapeo muestra en tiempo real:
#    [→] GET https://example.com/products
#        User-Agent: MyScraper/1.0
#        Accept: application/json
#    [←] 403 Forbidden
#        X-Blocked: Bot detected
#    
#    [!] Posible causa: User-Agent sospechoso
```

## Arquitectura del modo proxy

### Dos modos de operación

#### Modo 1: LISTEN (servidor proxy)
```bash
scrapeo proxy [opciones]

Opciones principales:
  --listen <addr:port>      Dirección de escucha (default: 127.0.0.1:8080)
  --cert <file>             Certificado SSL para HTTPS (auto-genera si no existe)
  --save <file>             Guardar tráfico en archivo (JSONL)
  --intercept               Modo interactivo (pausa requests para editarlos)
  --passthrough             Modo transparente (solo logging, sin modificar)
  --filter <pattern>        Capturar solo URLs que coincidan (regex)
  --extract <selectors>     Auto-extraer datos del tráfico
  --replay <file>           Replay de requests capturadas previamente
```

#### Modo 2: FORWARD (proxy upstream)
```bash
# scrapeo actúa como cliente, forwarding a otro proxy
scrapeo scan https://example.com --proxy http://127.0.0.1:8080

# Útil para:
# - Usar proxies comerciales (Bright Data, Oxylabs)
# - Rotación de IPs
# - Pasar por Tor/VPN
# - Chain proxies
```

### Funcionalidades del proxy

#### 1. Captura de tráfico (estilo tcpdump para HTTP)
```bash
scrapeo proxy --listen 8080 --save traffic.jsonl --verbose

# Output en consola (tiempo real):
┌─────────────────────────────────────────────────────────────────────────
│ 20:45:23.145 → GET https://api.example.com/v1/products?page=1
│ Headers:
│   Authorization: Bearer eyJhbGc...
│   User-Agent: Mozilla/5.0 (X11; Linux x86_64)
│   Accept: application/json
├─────────────────────────────────────────────────────────────────────────
│ 20:45:23.387 ← 200 OK (242ms)
│ Content-Type: application/json
│ Size: 15.3 KB
│ Body preview:
│   {"products": [{"id": 1, "name": "Product A", "price": 29.99}, ...]}
└─────────────────────────────────────────────────────────────────────────
```

#### 2. Intercepción interactiva (estilo Burp Suite)
```bash
scrapeo proxy --listen 8080 --intercept

# Cuando llega una request, se pausa:
┌─────────────────────────────────────────────────────────────────────────
│ INTERCEPTED REQUEST
│ 
│ POST https://api.example.com/v1/auth/login
│ Content-Type: application/json
│ 
│ {"username": "user@example.com", "password": "secret123"}
│ 
│ Actions:
│   [f] Forward (enviar sin cambios)
│   [e] Edit (modificar request)
│   [d] Drop (cancelar request)
│   [r] Repeat (enviar múltiples veces)
└─────────────────────────────────────────────────────────────────────────
> _
```

#### 3. Extracción automática desde tráfico
```bash
# Extraer datos mientras el proxy está activo
scrapeo proxy --listen 8080 \
  --extract "response.json.products[].{name,price,id}" \
  --save-extracted products.json

# Cada vez que pasa un response con JSON que coincide,
# se extraen los campos y se guardan automáticamente
```

#### 4. Generación de configuración de scraping
```bash
# Después de capturar tráfico, generar config
scrapeo proxy analyze traffic.jsonl --generate-config

# Output: scraper-config.yaml
endpoints:
  - url: "https://api.example.com/v1/products"
    method: GET
    params:
      page: "{1..10}"
      sort: "price_asc"
    headers:
      Authorization: "Bearer ${TOKEN}"
    extract:
      - field: "name"
        selector: "json.products[].name"
      - field: "price"
        selector: "json.products[].price"
```

#### 5. Request replay (repetir tráfico capturado)
```bash
# Capturar sesión de navegación
scrapeo proxy --listen 8080 --save session.jsonl

# Días después, replicar exactamente esa sesión
scrapeo proxy replay session.jsonl \
  --speed 1.5x \
  --replace-tokens \
  --save-responses responses/

# Útil para:
# - Testing de regresión
# - Validar que la estructura del sitio no cambió
# - Load testing con tráfico real
```

## Comandos del modo proxy

### Sintaxis completa
```bash
scrapeo proxy <subcommand> [opciones]

Subcommands:
  listen          Iniciar servidor proxy
  analyze         Analizar tráfico capturado
  replay          Re-ejecutar requests capturadas
  export          Exportar datos del tráfico
  generate-config Auto-generar configuración de scraping
  certificate     Gestionar certificados SSL

Ejemplos:
  scrapeo proxy listen --listen 8080
  scrapeo proxy analyze traffic.jsonl --stats
  scrapeo proxy replay traffic.jsonl --filter "*/api/*"
  scrapeo proxy export traffic.jsonl --format har
  scrapeo proxy generate-config traffic.jsonl -o config.yaml
  scrapeo proxy certificate --install  # Instalar CA cert en sistema
```

### Opciones detalladas del modo LISTEN

```bash
scrapeo proxy listen [opciones]

Network:
  --listen <addr:port>           Dirección:puerto (default: 127.0.0.1:8080)
  --listen-https <addr:port>     Puerto SSL separado (requiere --cert)
  --cert <file>                  Certificado SSL (auto-genera si no existe)
  --upstream-proxy <url>         Proxy upstream (chain proxies)

Capture:
  --save <file>                  Guardar tráfico (JSONL/HAR/PCAP)
  --save-format <fmt>            Formato: jsonl|har|pcap (default: jsonl)
  --filter <pattern>             Regex para URLs a capturar
  --exclude <pattern>            Regex para URLs a ignorar
  --max-size <bytes>             Máximo tamaño de body a guardar

Mode:
  --passthrough                  Solo logging (no modificar tráfico)
  --intercept                    Modo interactivo (pausar requests)
  --intercept-requests           Solo interceptar requests
  --intercept-responses          Solo interceptar responses
  --auto-extract <config>        Auto-extraer datos según config

Modification:
  --modify-headers <file>        Agregar/cambiar headers (YAML)
  --inject-js <file>             Inyectar JS en responses HTML
  --block <pattern>              Bloquear requests que coincidan
  --throttle <ms>                Delay artificial por request

Output:
  -v, --verbose                  Mostrar requests/responses en consola
  -vv                            Mostrar headers + body preview
  -vvv                           Mostrar todo (incluso binarios)
  --quiet                        Solo errores
  --format <style>               Estilo de output: table|json|compact

Security:
  --allow-hosts <list>           Solo permitir estos hosts (whitelist)
  --block-hosts <list>           Bloquear estos hosts (blacklist)
  --strip-cookies                Remover cookies de requests
  --strip-auth                   Remover headers de autenticación
```

## Implementación técnica del proxy

### Stack recomendado para proxy

```toml
[tool.poetry.dependencies]
# Opción 1: mitmproxy como biblioteca
mitmproxy = "^10.2"              # Proxy completo, pero pesado

# Opción 2: proxy custom con mitmproxy.io
mitm = "^1.0"                    # Core de mitmproxy, más liviano

# Opción 3: proxy desde cero (más control)
h11 = "^0.14"                    # HTTP/1.1 state machine
h2 = "^4.1"                      # HTTP/2
hyper-h2 = "^4.1"                # HTTP/2 server
trio = "^0.24"                   # Async I/O (alternativa a asyncio)
wsproto = "^1.2"                 # WebSocket support

# TLS/SSL
cryptography = "^42.0"           # Generar certificados on-the-fly
trustme = "^1.1"                 # CA cert generation

# Parsing y análisis
httptools = "^0.6"               # Fast HTTP parsing
har-dump = "^1.1"                # HAR format export
```

### Arquitectura del proxy

```
scrapeo/
└── proxy/
    ├── __init__.py
    ├── server.py              # Servidor proxy principal
    ├── handler.py             # Request/response handler
    ├── interceptor.py         # Lógica de intercepción interactiva
    ├── capture.py             # Captura y storage de tráfico
    ├── modifier.py            # Modificación de requests/responses
    ├── tls/
    │   ├── cert_generator.py  # Auto-generación de certs
    │   └── ca_manager.py      # Gestión de CA cert
    ├── export/
    │   ├── har.py             # Exportar a HAR format
    │   ├── jsonl.py           # Exportar a JSONL
    │   └── pcap.py            # Exportar a PCAP (opcional)
    ├── analyzer/
    │   ├── patterns.py        # Detectar patterns en tráfico
    │   ├── endpoints.py       # Extraer endpoints únicos
    │   └── auth.py            # Detectar flows de autenticación
    └── ui/
        ├── console.py         # TUI para modo intercept (Rich/Textual)
        └── replay.py          # Request replayer
```

### Ejemplo de implementación básica

```python
# scrapeo/proxy/server.py (esqueleto simplificado)

from mitmproxy import http
from mitmproxy.tools.main import mitmdump
import asyncio
import json
from pathlib import Path
from rich.console import Console
from datetime import datetime

console = Console()

class TrafficCapture:
    """Addon de mitmproxy para capturar tráfico"""
    
    def __init__(self, save_file=None, filter_pattern=None, verbose=False):
        self.save_file = save_file
        self.filter_pattern = filter_pattern
        self.verbose = verbose
        self.traffic_log = []
        
    def request(self, flow: http.HTTPFlow):
        """Hook cuando llega un request"""
        if self.filter_pattern and not self._match_filter(flow.request.url):
            return
            
        if self.verbose:
            console.print(f"[cyan]→[/cyan] {flow.request.method} {flow.request.url}")
            
    def response(self, flow: http.HTTPFlow):
        """Hook cuando llega una response"""
        if self.filter_pattern and not self._match_filter(flow.request.url):
            return
            
        # Capturar datos
        traffic_entry = {
            "timestamp": datetime.now().isoformat(),
            "request": {
                "method": flow.request.method,
                "url": flow.request.url,
                "headers": dict(flow.request.headers),
                "body": flow.request.text if flow.request.text else None
            },
            "response": {
                "status": flow.response.status_code,
                "headers": dict(flow.response.headers),
                "body": flow.response.text[:1000] if flow.response.text else None,  # Preview
                "size": len(flow.response.content)
            },
            "timing": {
                "duration_ms": flow.response.timestamp_end - flow.request.timestamp_start
            }
        }
        
        if self.verbose:
            console.print(
                f"[green]←[/green] {flow.response.status_code} "
                f"({traffic_entry['timing']['duration_ms']:.0f}ms)"
            )
            
        self.traffic_log.append(traffic_entry)
        
        # Guardar a disco incrementalmente
        if self.save_file:
            with open(self.save_file, 'a') as f:
                f.write(json.dumps(traffic_entry) + '\n')
                
    def _match_filter(self, url: str) -> bool:
        import re
        return re.search(self.filter_pattern, url) is not None

def start_proxy(listen_addr="127.0.0.1", port=8080, **kwargs):
    """Iniciar servidor proxy"""
    
    # Configurar addon
    addon = TrafficCapture(
        save_file=kwargs.get('save'),
        filter_pattern=kwargs.get('filter'),
        verbose=kwargs.get('verbose', False)
    )
    
    # Iniciar mitmproxy
    console.print(f"[bold green]Starting proxy on {listen_addr}:{port}[/bold green]")
    console.print(f"Configure your browser/app to use: http://{listen_addr}:{port}")
    console.print(f"Press Ctrl+C to stop\n")
    
    mitmdump([
        "-s", __file__,  # Este script como addon
        "--listen-host", listen_addr,
        "--listen-port", str(port),
        "--ssl-insecure",  # Permitir certificados inválidos upstream
    ])
```

### TLS/SSL: Generar certificados on-the-fly

```python
# scrapeo/proxy/tls/cert_generator.py

from cryptography import x509
from cryptography.x509.oid import NameOID, ExtensionOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from datetime import datetime, timedelta
from pathlib import Path

class CertificateAuthority:
    """Gestiona CA cert para MITM"""
    
    def __init__(self, ca_dir: Path = Path.home() / ".scrapeo" / "certs"):
        self.ca_dir = ca_dir
        self.ca_dir.mkdir(parents=True, exist_ok=True)
        self.ca_key_path = ca_dir / "ca-key.pem"
        self.ca_cert_path = ca_dir / "ca-cert.pem"
        
        if not self.ca_key_path.exists():
            self._generate_ca()
            
        self.ca_key = self._load_private_key(self.ca_key_path)
        self.ca_cert = self._load_certificate(self.ca_cert_path)
        
    def _generate_ca(self):
        """Generar CA root certificate"""
        # Generar key privada
        ca_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048
        )
        
        # Crear certificado
        subject = issuer = x509.Name([
            x509.NameAttribute(NameOID.COUNTRY_NAME, "US"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Scrapeo Proxy"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Scrapeo CA"),
        ])
        
        ca_cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.utcnow())
            .not_valid_after(datetime.utcnow() + timedelta(days=3650))
            .add_extension(
                x509.BasicConstraints(ca=True, path_length=None),
                critical=True
            )
            .sign(ca_key, hashes.SHA256())
        )
        
        # Guardar
        self.ca_key_path.write_bytes(
            ca_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            )
        )
        
        self.ca_cert_path.write_bytes(
            ca_cert.public_bytes(serialization.Encoding.PEM)
        )
        
        print(f"[+] CA certificate generated: {self.ca_cert_path}")
        print(f"[!] Install it in your browser/system to avoid SSL warnings")
        
    def generate_server_cert(self, hostname: str) -> tuple:
        """Generar certificado para un hostname específico"""
        # Generar key para el server
        server_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048
        )
        
        # Crear cert firmado por nuestra CA
        subject = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, hostname),
        ])
        
        server_cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(self.ca_cert.subject)
            .public_key(server_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.utcnow())
            .not_valid_after(datetime.utcnow() + timedelta(days=365))
            .add_extension(
                x509.SubjectAlternativeName([
                    x509.DNSName(hostname),
                ]),
                critical=False
            )
            .sign(self.ca_key, hashes.SHA256())
        )
        
        return server_key, server_cert
```

## Comandos específicos del proxy

### 1. Listen básico
```bash
# Proxy simple en localhost:8080
scrapeo proxy listen

# Proxy accesible desde red local
scrapeo proxy listen --listen 0.0.0.0:8080

# Con captura de tráfico
scrapeo proxy listen --save traffic.jsonl --verbose

# Solo capturar APIs
scrapeo proxy listen --filter "*/api/*" --save api-traffic.jsonl
```

### 2. Modo intercept (interactivo)
```bash
# Interceptar TODO
scrapeo proxy listen --intercept

# Interceptar solo requests a cierto dominio
scrapeo proxy listen --intercept --filter "*example.com*"

# Interceptar solo responses (dejar pasar requests)
scrapeo proxy listen --intercept-responses
```

### 3. Análisis de tráfico capturado
```bash
# Estadísticas generales
scrapeo proxy analyze traffic.jsonl --stats
# Output:
# Total requests: 1,234
# Unique endpoints: 45
# Status codes: 200 (1150), 404 (50), 500 (34)
# Total data transferred: 45.3 MB
# Avg response time: 234ms

# Listar todos los endpoints únicos
scrapeo proxy analyze traffic.jsonl --extract-endpoints
# Output:
# GET  https://api.example.com/v1/users
# POST https://api.example.com/v1/auth/login
# GET  https://api.example.com/v1/products?page={n}
# ...

# Detectar tokens/secrets en tráfico
scrapeo proxy analyze traffic.jsonl --find-secrets
# Output:
# [!] Found potential secrets:
#     Authorization: Bearer eyJhbGc...
#     X-API-Key: sk_live_abc123...
#     Set-Cookie: session=def456...

# Exportar a HAR (HTTP Archive)
scrapeo proxy analyze traffic.jsonl --export-har output.har
```

### 4. Auto-generación de config de scraping
```bash
# Generar config YAML basada en tráfico observado
scrapeo proxy generate-config traffic.jsonl -o config.yaml

# Con inferencia automática de paginación
scrapeo proxy generate-config traffic.jsonl --detect-pagination

# Incluir headers de autenticación
scrapeo proxy generate-config traffic.jsonl --include-auth
```

### 5. Replay de tráfico
```bash
# Replay simple (misma velocidad que se capturó)
scrapeo proxy replay traffic.jsonl

# Replay acelerado
scrapeo proxy replay traffic.jsonl --speed 5x

# Replay solo ciertos endpoints
scrapeo proxy replay traffic.jsonl --filter "*/api/products*"

# Replay con reemplazo de tokens (útil si expiraron)
scrapeo proxy replay traffic.jsonl \
  --replace "Authorization: Bearer OLD_TOKEN" \
  --with "Authorization: Bearer NEW_TOKEN"
```

### 6. Modificación de tráfico en tiempo real
```bash
# Inyectar headers personalizados
scrapeo proxy listen --modify-headers headers.yaml

# headers.yaml:
# add:
#   X-Custom-Header: "MyValue"
#   X-Debug: "true"
# remove:
#   - User-Agent
# replace:
#   Authorization: "Bearer NEW_TOKEN"

# Bloquear requests a trackers
scrapeo proxy listen \
  --block "*.google-analytics.com" \
  --block "*.facebook.com/tr/*"

# Throttling artificial (simular red lenta)
scrapeo proxy listen --throttle 500  # 500ms delay por request
```

## Integración proxy + scraping

### Workflow completo

```bash
# PASO 1: Ingeniería inversa con proxy
# Iniciar proxy y navegar manualmente por el sitio
scrapeo proxy listen --save discovery.jsonl --verbose

# Hacer login, buscar productos, agregar al carrito, etc.
# (navegador configurado para usar proxy 127.0.0.1:8080)

# PASO 2: Analizar tráfico capturado
scrapeo proxy analyze discovery.jsonl --extract-endpoints > endpoints.txt
scrapeo proxy analyze discovery.jsonl --find-secrets > secrets.txt

# PASO 3: Generar configuración de scraping
scrapeo proxy generate-config discovery.jsonl \
  --detect-pagination \
  --include-auth \
  -o scraper-config.yaml

# PASO 4: Ejecutar scraping con la config generada
scrapeo extract --config scraper-config.yaml -oJ products.json

# PASO 5: (Opcional) Validar que el scraping funciona
scrapeo proxy listen --save scraper-traffic.jsonl &
PROXY_PID=$!
scrapeo extract --config scraper-config.yaml --proxy http://127.0.0.1:8080
kill $PROXY_PID
diff discovery.jsonl scraper-traffic.jsonl  # Ver diferencias
```

## Instalación y setup del proxy

### Instalar certificado CA en el sistema

```bash
# Generar e instalar CA cert
scrapeo proxy certificate --generate
scrapeo proxy certificate --install

# Linux (Ubuntu/Debian):
# → Copia cert a /usr/local/share/ca-certificates/
# → Ejecuta update-ca-certificates

# macOS:
# → Importa a Keychain
# → Marca como confiable

# Windows:
# → Importa a "Trusted Root Certification Authorities"

# Firefox (usa su propio cert store):
scrapeo proxy certificate --install-firefox
```

### Configurar navegador para usar proxy

```bash
# Chrome/Chromium (launch con proxy):
google-chrome --proxy-server="http://127.0.0.1:8080"

# Firefox: Manual
# Settings → Network Settings → Manual proxy configuration
# HTTP Proxy: 127.0.0.1, Port: 8080
# [x] Also use this proxy for HTTPS

# curl:
curl -x http://127.0.0.1:8080 https://example.com

# Python requests:
export HTTP_PROXY=http://127.0.0.1:8080
export HTTPS_PROXY=http://127.0.0.1:8080
```

## Formato de output del proxy

### JSONL (línea por request/response)
```jsonl
{"timestamp":"2026-04-17T20:45:23.145Z","request":{"method":"GET","url":"https://api.example.com/v1/products?page=1","headers":{"Authorization":"Bearer eyJ...","User-Agent":"Mozilla/5.0..."}},"response":{"status":200,"headers":{"Content-Type":"application/json"},"body":"{\"products\":[...]}","size":15234},"timing":{"duration_ms":242}}
{"timestamp":"2026-04-17T20:45:24.891Z","request":{"method":"POST","url":"https://api.example.com/v1/cart/add","headers":{...},"body":"{\"product_id\":123}"},"response":{"status":201,"headers":{...},"body":"{\"cart_id\":\"abc\"}","size":87},"timing":{"duration_ms":156}}
```

### HAR (HTTP Archive format - compatible con Chrome DevTools)
```json
{
  "log": {
    "version": "1.2",
    "creator": {"name": "scrapeo", "version": "1.0.0"},
    "entries": [
      {
        "startedDateTime": "2026-04-17T20:45:23.145Z",
        "time": 242,
        "request": {
          "method": "GET",
          "url": "https://api.example.com/v1/products",
          "headers": [...]
        },
        "response": {
          "status": 200,
          "statusText": "OK",
          "headers": [...],
          "content": {...}
        }
      }
    ]
  }
}
```

## Próximos pasos - Implementación del proxy

### Semana 1: Proxy básico
```bash
# Decisión de stack
# Opción recomendada: usar mitmproxy como biblioteca
poetry add mitmproxy rich

# Crear estructura
mkdir -p scrapeo/proxy/{tls,export,analyzer,ui}
touch scrapeo/proxy/{server,handler,capture}.py
```

### Semana 2: Funcionalidad core
- [ ] Servidor proxy HTTP básico (sin TLS)
- [ ] Captura de requests/responses a JSONL
- [ ] Output con Rich (tabla de requests)
- [ ] Comando `scrapeo proxy listen`

### Semana 3: TLS/HTTPS
- [ ] Auto-generación de CA cert
- [ ] Generación de certs por hostname
- [ ] Instrucciones de instalación del CA
- [ ] HTTPS interception funcionando

### Semana 4: Análisis y export
- [ ] `scrapeo proxy analyze` (stats, endpoints)
- [ ] Exportar a HAR format
- [ ] Auto-detección de APIs REST/GraphQL
- [ ] Extracción de tokens/cookies

### Semana 5: Intercepción interactiva
- [ ] TUI con Textual/Rich
- [ ] Pausar requests
- [ ] Editar requests/responses
- [ ] Replay individual

### Semana 6: Auto-generación de configs
- [ ] Detectar patterns de paginación
- [ ] Inferir selectores JSON/HTML
- [ ] Generar `scraper-config.yaml`
- [ ] Testing end-to-end

---

**¿Te parece bien este approach del proxy?** Puedo ayudarte a:
1. Implementar el servidor proxy básico (código inicial)
2. Crear el sistema de certificados TLS
3. Diseñar el formato JSONL para captura
4. Implementar el analizador de tráfico

¿Por dónde quieres empezar?