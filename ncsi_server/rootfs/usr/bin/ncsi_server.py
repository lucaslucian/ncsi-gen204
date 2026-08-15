#!/usr/bin/env python3
"""
Add-on Home Assistant: servidor NCSI (Windows), generate_204 (Android) e
checagem real de internet via Google/Cloudflare (IPv4 + IPv6).

Configuração vem de /data/options.json (preenchido pelo HA a partir da
tela de opções do add-on, ver config.yaml).

Publica sensores no Home Assistant via API do Supervisor:
  sensor.ncsi_internet        (on/off)
  sensor.ncsi_internet_ipv4   (on/off)
  sensor.ncsi_internet_ipv6   (on/off)
"""

import json
import logging
import os
import socket
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import urllib.request
import urllib.error

OPTIONS_PATH = Path("/data/options.json")
ADDON_VERSION = "1.2.2"

LOG_DIR = Path("/data")
SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN")
SUPERVISOR_API = "http://supervisor/core/api/states/"

START_TIME = datetime.now()

INTERNET_TARGETS = [
    ("8.8.8.8", 443, "Google (v4)", False),
    ("8.8.4.4", 443, "Google secundario (v4)", False),
    ("1.1.1.1", 443, "Cloudflare (v4)", False),
    ("1.0.0.1", 443, "Cloudflare secundario (v4)", False),
    ("2001:4860:4860::8888", 443, "Google (v6)", True),
    ("2606:4700:4700::1111", 443, "Cloudflare (v6)", True),
]

CONNECT_TEST_BODY = b"Microsoft Connect Test"
NCSI_BODY = b"Microsoft NCSI"
NO_INTERNET_BODY = b"No Internet"


def load_options():
    defaults = {
        "allowed_subnet": "10.0.0.0/24",
        "allowed_subnet_v6": "",
        "features": {
            "subnet_filter": False,
            "internet_check": True,
            "android_check": True,
            "ipv6": True,
        },
        "internet_check": {
            "interval_seconds": 60,
            "timeout_ms": 1500,
            "require_all_targets": False,
        },
        "logging": {"max_size_mb": 1, "retention_days": 3, "verbose_requests": True},
        "publish_sensors": True,
    }
    if OPTIONS_PATH.exists():
        try:
            with open(OPTIONS_PATH) as f:
                user_opts = json.load(f)
            defaults.update(user_opts)
        except Exception as e:
            logging.error("Erro ao ler options.json: %s", e)
    return defaults


CONFIG = load_options()

# ---------------------------------------------------------------------------
# Log em arquivo: diario, rotacao por tamanho, retencao de N dias
# ---------------------------------------------------------------------------

logger = logging.getLogger("ncsi")
logger.setLevel(logging.INFO)
console_handler = logging.StreamHandler()
console_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logger.addHandler(console_handler)


def get_log_path():
    date_part = datetime.now().strftime("%Y-%m-%d")
    max_bytes = CONFIG["logging"]["max_size_mb"] * 1024 * 1024
    base = LOG_DIR / f"ncsi_{date_part}.log"
    if not base.exists() or base.stat().st_size < max_bytes:
        return base
    i = 2
    while True:
        candidate = LOG_DIR / f"ncsi_{date_part}_{i}.log"
        if not candidate.exists() or candidate.stat().st_size < max_bytes:
            return candidate
        i += 1


_log_lock = threading.Lock()


_LOG_LEVEL_METHODS = {
    "INFO": "info",
    "WARN": "warning",
    "WARNING": "warning",
    "ERROR": "error",
    "DEBUG": "debug",
    "CRITICAL": "critical",
}


def log_line(msg, level="INFO"):
    method_name = _LOG_LEVEL_METHODS.get(level.upper(), "info")
    getattr(logger, method_name)(msg)
    with _log_lock:
        try:
            with open(get_log_path(), "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} [{level}] {msg}\n")
        except Exception as e:
            logger.error("Falha ao escrever log: %s", e)


def log_request(client_ip, method, path, status, note="", level="INFO"):
    """
    Log de uma requisição HTTP individual, respeitando
    logging.verbose_requests:
      - true  (padrão): loga toda requisição, como hoje.
      - false: só loga requisições com level != INFO (ou seja, os
        casos já marcados como WARN/ERROR no código: 403, 404, 405,
        503, e qualquer erro inesperado). Respostas normais/esperadas
        (200, 204 para rotas conhecidas) deixam de gerar log.
    """
    verbose = CONFIG["logging"].get("verbose_requests", True)
    if not verbose and level.upper() == "INFO":
        return
    suffix = f" ({note})" if note else ""
    log_line(f"[{client_ip}] {method} {path} -> {status}{suffix}", level)


