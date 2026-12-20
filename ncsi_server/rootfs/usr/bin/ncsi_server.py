#!/usr/bin/env python3
"""
Servidor de sondas HTTP e verificação de conectividade IPv4 e IPv6.

Configuração vem de /data/options.json (preenchido pelo HA a partir da
tela de opções do add-on, ver config.yaml).

Publica sensores no Home Assistant via API do Supervisor:
  sensor.ncsi_internet        (on/off)
  sensor.ncsi_internet_ipv4   (on/off)
  sensor.ncsi_internet_ipv6   (on/off)
"""

import http.client
import ipaddress
import re
from urllib.parse import urlsplit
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
ADDON_VERSION = "1.4.1"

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


# Opções adicionais são opcionais para instalações anteriores à 1.4.
PROBE_DEFAULTS = {
    "windows": True, "windows_legacy": True, "chromeos": True,
    "apple": False, "networkmanager": False, "ubuntu": False,
    "debian": False, "fedora": False, "arch": False, "firefox": False,
}

APPLE_BODY = b"<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>"
FIREFOX_BODY = (b'<meta http-equiv="refresh" '
                b'content="0;url=https://support.mozilla.org/kb/captive-portal"/>')
NM_BODY = b"NetworkManager is online"
NM_PROBES = {"networkmanager", "ubuntu", "debian", "fedora", "arch"}
FIREFOX_HOSTS = {"detectportal.firefox.com", "firefox-portal-detection.com"}
# Domínios conhecidos só atendem aos respectivos caminhos.
HOST_ROUTES = {
    "www.msftconnecttest.com": {"/connecttest.txt": "connecttest", "/redirect": "redirect"},
    "ipv6.msftconnecttest.com": {"/connecttest.txt": "connecttest", "/redirect": "redirect"},
    "www.msftncsi.com": {"/ncsi.txt": "ncsi"},
    "captive.apple.com": {"/hotspot-detect.html": "apple"},
    "connectivity-check.ubuntu.com": {"/": "ubuntu"},
    "network-test.debian.org": {"/nm": "debian"},
    "fedoraproject.org": {"/static/hotspot.txt": "fedora"},
    "ping.archlinux.org": {"/nm-check.txt": "arch"},
}
LOCAL_ROUTES = {
    "/connecttest.txt": "connecttest", "/ncsi/connecttest.txt": "connecttest",
    "/ncsi.txt": "ncsi", "/ncsi/ncsi.txt": "ncsi", "/redirect": "redirect",
    "/networkmanager": "networkmanager", "/static/hotspot.txt": "fedora",
}
BODIES = {
    "connecttest": CONNECT_TEST_BODY, "ncsi": NCSI_BODY, "apple": APPLE_BODY,
    "networkmanager": NM_BODY, "debian": NM_BODY, "arch": NM_BODY, "fedora": b"OK",
    "firefox_legacy": FIREFOX_BODY, "firefox_connectivity": b"success",
}


def match_probe(host, path, agent):
    if host in FIREFOX_HOSTS:
        return {"/generate_204": "firefox", "/canonical.html": "firefox_legacy",
                "/success.txt": "firefox_connectivity"}.get(path)
    if host in HOST_ROUTES:
        return HOST_ROUTES[host].get(path)
    if path in ("/generate_204", "/gen_204"):
        if host == "connectivitycheck.android.com":
            return "android"
        if any(marker in agent for marker in ("cros ", "chromeos", "shill")):
            return "chromeos"
        if host == "connectivitycheck.gstatic.com" and "android" not in agent:
            return "google_shared"
        return "android"
    if host in ("connectivitycheck.android.com", "connectivitycheck.gstatic.com"):
        return None
    return LOCAL_ROUTES.get(path)


def probe_enabled(probe, features):
    if probe == "google_shared":
        return features["android_check"] or features["chromeos"]
    if probe == "android":
        return features["android_check"]
    if probe in ("connecttest", "redirect"):
        return features["windows"]
    if probe == "ncsi":
        return features["windows_legacy"]
    if probe and probe.startswith("firefox"):
        return features["firefox"]
    return features.get(probe, False)


