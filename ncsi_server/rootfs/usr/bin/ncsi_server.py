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

import ipaddress
import json
from concurrent.futures import ThreadPoolExecutor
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

OPTIONS_PATH = Path("/data/options.json")
ADDON_VERSION = "1.3.0"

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
    with OPTIONS_PATH.open(encoding="utf-8") as f:
        options = json.load(f)
    if not isinstance(options, dict):
        raise ValueError("Configuração inválida")
    limits = {"interval_seconds": (10, 3600), "timeout_ms": (200, 10000),
              "max_size_mb": (1, 50), "retention_days": (1, 30)}
    for key, default in defaults.items():
        value = options.get(key, default)
        if key == "allowed_subnet_v6" and value is None:
            value = ""
        if type(value) is not type(default):
            raise ValueError(key)
        if isinstance(default, dict):
            for field, initial in default.items():
                item = value.get(field, initial)
                if type(item) is not type(initial):
                    raise ValueError(field)
                if field in limits:
                    low, high = limits[field]
                    if not low <= item <= high:
                        raise ValueError(field)
                default[field] = item
        else:
            defaults[key] = value
    for key, family in (("allowed_subnet", 4), ("allowed_subnet_v6", 6)):
        cidr = defaults[key]
        if cidr and ipaddress.ip_network(cidr, strict=False).version != family:
            raise ValueError(key)
    return defaults


CONFIG = None  # carregada antes de abrir as portas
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
        except OSError as exc:
            log_line(f"Falha ao remover {f.name}: {exc}", "WARN")


def cleanup_loop():
    while True:
        cleanup_old_logs()
        time.sleep(3600)


def initial_state():
    return dict(available=False, ipv4=False, ipv6=False, last_check=None,
                targets=[], duration_ms=None, last_success=None,
                consecutive_failures=0, offline_since=None)


_internet_state = initial_state()
_internet_lock = threading.Lock()
_recheck = threading.Event()
_publish = threading.Event()


def tcp_check(ip, port, timeout_ms):
    try:
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.settimeout(timeout_ms / 1000)
            s.connect((ip, port))
            return True
    except Exception:
        return False


def probe(target, timeout):
    ip, port, name, v6 = target
    start = time.monotonic()
    ok = tcp_check(ip, port, timeout)
    elapsed = round((time.monotonic() - start) * 1000, 2)
    return dict(ip=ip, name=name, family="ipv6" if v6 else "ipv4",
                online=ok, latency_ms=elapsed if ok else None)


def update_internet_status(config):
    cfg = config["internet_check"]
    targets = [t for t in INTERNET_TARGETS if not t[3] or config["features"]["ipv6"]]
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        results = list(pool.map(lambda t: probe(t, cfg["timeout_ms"]), targets))
    duration = round((time.monotonic() - start) * 1000, 2)
    combine = all if cfg["require_all_targets"] else any

    def family_ok(family):
        values = [t["online"] for t in results if t["family"] == family]
        return bool(values) and combine(values)

    ok = combine(t["online"] for t in results)
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with _internet_lock:
        if config is not CONFIG:
            return
        state = _internet_state
        failures = 0 if ok else state["consecutive_failures"] + 1
        # Confirma uma queda em 2s sem atrasar a primeira leitura ou a recuperação.
        retry = not ok and state["available"] and failures == 1
        state.update(available=ok or retry, ipv4=family_ok("ipv4"), ipv6=family_ok("ipv6"),
                     last_check=now, targets=results, duration_ms=duration,
                     consecutive_failures=failures)
        if ok:
            state.update(last_success=now, offline_since=None)
        elif state["offline_since"] is None:
            state["offline_since"] = time.monotonic()
    status = "confirmando queda" if retry else ("ONLINE" if ok else "OFFLINE")
    log_line(f"Checagem de internet: {status} ({duration} ms)")
    if config["publish_sensors"] and SUPERVISOR_TOKEN:
        _publish.set()
    return retry


def internet_snapshot():
    with _internet_lock:
        state = dict(_internet_state)
        config = CONFIG
    cfg = config["internet_check"]
    enabled = config["features"]["internet_check"]
    since = state.pop("offline_since")
    state.update(enabled=enabled, check_interval_seconds=cfg["interval_seconds"],
                 require_all_targets=cfg["require_all_targets"],
                 downtime_seconds=int(time.monotonic() - since)
                 if since is not None and not state["available"] else 0)
    if not enabled:
        state.update(available=True, ipv4=None, ipv6=None)
    return state