def cleanup_old_logs():
    retention_days = CONFIG["logging"]["retention_days"]
    cutoff = datetime.now().date() - timedelta(days=retention_days)
    for f in LOG_DIR.glob("ncsi_*.log"):
        try:
            date_str = f.name.split("_")[1].split(".")[0]
            file_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            if file_date < cutoff:
                f.unlink()
                log_line(f"Log antigo removido: {f.name}")
        except (IndexError, ValueError):
            continue


# ---------------------------------------------------------------------------
# Checagem real de internet (cache por internet_check.interval_seconds)
# ---------------------------------------------------------------------------

_internet_state = {
    "available": True,
    "ipv4": True,
    "ipv6": True,
    "last_check": None,
    "detail": [],
}
_internet_lock = threading.Lock()


def tcp_check(ip, port, timeout_ms):
    try:
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.settimeout(timeout_ms / 1000)
            s.connect((ip, port))
            return True
    except Exception:
        return False


def update_internet_status():
    cfg = CONFIG["internet_check"]
    ipv6_enabled = CONFIG["features"]["ipv6"]

    results = []
    for ip, port, name, is_v6 in INTERNET_TARGETS:
        if is_v6 and not ipv6_enabled:
            continue  # features.ipv6=false -> nem testa os alvos IPv6
        ok = tcp_check(ip, port, cfg["timeout_ms"])
        results.append({"ip": ip, "name": name, "ok": ok, "is_v6": is_v6})

    v4_results = [r for r in results if not r["is_v6"]]
    v6_results = [r for r in results if r["is_v6"]]

    if cfg["require_all_targets"]:
        ipv4_ok = all(r["ok"] for r in v4_results) if v4_results else False
        ipv6_ok = all(r["ok"] for r in v6_results) if v6_results else False
        available = all(r["ok"] for r in results)
    else:
        ipv4_ok = any(r["ok"] for r in v4_results)
        ipv6_ok = any(r["ok"] for r in v6_results) if v6_results else False
        available = ipv4_ok or ipv6_ok

    with _internet_lock:
        _internet_state.update(
            available=available, ipv4=ipv4_ok, ipv6=ipv6_ok,
            last_check=datetime.now(), detail=results,
        )

    summary = ", ".join(f"{r['name']}={r['ok']}" for r in results)
    status = "ONLINE" if available else "OFFLINE"
    log_line(f"Checagem de internet: {status} (v4={ipv4_ok} v6={ipv6_ok}) [{summary}]")

    if CONFIG.get("publish_sensors", True) and SUPERVISOR_TOKEN:
        publish_sensor("sensor.ncsi_internet", "on" if available else "off",
                        {"friendly_name": "NCSI Internet", "device_class": "connectivity"})
        publish_sensor("sensor.ncsi_internet_ipv4", "on" if ipv4_ok else "off",
                        {"friendly_name": "NCSI Internet IPv4", "device_class": "connectivity"})
        if ipv6_enabled:
            publish_sensor("sensor.ncsi_internet_ipv6", "on" if ipv6_ok else "off",
                            {"friendly_name": "NCSI Internet IPv6", "device_class": "connectivity"})


def get_internet_available():
    if not CONFIG["features"]["internet_check"]:
        return True, True, True
    with _internet_lock:
        return _internet_state["available"], _internet_state["ipv4"], _internet_state["ipv6"]


# ---------------------------------------------------------------------------
# Contadores simples de requisições, para o /health
# ---------------------------------------------------------------------------

_stats_lock = threading.Lock()
_stats = {
    "total": 0,
    "connecttest": 0,
    "ncsi": 0,
    "android": 0,
    "health": 0,
    "forbidden": 0,
    "not_found": 0,
    "method_not_allowed": 0,
}


def bump_stat(key: str):
    with _stats_lock:
        _stats["total"] += 1
        if key in _stats:
            _stats[key] += 1


def get_stats_snapshot():
    with _stats_lock:
        return dict(_stats)


def internet_check_loop():
    while True:
        try:
            update_internet_status()
        except Exception as e:
            log_line(f"Erro na checagem de internet: {e}", "ERROR")
        time.sleep(CONFIG["internet_check"]["interval_seconds"])


# ---------------------------------------------------------------------------
# Publicacao de sensores via API do Supervisor
# ---------------------------------------------------------------------------