def parse_targets(value):
    if not value.strip():
        return INTERNET_TARGETS
    targets = []
    for raw in dict.fromkeys(part.strip() for part in value.split(",")):
        if len(targets) >= 12 or not raw or not raw.isascii() or any(c.isspace() for c in raw):
            raise ValueError("internet_check.targets")
        if "://" in raw:
            url = urlsplit(raw)
            if (url.scheme not in ("http", "https") or url.username is not None
                    or url.query or url.fragment or url.port == 0):
                raise ValueError("URL de teste inválida")
            addr = ipaddress.ip_address(url.hostname or "")
            port = url.port or (443 if url.scheme == "https" else 80)
        else:
            addr = ipaddress.ip_address(raw)
            port = 443
        targets.append((str(addr), port, raw, addr.version == 6))
    return targets


def load_options():
    defaults = {
        "allowed_subnet": "10.0.0.0/24",
        "allowed_subnet_v6": "",
        "features": {
            "subnet_filter": False,
            "internet_check": True,
            "android_check": True,
            **PROBE_DEFAULTS,
            "ipv6": True,
        },
        "internet_check": {
            "interval_seconds": 60,
            "timeout_ms": 1500,
            "require_all_targets": False,
            "targets": "",
        },
        "logging": {"max_size_mb": 1, "verbose_requests": True},
        "publish_sensors": True,
    }
    with OPTIONS_PATH.open(encoding="utf-8") as f:
        options = json.load(f)
    if not isinstance(options, dict):
        raise ValueError("Configuração inválida")
    limits = {"interval_seconds": (10, 3600), "timeout_ms": (200, 10000),
              "max_size_mb": (1, 50)}
    for key, default in defaults.items():
        if key not in options and key != "allowed_subnet_v6":
            raise ValueError(f"Campo ausente: {key}")
        value = options.get(key, default)
        if key == "allowed_subnet_v6" and value is None:
            value = ""
        if type(value) is not type(default):
            raise ValueError(key)
        if isinstance(default, dict):
            for field, initial in default.items():
                if (field not in value and field not in PROBE_DEFAULTS
                        and field not in ("targets", "verbose_requests")):
                    raise ValueError(f"Campo ausente: {key}.{field}")
                item = value.get(field, initial)
                if field == "targets" and item is None:
                    item = ""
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
    if defaults["features"]["internet_check"]:
        targets = parse_targets(defaults["internet_check"]["targets"])
        if not defaults["features"]["ipv6"] and all(t[3] for t in targets):
            raise ValueError("Nenhum destino IPv4 habilitado")
    return defaults


CONFIG = None  # carregada antes de abrir as portas
logger = logging.getLogger("ncsi")
logger.setLevel(logging.INFO)
console_handler = logging.StreamHandler()
console_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logger.addHandler(console_handler)


LOG_BUDGET = 50 * 1024 * 1024
_log_lock = threading.Lock()
_log_path = None
_log_bytes = 0
_LOG_PATTERN = re.compile(r"ncsi_\d{4}-\d{2}-\d{2}(?:T\d{4})?(?:_\d+)?\.log")


def append_log(line):
    global _log_path, _log_bytes
    prefix = datetime.now().strftime("ncsi_%Y-%m-%dT%H%M_")
    limit = CONFIG["logging"]["max_size_mb"] * 1024 * 1024
    if (_log_path is None or _log_path.parent != LOG_DIR
            or not _log_path.name.startswith(prefix)
            or _log_bytes + len(line) > LOG_BUDGET
            or (_log_path.exists() and _log_path.stat().st_size + len(line) > limit)):
        prune_logs(len(line))
        _log_path = LOG_DIR / f"{prefix}{time.time_ns()}.log"
    with _log_path.open("ab") as f:
        _log_bytes += f.write(line)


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
            append_log(f"{datetime.now():%Y-%m-%d %H:%M:%S} [{level}] {msg}\n".encode())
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


