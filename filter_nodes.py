#!/usr/bin/env python3
"""Fetch public proxy sources, probe them, and write a Clash subscription."""

from __future__ import annotations

import asyncio
import base64
import binascii
import gzip
import hashlib
import json
import os
import platform
import socket
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from statistics import median
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parent
UA = "proxy-node-hub/1.0 (+https://github.com/) Mozilla/5.0"
FETCH_TIMEOUT = 12
SOURCES = [
    ("danhiil-clash", "https://raw.githubusercontent.com/thejohnbernard/danhiil/main/output/danhiil-clash.yaml", "clash"),
    ("au1rxx-v2ray-base64", "https://raw.githubusercontent.com/Au1rxx/free-vpn-subscriptions/main/output/v2ray-base64.txt", "base64"),
    ("au1rxx-clash", "https://raw.githubusercontent.com/Au1rxx/free-vpn-subscriptions/main/output/clash.yaml", "clash"),
    ("vestranet-vless", "https://raw.githubusercontent.com/MustafaBaqer/VestraNet-Nodes/main/protocols/vless.txt", "uri"),
    ("vestranet-vmess", "https://raw.githubusercontent.com/MustafaBaqer/VestraNet-Nodes/main/protocols/vmess.txt", "uri"),
    ("vestranet-trojan", "https://raw.githubusercontent.com/MustafaBaqer/VestraNet-Nodes/main/protocols/trojan.txt", "uri"),
    ("vestranet-mix-base64", "https://raw.githubusercontent.com/MustafaBaqer/VestraNet-Nodes/main/subscriptions/mix-base64.txt", "base64"),
    ("free-servers-sub", "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub", "base64"),
]


MIRRORS = ["https://gh-proxy.com/", "https://ghfast.top/", "https://mirror.ghproxy.com/"]