def publish_sensor(entity_id, state, attributes):
    if not SUPERVISOR_TOKEN:
        return
    url = f"{SUPERVISOR_API}{entity_id}"
    payload = json.dumps({"state": state, "attributes": attributes}).encode()
    req = urllib.request.Request(url, data=payload, method="POST", headers={
        "Authorization": f"Bearer {SUPERVISOR_TOKEN}",
        "Content-Type": "application/json",
    })
    try:
        urllib.request.urlopen(req, timeout=5)
    except urllib.error.URLError as e:
        log_line(f"Falha ao publicar sensor {entity_id}: {e}", "WARN")


# ---------------------------------------------------------------------------
# Filtro de subnet (IPv4/IPv6 genérico)
# ---------------------------------------------------------------------------

import ipaddress


def ip_allowed(client_ip: str) -> bool:
    if not CONFIG["features"]["subnet_filter"]:
        return True
    try:
        addr = ipaddress.ip_address(client_ip)
    except ValueError:
        return False

    cidr = CONFIG["allowed_subnet_v6"] if addr.version == 6 else CONFIG["allowed_subnet"]
    if not cidr:
        return True  # sem CIDR definido para essa familia -> nao filtra
    try:
        return addr in ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        log_line(f"CIDR invalido: {cidr}", "WARN")
        return False


# ---------------------------------------------------------------------------
# Payload do /health
# ---------------------------------------------------------------------------

def build_health_payload() -> bytes:
    internet_ok, ipv4_ok, ipv6_ok = get_internet_available()

    with _internet_lock:
        last_check = _internet_state["last_check"]
        targets = [
            {
                "name": t["name"],
                "ip": t["ip"],
                "family": "ipv6" if t["is_v6"] else "ipv4",
                "online": t["ok"],
            }
            for t in _internet_state["detail"]
        ]

    uptime = datetime.now() - START_TIME
    uptime_seconds = int(uptime.total_seconds())

    payload = {
        "status": "ok",
        "version": ADDON_VERSION,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "uptime_seconds": uptime_seconds,
        "uptime_human": str(timedelta(seconds=uptime_seconds)),
        "internet": {
            "enabled": CONFIG["features"]["internet_check"],
            "available": internet_ok,
            "ipv4": ipv4_ok,
            "ipv6": ipv6_ok,
            "last_check": last_check.isoformat(timespec="seconds") if last_check else None,
            "check_interval_seconds": CONFIG["internet_check"]["interval_seconds"],
            "require_all_targets": CONFIG["internet_check"]["require_all_targets"],
            "targets": targets,
        },
        "features": dict(CONFIG["features"]),
        "requests": get_stats_snapshot(),
    }

    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------

class NCSIHandler(BaseHTTPRequestHandler):
    server_version = "NCSI-Addon/1.0"
    protocol_version = "HTTP/1.1"

    def _client_ip(self):
        return self.client_address[0]

    def _send(self, body: bytes, status=200, content_type="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache, no-store")
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _handle(self):
        path = self.path.split("?", 1)[0].rstrip("/")
        client_ip = self._client_ip()

        if self.command not in ("GET", "HEAD"):
            bump_stat("method_not_allowed")
            self._send(b"Method Not Allowed", 405)
            log_request(client_ip, self.command, path, 405, level="WARN")
            return

        if not ip_allowed(client_ip):
            bump_stat("forbidden")
            self._send(b"Forbidden", 403)
            log_request(client_ip, self.command, path, 403, "fora da subnet", level="WARN")
            return

        internet_ok, _, _ = get_internet_available()

        if path in ("/connecttest.txt", "/ncsi/connecttest.txt"):
            bump_stat("connecttest")
            if internet_ok:
                self._send(CONNECT_TEST_BODY)
                log_request(client_ip, self.command, path, 200, "connecttest")
            else:
                self._send(NO_INTERNET_BODY, 503)
                log_request(client_ip, self.command, path, 503, "sem internet", level="WARN")

        elif path in ("/ncsi.txt", "/ncsi/ncsi.txt"):
            bump_stat("ncsi")
            if internet_ok:
                self._send(NCSI_BODY)
                log_request(client_ip, self.command, path, 200, "ncsi")
            else:
                self._send(NO_INTERNET_BODY, 503)
                log_request(client_ip, self.command, path, 503, "sem internet", level="WARN")

        elif path == "/redirect":
            self._send(b"", 204)
            log_request(client_ip, self.command, path, 204)

        elif CONFIG["features"]["android_check"] and path in ("/generate_204", "/gen_204"):
            bump_stat("android")
            if internet_ok:
                self._send(b"", 204)
                log_request(client_ip, self.command, path, 204, "android")
            else:
                self._send(NO_INTERNET_BODY, 503)
                log_request(client_ip, self.command, path, 503, "android, sem internet", level="WARN")

        elif path == "/health":
            # Sempre disponível, independente de qualquer feature flag:
            # é infraestrutura usada pelo HEALTHCHECK do Supervisor,
            # não uma função opcional (ver DOCS.md).
            bump_stat("health")
            body = build_health_payload()
            self._send(body, 200, content_type="application/json")
            log_request(client_ip, self.command, path, 200, "health")

        else:
            bump_stat("not_found")
            self._send(b"Not Found", 404)
            log_request(client_ip, self.command, path, 404, level="WARN")

    def do_GET(self):
        self._handle()

    def do_HEAD(self):
        self._handle()

    def log_message(self, fmt, *args):
        pass  # log já é feito manualmente em log_line()