def prune_logs(reserve=0):
    # Executado sob _log_lock. Expira o minuto inteiro ao atingir seis horas.
    global _log_bytes
    cutoff = datetime.now() - timedelta(hours=6)
    minute = cutoff.strftime("%Y-%m-%dT%H%M")
    kept = []
    for path in LOG_DIR.glob("ncsi_*.log"):
        if not _LOG_PATTERN.fullmatch(path.name) or path.is_symlink() or not path.is_file():
            continue
        stamp = path.stem.split("_")[1]
        if "T" in stamp:
            if stamp <= minute:
                path.unlink()
                continue
        elif stamp < minute[:10]:
            path.unlink()
            continue
        else:
            # Arquivos diários da versão 1.3.0 podem cruzar a janela de retenção.
            threshold = cutoff.strftime("%Y-%m-%d %H:%M:%S").encode()
            with path.open("rb") as src:
                remaining = [line for line in src if line[:19] >= threshold]
            if not remaining:
                path.unlink()
                continue
            if sum(map(len, remaining)) != path.stat().st_size:
                tmp = path.with_suffix(".tmp")
                with tmp.open("wb") as dst:
                    dst.writelines(remaining)
                tmp.replace(path)
        info = path.stat()
        kept.append((info.st_mtime_ns, path, info.st_size))
    _log_bytes = sum(size for _, _, size in kept)
    for _, path, size in sorted(kept):
        if _log_bytes + reserve <= LOG_BUDGET:
            break
        path.unlink()
        _log_bytes -= size


def cleanup_old_logs():
    with _log_lock:
        try:
            prune_logs()
        except OSError as exc:
            logger.warning("Falha na limpeza de logs: %s", exc)


def cleanup_loop():
    while True:
        cleanup_old_logs()
        time.sleep(60 - time.time() % 60)


def initial_state():
    return dict(available=False, ipv4=False, ipv6=False, last_check=None,
                targets=[], duration_ms=None, last_success=None,
                consecutive_failures=0, offline_since=None, checked_at=None,
                valid_for=None, pending=[])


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


def http_probe_ok(response, path):
    # Uma página de login pode substituir a resposta esperada por um HTML 200.
    if path.rstrip("/").endswith(("/generate_204", "/gen_204")):
        return response.status == 204
    if not 200 <= response.status < 300:
        return False
    if response.status == 204:
        return True
    if response.headers.get_content_type() in ("text/html", "application/xhtml+xml"):
        return False
    prefix = response.read1(512).lstrip().lower()
    return not prefix.startswith((b"<!doctype html", b"<html", b"<head", b"<body", b"<form"))


def probe(target, timeout):
    ip, port, name, v6 = target
    start = time.monotonic()
    if "://" in name:
        url = urlsplit(name)
        client = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        conn = client(ip, port, timeout=timeout / 1000)
        try:
            conn.request("GET", url.path or "/")
            with conn.getresponse() as response:
                ok = http_probe_ok(response, url.path)
        except (OSError, http.client.HTTPException, ValueError):
            ok = False
        finally:
            conn.close()
    else:
        ok = tcp_check(ip, port, timeout)
    elapsed = round((time.monotonic() - start) * 1000, 2)
    return dict(ip=ip, name=name, family="ipv6" if v6 else "ipv4",
                online=ok, latency_ms=elapsed if ok else None)


def max_age(cfg):
    return 2 * cfg["interval_seconds"] + cfg["timeout_ms"] / 1000


def check_options(config):
    return (config["features"]["internet_check"], config["features"]["ipv6"],
            config["internet_check"])