_stats_lock = threading.Lock()
_stats = {
    "total": 0,
    "connecttest": 0,
    "ncsi": 0,
    "android": 0,
    "health": 0,
    "redirect": 0,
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
        _recheck.clear()
        config = CONFIG
        if not config["features"]["internet_check"]:
            _recheck.wait()
            continue
        delay = config["internet_check"]["interval_seconds"]
        try:
            if update_internet_status(config):
                delay = 2
        except Exception as e:
            log_line(f"Erro na checagem de internet: {e}", "ERROR")
        _recheck.wait(delay)


def sensor_loop():
    while True:
        _publish.wait()
        _publish.clear()
        config = CONFIG
        data = internet_snapshot()
        if not data["enabled"] or not data["last_check"] or not config["publish_sensors"]:
            continue
        for key, suffix in (("available", ""), ("ipv4", "_ipv4"), ("ipv6", "_ipv6")):
            if config is not CONFIG or _publish.is_set():
                break
            if key == "ipv6" and not config["features"]["ipv6"]:
                continue
            attrs = {"friendly_name": "NCSI Internet" + suffix.replace("_ipv", " IPv"),
                     "device_class": "connectivity"}
            if not suffix:
                attrs.update(data, requests=get_stats_snapshot())
            try:
                publish_sensor("sensor.ncsi_internet" + suffix,
                               "on" if data[key] else "off", attrs)
            except Exception as exc:
                log_line(f"Falha ao publicar sensor {key}: {exc}", "WARN")


def publish_sensor(entity_id, state, attributes):
    if not SUPERVISOR_TOKEN:
        return
    url = f"{SUPERVISOR_API}{entity_id}"
    payload = json.dumps({"state": state, "attributes": attributes}).encode()
    req = urllib.request.Request(url, data=payload, method="POST", headers={
        "Authorization": f"Bearer {SUPERVISOR_TOKEN}",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=5):
        pass


def ip_allowed(client_ip: str) -> bool:
    config = CONFIG
    if not config["features"]["subnet_filter"]:
        return True
    try:
        addr = ipaddress.ip_address(client_ip)
    except ValueError:
        return False

    cidr = config["allowed_subnet_v6"] if addr.version == 6 else config["allowed_subnet"]
    if not cidr:
        return False
    try:
        return addr in ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        log_line(f"CIDR invalido: {cidr}", "WARN")
        return False


# ---------------------------------------------------------------------------
# Payload do /health
# ---------------------------------------------------------------------------

def build_health_payload() -> bytes:
    uptime = datetime.now() - START_TIME
    uptime_seconds = int(uptime.total_seconds())

    payload = {
        "status": "ok",
        "version": ADDON_VERSION,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "uptime_seconds": uptime_seconds,
        "uptime_human": str(timedelta(seconds=uptime_seconds)),
        "internet": internet_snapshot(),
        "features": dict(CONFIG["features"]),
        "requests": get_stats_snapshot(),
    }

    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------

class NCSIHandler(BaseHTTPRequestHandler):
    server_version = f"NCSI-Addon/{ADDON_VERSION}"
    timeout = 10
    protocol_version = "HTTP/1.1"

    def _client_ip(self):
        return self.client_address[0]

    def _send(self, body: bytes, status=200, content_type="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if status != 204:
            self.send_header("Content-Length", str(len(body)))
        if status == 405:
            self.send_header("Allow", "GET, HEAD")
            self.send_header("Connection", "close")
            self.close_connection = True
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

        local_health = path == "/health" and ipaddress.ip_address(client_ip).is_loopback
        if not local_health and not ip_allowed(client_ip):
            bump_stat("forbidden")
            self._send(b"Forbidden", 403)
            log_request(client_ip, self.command, path, 403, "fora da subnet", level="WARN")
            return

        internet_ok = internet_snapshot()["available"]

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
            bump_stat("redirect")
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

    def __getattr__(self, name):
        # BaseHTTPRequestHandler procura do_<método> e enviaria 501 por padrão.
        if name.startswith("do_"):
            return self._handle
        raise AttributeError(name)

    def log_message(self, fmt, *args):
        pass  # log já é feito manualmente em log_line()


# ---------------------------------------------------------------------------
# Configuração e inicialização
# ---------------------------------------------------------------------------

def apply_config(new):
    global CONFIG, _internet_state
    with _internet_lock:
        old = CONFIG
        if new == old:
            return
        if old is None or any(old["features"][k] != new["features"][k]
                              for k in ("internet_check", "ipv6")) or (
                old["internet_check"]["require_all_targets"] != new["internet_check"]["require_all_targets"]):
            _internet_state = initial_state()
        CONFIG = new
    _recheck.set()


def reload_config_loop():
    previous = None
    while True:
        time.sleep(3)
        try:
            info = OPTIONS_PATH.stat()
            stamp = (info.st_ino, info.st_mtime_ns, info.st_size)
            if stamp == previous:
                continue
            new = load_options()
            previous = stamp
            if new != CONFIG:
                apply_config(new)
                log_line("Configuração recarregada")
        except (OSError, ValueError) as exc:
            log_line(f"Configuração anterior mantida: {exc}", "WARN")


class IPv6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        super().server_bind()


def main():
    try:
        apply_config(load_options())
        server = ThreadingHTTPServer(("0.0.0.0", 80), NCSIHandler)
    except (OSError, ValueError) as exc:
        sys.exit(f"Erro na configuração ou na abertura da porta 80: {exc}")
    try:
        ipv6 = IPv6Server(("::", 80), NCSIHandler)
    except OSError as exc:
        log_line(f"HTTP IPv6 indisponível: {exc}", "WARN")
    else:
        threading.Thread(target=ipv6.serve_forever, daemon=True).start()
    for task in (cleanup_loop, sensor_loop, internet_check_loop, reload_config_loop):
        threading.Thread(target=task, daemon=True).start()
    log_line(f"NCSI {ADDON_VERSION} escutando na porta 80")
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