# ---------------------------------------------------------------------------
# Checagem de porta ocupada, antes de tentar subir o servidor
# ---------------------------------------------------------------------------

def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    """True se já existe algo escutando nessa porta neste host."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex((host, port)) == 0


CONFIG_CHECK_SECONDS = 3  # intervalo do "polling" leve (só um stat(), não reparseia)


def reload_config_loop():
    """
    Observa /data/options.json e recarrega a config só quando o
    arquivo realmente muda, para que mudanças feitas na aba
    Configuração do add-on (ex: ligar/desligar
    logging.verbose_requests) tenham efeito sem precisar reiniciar o
    add-on manualmente.

    Em vez de reparsear o JSON inteiro em intervalo fixo, checa só o
    timestamp de modificação do arquivo (uma chamada stat(), quase
    grátis) a cada CONFIG_CHECK_SECONDS, e só lê/reparseia quando esse
    timestamp muda de verdade. Isso deixa a detecção rápida (poucos
    segundos) sem desperdiçar trabalho quando nada mudou.
    """
    global CONFIG
    last_mtime = None
    try:
        last_mtime = OPTIONS_PATH.stat().st_mtime
    except FileNotFoundError:
        pass

    while True:
        time.sleep(CONFIG_CHECK_SECONDS)
        try:
            current_mtime = OPTIONS_PATH.stat().st_mtime
        except FileNotFoundError:
            continue

        if current_mtime == last_mtime:
            continue  # arquivo nao mudou, nao vale a pena reparsear

        last_mtime = current_mtime
        try:
            new_config = load_options()
            if new_config != CONFIG:
                CONFIG = new_config
                log_line("Configuração recarregada (mudança detectada em options.json)")
        except Exception as e:
            log_line(f"Erro ao recarregar config: {e}", "ERROR")


def main():
    log_line("=== NCSI Add-on iniciado ===")
    log_line(
        f"Config: subnet_filter={CONFIG['features']['subnet_filter']} "
        f"internet_check={CONFIG['features']['internet_check']} "
        f"android_check={CONFIG['features']['android_check']} "
        f"ipv6={CONFIG['features']['ipv6']}"
    )

    cleanup_old_logs()

    # --- Checagem prévia: porta 80 já em uso? -----------------------------
    if is_port_in_use(80):
        log_line(
            "ERRO CRITICO: a porta 80 ja esta em uso por outro processo/add-on "
            "neste host. O NCSI Server precisa da porta 80 livre, pois o "
            "Windows sempre sonda nessa porta (nao ha como configurar outra "
            "no lado do cliente). Pare o servico/add-on que esta usando a "
            "porta 80 (ex: outro servidor web, proxy, ou add-on como "
            "'NGINX Proxy Manager') e reinicie este add-on.",
            "ERROR",
        )
        sys.exit(1)

    if CONFIG["features"]["internet_check"]:
        update_internet_status()
        threading.Thread(target=internet_check_loop, daemon=True).start()

    threading.Thread(
        target=lambda: (time.sleep(3600), cleanup_old_logs()),
        daemon=True,
    ).start()

    threading.Thread(target=reload_config_loop, daemon=True).start()

    # --- Bind real: mesmo com a checagem acima, uma corrida de outro ------
    # processo tomando a porta entre o check e o bind ainda e possivel.
    # Captura o erro aqui tambem para garantir que nunca sobe "quebrado".
    try:
        server = ThreadingHTTPServer(("0.0.0.0", 80), NCSIHandler)
    except OSError as e:
        log_line(
            f"ERRO CRITICO: falha ao iniciar o servidor na porta 80: {e}. "
            "Verifique se outro processo tomou a porta nesse instante e "
            "reinicie o add-on.",
            "ERROR",
        )
        sys.exit(1)

    log_line("Servidor NCSI escutando em 0.0.0.0:80")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log_line("Encerrando servidor...")
        server.shutdown()


if __name__ == "__main__":
    main()