def update_internet_status(config):
    cfg = config["internet_check"]
    targets = [t for t in parse_targets(cfg["targets"]) if not t[3] or config["features"]["ipv6"]]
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
        if check_options(config) != check_options(CONFIG):
            return
        state = _internet_state
        failures = 0 if ok else state["consecutive_failures"] + 1
        readings = dict(available=ok, ipv4=family_ok("ipv4"), ipv6=family_ok("ipv6"))
        tick = time.monotonic()
        expiry = (state["checked_at"] + state["valid_for"]
                  if state["checked_at"] is not None else None)
        fresh = expiry is not None and tick < expiry
        pending = [k for k, value in readings.items()
                   if fresh and not value and state[k] and k not in state["pending"]]
        retry = bool(pending)
        state.update({k: value or k in pending for k, value in readings.items()})
        state.update(last_check=now, targets=results, duration_ms=duration,
                     consecutive_failures=failures, pending=pending, checked_at=tick,
                     valid_for=max_age(cfg))
        if ok:
            state.update(last_success=now, offline_since=None)
        elif state["offline_since"] is None:
            state["offline_since"] = expiry if expiry is not None and not fresh else tick
    status = "confirmando queda" if retry else ("ONLINE" if ok else "OFFLINE")
    log_line(f"Checagem de internet: {status} ({duration} ms)")
    if CONFIG["publish_sensors"] and SUPERVISOR_TOKEN:
        _publish.set()
    return retry


def internet_snapshot():
    with _internet_lock:
        state = dict(_internet_state)
        config = CONFIG
    cfg = config["internet_check"]
    enabled = config["features"]["internet_check"]
    checked = state.pop("checked_at")
    ttl = state.pop("valid_for") or max_age(cfg)
    state["stale"] = enabled and checked is not None and time.monotonic() - checked >= ttl
    state["max_age_seconds"] = ttl
    since = state.pop("offline_since")
    if state["stale"]:
        state.update(available=False, ipv4=False, ipv6=False)
        if since is None:
            since = checked + ttl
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
    "google_shared": 0,
    "chromeos": 0,
    "apple": 0,
    "networkmanager": 0,
    "ubuntu": 0,
    "debian": 0,
    "fedora": 0,
    "arch": 0,
    "firefox": 0,
    "firefox_legacy": 0,
    "firefox_connectivity": 0,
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
        # Alterar o intervalo durante uma confirmação não encurta os 2 s.
        with _internet_lock:
            if _internet_state["pending"]:
                remaining = _internet_state["checked_at"] + 2 - time.monotonic()
            else:
                remaining = 0
        if remaining > 0:
            _recheck.wait(remaining)
            continue
        delay = config["internet_check"]["interval_seconds"]
        try:
            if update_internet_status(config):
                delay = 2
            elif not internet_snapshot()["available"]:
                delay = 10
        except Exception as e:
            log_line(f"Erro na checagem de internet: {e}", "ERROR")
            delay = 10
        _recheck.wait(delay)