def http_get(url: str, timeout: int = FETCH_TIMEOUT) -> bytes:
    urls = [url]
    if "raw.githubusercontent.com" in url or "github.com" in url:
        urls += [mirror + url for mirror in MIRRORS]
    last = None
    for candidate in urls:
        try:
            req = urllib.request.Request(candidate, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read()
        except Exception as exc:
            last = exc
    raise last


def b64decode_loose(value: str | bytes) -> bytes:
    if isinstance(value, bytes):
        raw = value.strip()
    else:
        raw = value.strip().encode()
    raw = re.sub(rb"\s+", b"", raw)
    raw += b"=" * ((4 - len(raw) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(raw)
    except (binascii.Error, ValueError):
        return base64.b64decode(raw, validate=False)


def safe_name(value: Any, fallback: str = "node") -> str:
    text = urllib.parse.unquote(str(value or "")).replace("\n", " ").replace("\r", " ")
    text = re.sub(r"[^\w .()\[\]-]+", "", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text).strip(" .-")
    return text[:100] or fallback


def to_int(value: Any) -> int | None:
    try:
        port = int(str(value))
        return port if 1 <= port <= 65535 else None
    except (TypeError, ValueError):
        return None


def query_first(query: dict[str, list[str]], key: str, default: str = "") -> str:
    return query.get(key, [default])[0]


def base_proxy(name: str, typ: str, server: str, port: Any) -> dict[str, Any] | None:
    parsed_port = to_int(port)
    if not server or parsed_port is None:
        return None
    return {"name": safe_name(name), "type": typ, "server": server.strip("[]"), "port": parsed_port}


def parse_uri(uri: str) -> dict[str, Any] | None:
    uri = uri.strip()
    if not uri or uri.startswith("#"):
        return None
    try:
        parsed = urllib.parse.urlsplit(uri)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    fragment_name = urllib.parse.unquote(parsed.fragment)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

    if scheme == "vmess":
        try:
            obj = json.loads(b64decode_loose(parsed.netloc + parsed.path).decode("utf-8", "replace"))
        except (ValueError, UnicodeError, binascii.Error):
            return None
        proxy = base_proxy(obj.get("ps") or fragment_name or "vmess", "vmess", obj.get("add", ""), obj.get("port"))
        if not proxy:
            return None
        for source, target in (("id", "uuid"), ("aid", "alterId"), ("scy", "cipher"), ("net", "network"), ("host", "host"), ("path", "path"), ("sni", "sni"), ("fp", "fingerprint"), ("alpn", "alpn")):
            if obj.get(source) not in (None, ""):
                proxy[target] = obj[source]
        proxy["tls"] = str(obj.get("tls", "")).lower() in {"tls", "true", "1"}
        network = str(proxy.get("network", "")).lower()
        if network == "ws":
            headers = {}
            if obj.get("host"):
                headers["Host"] = obj["host"]
            proxy["ws-opts"] = {"path": obj.get("path", "/") or "/", "headers": headers}
        elif network == "grpc":
            proxy["grpc-opts"] = {"grpc-service-name": obj.get("path", "")}
        return proxy

    if scheme == "vless":
        proxy = base_proxy(fragment_name or "vless", "vless", parsed.hostname or "", parsed.port)
        if not proxy:
            return None
        proxy["uuid"] = urllib.parse.unquote(parsed.username or "")
        if not proxy["uuid"]:
            return None
        network = query_first(query, "type", "tcp").lower()
        security = query_first(query, "security", "")
        proxy["network"] = network
        proxy["tls"] = security in {"tls", "reality"} or query_first(query, "tls", "").lower() in {"1", "true", "tls"}
        for key, field in (("sni", "sni"), ("flow", "flow"), ("fp", "client-fingerprint"), ("alpn", "alpn"), ("packetEncoding", "packet-encoding")):
            value = query_first(query, key)
            if value:
                proxy[field] = value.split(",") if key == "alpn" else value
        if security == "reality" or query_first(query, "pbk"):
            reality = {}
            for key, field in (("pbk", "public-key"), ("sid", "short-id"), ("spx", "spider-x")):
                if query_first(query, key):
                    reality[field] = query_first(query, key)
            if reality:
                proxy["reality-opts"] = reality
        if network == "ws":
            headers = {}
            host = query_first(query, "host")
            if host:
                headers["Host"] = host
            proxy["ws-opts"] = {"path": query_first(query, "path", "/") or "/", "headers": headers}
        elif network == "grpc":
            proxy["grpc-opts"] = {"grpc-service-name": query_first(query, "serviceName") or query_first(query, "path")}
        return proxy

    if scheme == "trojan":
        proxy = base_proxy(fragment_name or "trojan", "trojan", parsed.hostname or "", parsed.port or 443)
        if not proxy:
            return None
        proxy["password"] = urllib.parse.unquote(parsed.username or parsed.password or "")
        if not proxy["password"]:
            return None
        proxy["tls"] = True
        for key, field in (("sni", "sni"), ("allowInsecure", "skip-cert-verify"), ("alpn", "alpn")):
            value = query_first(query, key)
            if value:
                proxy[field] = value.split(",") if key == "alpn" else (value.lower() in {"1", "true"} if key == "allowInsecure" else value)
        network = query_first(query, "type", "").lower()
        if network:
            proxy["network"] = network
        if network == "ws":
            proxy["ws-opts"] = {"path": query_first(query, "path", "/") or "/", "headers": {"Host": query_first(query, "host")} if query_first(query, "host") else {}}
        return proxy

    if scheme == "ss":
        # SIP002: method:password@host:port, where the userinfo may itself be base64.
        netloc = parsed.netloc
        if "@" not in netloc:
            try:
                netloc = b64decode_loose(netloc).decode("utf-8", "replace")
            except Exception:
                return None
        userinfo, hostpart = netloc.rsplit("@", 1) if "@" in netloc else ("", netloc)
        if ":" not in userinfo:
            return None
        cipher, password = userinfo.split(":", 1)
        host = hostpart
        port = None
        if host.startswith("[") and "]" in host:
            end = host.index("]")
            host, rest = host[1:end], host[end + 1 :]
            port = rest.lstrip(":")
        elif ":" in host:
            host, port = host.rsplit(":", 1)
        proxy = base_proxy(fragment_name or "ss", "ss", host, port)
        if not proxy:
            return None
        proxy.update({"cipher": urllib.parse.unquote(cipher), "password": urllib.parse.unquote(password)})
        plugin = query_first(query, "plugin")
        if plugin:
            proxy["plugin"] = plugin.split(";", 1)[0]
            opts = plugin.split(";", 1)[1] if ";" in plugin else ""
            if opts:
                proxy["plugin-opts"] = dict(item.split("=", 1) for item in opts.split(";") if "=" in item)
        return proxy

    if scheme in {"hysteria2", "hy2"}:
        proxy = base_proxy(fragment_name or "hysteria2", "hysteria2", parsed.hostname or "", parsed.port or 443)
        if not proxy:
            return None
        proxy["password"] = urllib.parse.unquote(parsed.username or parsed.password or "")
        if not proxy["password"]:
            return None
        proxy["tls"] = True
        for key, field in (("sni", "sni"), ("insecure", "skip-cert-verify"), ("obfs", "obfs"), ("obfs-password", "obfs-password")):
            value = query_first(query, key)
            if value:
                proxy[field] = value.lower() in {"1", "true"} if key == "insecure" else value
        return proxy

    if scheme == "tuic":
        proxy = base_proxy(fragment_name or "tuic", "tuic", parsed.hostname or "", parsed.port or 443)
        if not proxy:
            return None
        proxy["uuid"] = urllib.parse.unquote(parsed.username or "")
        proxy["password"] = urllib.parse.unquote(parsed.password or "")
        if not proxy["uuid"] or not proxy["password"]:
            return None
        proxy["tls"] = True
        for key, field in (("sni", "sni"), ("congestion_control", "congestion-controller"), ("udp_relay_mode", "udp-relay-mode")):
            value = query_first(query, key)
            if value:
                proxy[field] = value
        if query_first(query, "alpn"):
            proxy["alpn"] = query_first(query, "alpn").split(",")
        return proxy
    return None


def parse_clash(text: str) -> list[dict[str, Any]]:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return []
    proxies = data.get("proxies", []) if isinstance(data, dict) else []
    result = []
    for item in proxies if isinstance(proxies, list) else []:
        if not isinstance(item, dict) or not item.get("type") or not item.get("server") or not to_int(item.get("port")):
            continue
        proxy = dict(item)
        proxy["name"] = safe_name(proxy.get("name"), "clash-node")
        proxy["port"] = to_int(proxy["port"])
        result.append(proxy)
    return result


def parse_uri_lines(text: str) -> list[dict[str, Any]]:
    result = []
    for line in text.splitlines():
        line = line.strip().strip("\ufeff")
        if not line:
            continue
        proxy = parse_uri(line)
        if proxy:
            result.append(proxy)
    return result


def parse_source(content: bytes, kind: str) -> list[dict[str, Any]]:
    text = content.decode("utf-8", "replace")
    if kind == "clash":
        return parse_clash(text)
    if kind == "uri":
        return parse_uri_lines(text)
    try:
        decoded = b64decode_loose(text).decode("utf-8", "replace")
    except Exception:
        return []
    if "proxies:" in decoded or decoded.lstrip().startswith("---"):
        parsed = parse_clash(decoded)
        if parsed:
            return parsed
    return parse_uri_lines(decoded)


def dedupe(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    result = []
    for node in nodes:
        key = (node.get("type"), node.get("server"), node.get("port"), node.get("uuid") or node.get("password") or "")
        if key in seen:
            continue
        seen.add(key)
        result.append(node)
    return result


def valid_node(node: dict[str, Any]) -> bool:
    """Return whether a node contains the fields required by mihomo."""
    name = node.get("name")
    server = node.get("server")
    if not isinstance(name, str) or not name.strip():
        return False
    if not isinstance(server, str) or not server.strip() or re.search(r"[\s\x00-\x1f\x7f]", server):
        return False
    if to_int(node.get("port")) is None:
        return False

    protocol = str(node.get("type", "")).lower()
    if protocol == "ss":
        return bool(str(node.get("cipher", "")).strip() and str(node.get("password", "")).strip())
    if protocol in {"vmess", "vless"}:
        return bool(str(node.get("uuid", "")).strip())
    if protocol in {"trojan", "hysteria2", "tuic"}:
        return bool(str(node.get("password", "")).strip())
    return True


async def tcp_probe(nodes: list[dict[str, Any]], concurrency: int = 300) -> list[tuple[dict[str, Any], float]]:
    semaphore = asyncio.Semaphore(concurrency)

    async def one(node: dict[str, Any]):
        async with semaphore:
            started = time.monotonic()
            try:
                reader, writer = await asyncio.wait_for(asyncio.open_connection(node["server"], int(node["port"])), timeout=2.0)
                writer.close()
                await writer.wait_closed()
                return node, (time.monotonic() - started) * 1000
            except Exception:
                return None

    values = await asyncio.gather(*(one(node) for node in nodes))
    return [value for value in values if value]


def download_mihomo(directory: Path) -> Path:
    api = "https://api.github.com/repos/MetaCubeX/mihomo/releases/latest"
    data = json.loads(http_get(api, timeout=30).decode("utf-8"))
    assets = data.get("assets", [])
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower(), "amd64")
    asset = next((a for a in assets if f"linux-{arch}" in a.get("name", "") and a.get("name", "").endswith(".gz")), None)
    if not asset:
        raise RuntimeError("mihomo linux-amd64 asset not found")
    raw = http_get(asset["browser_download_url"], timeout=90)
    filename = asset["name"]
    payload = raw
    if filename.endswith((".tar.gz", ".tgz")):
        with tarfile.open(fileobj=__import__("io").BytesIO(raw), mode="r:gz") as archive:
            member = next(item for item in archive.getmembers() if item.isfile())
            payload = archive.extractfile(member).read()
    elif filename.endswith(".zip") or raw[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(__import__("io").BytesIO(raw)) as archive:
            member = next(name for name in archive.namelist() if not name.endswith("/"))
            payload = archive.read(member)
    elif filename.endswith(".gz") or raw[:2] == b"\x1f\x8b":
        payload = gzip.decompress(raw)
    binary = directory / "mihomo"
    binary.write_bytes(payload)
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    return binary


def clean_for_yaml(node: dict[str, Any]) -> dict[str, Any]:
    cleaned = {key: value for key, value in node.items() if not key.startswith("_") and value not in (None, "")}
    if str(cleaned.get("type", "")).lower() == "vmess":
        cleaned.setdefault("cipher", "auto")
        cleaned.setdefault("alterId", 0)
    return cleaned


def build_config(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    names = [node["name"] for node in nodes]
    return {
        "mixed-port": 7890,
        "allow-lan": False,
        "mode": "rule",
        "log-level": "info",
        "proxies": [clean_for_yaml(node) for node in nodes],
        "proxy-groups": [
            {"name": "PROXY", "type": "select", "proxies": ["AUTO"] + names + ["DIRECT"]},
            {"name": "AUTO", "type": "url-test", "proxies": names, "url": "https://www.gstatic.com/generate_204", "interval": 300, "tolerance": 50},
        ],
        "rules": ["MATCH,PROXY"],
    }


async def precise_probe(nodes: list[dict[str, Any]], binary: Path, directory: Path) -> list[tuple[dict[str, Any], int]]:
    candidates = list(nodes)
    retries = 0
    config_path = directory / "config.yaml"
    log_path = directory / "mihomo.log"

    while candidates:
        cfg = build_config(candidates)
        cfg["external-controller"] = "127.0.0.1:9090"
        config_path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
        log_file = open(log_path, "wb")
        process = subprocess.Popen([str(binary), "-d", str(directory), "-f", str(config_path)], stdout=log_file, stderr=log_file)
        retry_startup = False
        try:
            ready = False
            for _ in range(30):
                if process.poll() is not None:
                    break
                try:
                    req = urllib.request.Request("http://127.0.0.1:9090/version", headers={"User-Agent": UA})
                    with urllib.request.urlopen(req, timeout=1):
                        ready = True
                        break
                except Exception:
                    await asyncio.sleep(0.5)
            if not ready:
                tail = log_path.read_text(errors="ignore")[-1200:] if log_path.exists() else ""
                match = re.search(r"\bproxy\s+(\d+)\s*:", tail, flags=re.IGNORECASE)
                if match and retries < 20:
                    bad_index = int(match.group(1))
                    # mihomo reports the proxy list index; tolerate a one-based
                    # diagnostic from older builds when it points past the list.
                    if bad_index >= len(candidates) and 1 <= bad_index <= len(candidates):
                        bad_index -= 1
                    if 0 <= bad_index < len(candidates):
                        candidates.pop(bad_index)
                        retries += 1
                        retry_startup = True
                    else:
                        raise RuntimeError(f"mihomo controller did not become ready: {tail}")
                else:
                    raise RuntimeError(f"mihomo controller did not become ready: {tail}")

            if retry_startup:
                continue

            semaphore = asyncio.Semaphore(50)

            async def one(node: dict[str, Any]):
                async with semaphore:
                    encoded = urllib.parse.quote(node["name"], safe="")
                    url = f"http://127.0.0.1:9090/proxies/{encoded}/delay?timeout=5000&url=http://cp.cloudflare.com/generate_204"
                    try:
                        req = urllib.request.Request(url, headers={"User-Agent": UA})

                        def request():
                            with urllib.request.urlopen(req, timeout=5) as response:
                                return json.loads(response.read().decode("utf-8"))

                        data = await asyncio.to_thread(request)
                        delay = int(data.get("delay", 0))
                        return (node, delay) if 0 < delay <= int(os.environ.get("MAX_DELAY_MS", "1000")) else None
                    except Exception:
                        return None

            values = await asyncio.gather(*(one(node) for node in candidates))
            return [value for value in values if value]
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            log_file.close()
    return []


def minimal_config() -> dict[str, Any]:
    return {"mixed-port": 7890, "allow-lan": False, "mode": "rule", "proxies": [{"name": "DIRECT", "type": "direct"}], "proxy-groups": [{"name": "PROXY", "type": "select", "proxies": ["DIRECT"]}, {"name": "AUTO", "type": "url-test", "proxies": ["DIRECT"], "interval": 300, "tolerance": 50}], "rules": ["MATCH,PROXY"]}


def unique_names(nodes: list[dict[str, Any]]) -> None:
    used: set[str] = set()
    for index, node in enumerate(nodes, 1):
        original = safe_name(node.get("name"), f"node-{index}")
        name = original
        suffix = 2
        while name in used:
            name = f"{original}-{suffix}"
            suffix += 1
        node["name"] = name
        node["_original_name"] = original
        used.add(name)


ASIA = {"HK", "TW", "JP", "KR", "SG", "MY", "TH", "VN", "PH", "ID", "IN", "MO"}


def geo_countries(servers: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    # Resolve hostnames first: ip-api cannot geolocate domains, and CN nodes
    # hiding behind .cn domains would slip past the CN exclusion.
    resolved: dict[str, str] = {}
    for server in dict.fromkeys(servers):
        try:
            resolved[server] = socket.gethostbyname(server)
        except Exception:
            resolved[server] = server
    unique = list(dict.fromkeys(resolved.values()))
    for start in range(0, len(unique), 100):
        chunk = unique[start:start + 100]
        try:
            req = urllib.request.Request(
                "http://ip-api.com/batch?fields=status,countryCode,query",
                data=json.dumps(chunk).encode(),
                headers={"Content-Type": "application/json", "User-Agent": UA},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                for item in json.loads(resp.read().decode()):
                    if item.get("status") == "success":
                        for server, ip in resolved.items():
                            if ip == item["query"]:
                                result[server] = item.get("countryCode", "")
        except Exception:
            pass
    return result


def select_nodes(pool: list[tuple[dict[str, Any], int]]) -> list[tuple[dict[str, Any], int]]:
    """Asia nodes first (reachable from CN), cap plain ss, then latency."""
    countries = geo_countries([str(node.get("server", "")) for node, _ in pool])
    for node, _delay in pool:
        node["_country"] = countries.get(str(node.get("server", "")), "")
    ranked = sorted(pool, key=lambda item: (0 if item[0].get("_country") in ASIA else 1, item[1]))
    selected: list[tuple[dict[str, Any], int]] = []
    ss_count = 0
    for node, delay in ranked:
        if node.get("_country") == "CN" or str(node.get("server", "")).endswith(".cn"):
            continue
        if str(node.get("type", "")).lower() == "ss":
            if ss_count >= 25:
                continue
            ss_count += 1
        selected.append((node, delay))
        if len(selected) >= 100:
            break
    return selected


def node_uri(node: dict[str, Any]) -> str | None:
    """Convert a node back to a share URI (for Shadowrocket / v2rayN base64 subs)."""
    kind = str(node.get("type", "")).lower()
    server, port = node.get("server"), node.get("port")
    name = urllib.parse.quote(str(node.get("name", "node")))
    if not server or not port:
        return None
    if kind == "ss":
        userinfo = base64.urlsafe_b64encode(f"{node.get('cipher')}:{node.get('password')}".encode()).decode().rstrip("=")
        return f"ss://{userinfo}@{server}:{port}#{name}"
    if kind == "vmess":
        payload = {"v": "2", "ps": node.get("name", "node"), "add": server, "port": str(port),
                   "id": node.get("uuid"), "aid": str(node.get("alterId", 0)), "scy": node.get("cipher", "auto"),
                   "net": node.get("network", "tcp"), "type": "none",
                   "host": (node.get("ws-opts") or {}).get("headers", {}).get("Host", "") if isinstance(node.get("ws-opts"), dict) else "",
                   "path": (node.get("ws-opts") or {}).get("path", "") if isinstance(node.get("ws-opts"), dict) else "",
                   "tls": "tls" if node.get("tls") else "", "sni": node.get("servername", "")}
        return "vmess://" + base64.b64encode(json.dumps(payload).encode()).decode()
    if kind in ("vless", "trojan", "hysteria2", "hy2"):
        secret = node.get("uuid") if kind == "vless" else node.get("password")
        params = {}
        if node.get("tls"):
            params["security"] = "tls"
        if node.get("servername"):
            params["sni"] = node["servername"]
        if node.get("network") == "ws":
            params["type"] = "ws"
            ws = node.get("ws-opts") or {}
            if isinstance(ws, dict):
                if ws.get("path"):
                    params["path"] = ws["path"]
                host = (ws.get("headers") or {}).get("Host")
                if host:
                    params["host"] = host
        if node.get("skip-cert-verify"):
            params["allowInsecure"] = "1"
        scheme = "hysteria2" if kind in ("hysteria2", "hy2") else kind
        query = ("?" + urllib.parse.urlencode(params)) if params else ""
        return f"{scheme}://{secret}@{server}:{port}{query}#{name}"
    return None


def main() -> int:
    source_stats: dict[str, Any] = {}
    all_nodes: list[dict[str, Any]] = []
    from concurrent.futures import ThreadPoolExecutor
    def _fetch(item):
        name, url, kind = item
        try:
            return name, url, kind, http_get(url), None
        except Exception as exc:
            return name, url, kind, None, exc
    with ThreadPoolExecutor(max_workers=8) as pool:
        fetched = list(pool.map(_fetch, SOURCES))
    for name, url, kind, content, fetch_error in fetched:
        try:
            if fetch_error is not None:
                raise fetch_error
            parsed = parse_source(content, kind)
            source_stats[name] = {"url": url, "fetched": len(content), "parsed": len(parsed), "error": None}
            all_nodes.extend(parsed)
        except Exception as exc:
            source_stats[name] = {"url": url, "fetched": 0, "parsed": 0, "error": str(exc)[:200]}

    unique = [node for node in dedupe(all_nodes) if valid_node(node)]
    unique_names(unique)
    tcp_alive = asyncio.run(tcp_probe(unique)) if unique else []
    tcp_results = sorted(tcp_alive, key=lambda item: item[1])[:600]
    tcp_nodes = [node for node, _elapsed in tcp_results]
    degraded = False
    degraded_reason = None
    precise_results: list[tuple[dict[str, Any], int]] = []
    if tcp_nodes:
        try:
            with tempfile.TemporaryDirectory(prefix="mihomo-") as temp:
                binary = download_mihomo(Path(temp))
                precise_results = asyncio.run(precise_probe(tcp_nodes, binary, Path(temp)))
        except Exception as exc:
            degraded = True
            degraded_reason = str(exc)[:300]

    if degraded:
        pool = [(node, max(1, round(elapsed))) for node, elapsed in tcp_results]
    else:
        pool = list(precise_results)
    selected = select_nodes(pool)

    final_nodes: list[dict[str, Any]] = []
    delays: list[int] = []
    for index, (node, delay) in enumerate(selected, 1):
        final = dict(node)
        final["name"] = f"{index:03d}-{node.get('_country') or '??'}-{delay}ms-{safe_name(node.get('_original_name') or node.get('name'), 'node')}"
        # Ensure the final name remains unique after truncation.
        if any(existing["name"] == final["name"] for existing in final_nodes):
            final["name"] += f"-{index}"
        final_nodes.append(final)
        delays.append(delay)

    stats = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sources": source_stats,
        "fetched_total": sum(item["parsed"] for item in source_stats.values()),
        "deduped": len(unique),
        "tcp_alive": len(tcp_alive),
        "precision_candidates": len(tcp_nodes),
        "precision_passed": len(precise_results),
        "final_kept": len(final_nodes),
        "median_latency_ms": int(median(delays)) if delays else None,
        "empty": not final_nodes,
        "degraded": degraded,
    }
    if degraded_reason:
        stats["degraded_reason"] = degraded_reason

    clash_path = ROOT / "clash.yaml"
    if final_nodes:
        clash_path.write_text(yaml.safe_dump(build_config(final_nodes), allow_unicode=True, sort_keys=False), encoding="utf-8")
    elif not clash_path.exists():
        clash_path.write_text(yaml.safe_dump(minimal_config(), allow_unicode=True, sort_keys=False), encoding="utf-8")
    if final_nodes:
        uris = [uri for uri in (node_uri(node) for node in final_nodes) if uri]
        (ROOT / "sub.txt").write_text(base64.b64encode("\n".join(uris).encode()).decode() + "\n", encoding="utf-8")
    (ROOT / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