def remember_sensors(path, sent):
    # Grava apenas os nomes quando muda o conjunto de sensores publicados.
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text("\n".join(sorted(sent)), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        log_line(f"Falha ao salvar lista de sensores: {exc}", "WARN")


def sensor_loop():
    path = OPTIONS_PATH.with_name("ncsi_sensors.txt")
    try:
        sent = {key: (None, 0) for key in path.read_text(encoding="utf-8").splitlines()}
    except FileNotFoundError:
        sent = {}
    except (OSError, UnicodeError) as exc:
        log_line(f"Falha ao ler lista de sensores: {exc}", "WARN")
        sent = {}
    retry_at = {}
    while True:
        _publish.wait(5)
        _publish.clear()
        config = CONFIG
        data = internet_snapshot()
        if not SUPERVISOR_TOKEN:
            continue
        active = data["enabled"] and config["publish_sensors"]
        for key, suffix in (("available", ""), ("ipv4", "_ipv4"), ("ipv6", "_ipv6")):
            if config is not CONFIG or _publish.is_set():
                break
            enabled = active and (key != "ipv6" or config["features"]["ipv6"])
            if not enabled and key not in sent:
                continue
            if enabled and not data["last_check"]:
                continue
            if time.monotonic() < retry_at.get(key, 0):
                continue
            entity = "sensor.ncsi_internet" + suffix
            attrs = {"friendly_name": "NCSI Internet" + suffix.replace("_ipv", " IPv"),
                     "device_class": "connectivity"}
            try:
                if not enabled:
                    publish_sensor(entity, "unavailable", attrs)
                    sent.pop(key)
                    remember_sensors(path, sent)
                    retry_at.pop(key, None)
                    continue
                signature = (data[key], data["stale"])
                if not suffix:
                    signature += (data["ipv4"], data["ipv6"], tuple(data["pending"]),
                                  tuple((t["name"], t["online"]) for t in data["targets"]))
                previous, when = sent.get(key, (None, 0))
                if previous == signature and time.monotonic() - when < 300:
                    continue
                if not suffix:
                    attrs.update(data, requests=get_stats_snapshot())
                publish_sensor(entity, "on" if data[key] else "off", attrs)
                sent[key] = (signature, time.monotonic())
                if previous is None:
                    remember_sensors(path, sent)
            except Exception as exc:
                retry_at[key] = time.monotonic() + 60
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

    def _send(self, body: bytes, status=200, content_type="text/plain", nm=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if nm:
            self.send_header("X-NetworkManager-Status", "online")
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
        path, _, query = self.path.partition("?")
        path = path.rstrip("/") or "/"
        host = self.headers.get("Host", "").lower().partition(":")[0].rstrip(".")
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

        if path == "/health":
            bump_stat("health")
            self._send(build_health_payload(), content_type="application/json")
            log_request(client_ip, self.command, path, 200, "health")
            return

        probe = match_probe(host, path, self.headers.get("User-Agent", "").lower())
        if not probe_enabled(probe, CONFIG["features"]):
            bump_stat("not_found")
            self._send(b"Not Found", 404)
            log_request(client_ip, self.command, path, 404, level="WARN")
            return

        bump_stat(probe)
        data = internet_snapshot()
        family = "ipv6" if ":" in client_ip else "ipv4"
        if probe == "firefox_connectivity" and query in ("ipv4", "ipv6"):
            family = query
        if probe != "redirect" and data["enabled"] and not (data["available"] and data[family]):
            # O Firefox avalia o transporte de success.txt, inclusive em HTTP 503.
            if probe == "firefox_connectivity":
                self.close_connection = True
                log_request(client_ip, self.command, path, "offline", probe, level="WARN")
                return
            self._send(NO_INTERNET_BODY, 503)
            log_request(client_ip, self.command, path, 503, probe, level="WARN")
            return

        body = BODIES.get(probe, b"")
        status = 200 if body else 204
        mime = "text/html" if probe in ("apple", "firefox_legacy") else "text/plain"
        self._send(body, status, mime, nm=probe in NM_PROBES)
        log_request(client_ip, self.command, path, status, probe)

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
        if (old is None or any(old["features"][k] != new["features"][k]
                               for k in ("internet_check", "ipv6"))
                or any(old["internet_check"][k] != new["internet_check"][k]
                       for k in ("require_all_targets", "targets"))):
            _internet_state = initial_state()
        elif _internet_state["valid_for"] is not None:
            # Um intervalo maior só pode prolongar a validade da próxima leitura.
            _internet_state["valid_for"] = min(_internet_state["valid_for"],
                                               max_age(new["internet_check"]))
        CONFIG = new
    if old is None or check_options(old) != check_options(new):
        _recheck.set()
    if (old is None or old["publish_sensors"] != new["publish_sensors"]
            or old["features"]["internet_check"] != new["features"]["internet_check"]
            or old["features"]["ipv6"] != new["features"]["ipv6"]):
        _publish.set()


def reload_config_loop():
    previous = None
    warning = None
    while True:
        time.sleep(3)
        try:
            info = OPTIONS_PATH.stat()
            stamp = (info.st_ino, info.st_mtime_ns, info.st_size)
            if stamp == previous and warning is None:
                continue
            new = load_options()
            previous = stamp
            warning = None
            if new != CONFIG:
                apply_config(new)
                log_line("Configuração recarregada")
        except (OSError, ValueError) as exc:
            if warning != str(exc):
                log_line(f"Configuração anterior mantida: {exc}", "WARN")
                warning = str(exc)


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
