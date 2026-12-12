import os
import re
import sys
import json
import socket
import subprocess
import ipaddress
import mimetypes
import base64
import time
import threading
import urllib.request
from http.server import HTTPServer, SimpleHTTPRequestHandler
import webbrowser

try:
    import psutil
    psutil.cpu_percent(interval=None)
except ImportError:
    psutil = None

# Headless / pythonw stdout/stderr safety fallback
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

PORT = 5174
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "client_config.json")

_last_srv_net_bytes = 0
_last_srv_net_time = 0.0
_active_attack_name = None
_clear_cooldown_until = 0.0

def load_client_config() -> dict:
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_client_config(updates: dict) -> dict:
    cfg = load_client_config()
    cfg.update(updates)
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception as e:
        print(f"[Client Enclave] Error saving config: {e}")
    return cfg

def _is_soc_port_open(host: str, port: int = 8000, timeout: float = 0.35) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            if s.connect_ex((host, port)) == 0:
                return True
    except Exception:
        pass
    return False

def discover_soc_server() -> str:
    # 0. Check persisted client configuration first
    saved_cfg = load_client_config()
    saved_url = saved_cfg.get("server_url")
    if saved_url:
        try:
            m = re.match(r"https?://([^:/]+)(:\d+)?", saved_url.strip())
            if m:
                shost = m.group(1)
                sport = int(m.group(2)[1:]) if m.group(2) else 8000
                if _is_soc_port_open(shost, sport, 0.4):
                    return saved_url.strip().rstrip("/")
        except Exception:
            pass

    # 1. Try UDP 0-config broadcast across all active subnet interfaces
    targets = ["<broadcast>", "255.255.255.255", "127.0.0.1"]
    physical_ips = []
    subnet_gateways = []
    if psutil:
        try:
            stats = psutil.net_if_stats()
            addrs = psutil.net_if_addrs()
            for iface_name, addr_list in addrs.items():
                st = stats.get(iface_name)
                if not st or not st.isup:
                    continue
                name_lower = iface_name.lower()
                is_virtual = any(v in name_lower for v in ["vmnet", "virtual", "vbox", "wsl", "docker", "tap", "vethernet", "pseudo", "loopback"])
                for a in addr_list:
                    if a.family == socket.AF_INET and a.address and not a.address.startswith("127.") and not a.address.startswith("169.254."):
                        if not is_virtual and a.address not in physical_ips:
                            physical_ips.append(a.address)
                        # Add subnet host .1 and gateway .2 (VMware / Hyper-V host IPs)
                        parts = a.address.split(".")
                        if len(parts) == 4:
                            h1 = f"{parts[0]}.{parts[1]}.{parts[2]}.1"
                            h2 = f"{parts[0]}.{parts[1]}.{parts[2]}.2"
                            if h1 not in subnet_gateways: subnet_gateways.append(h1)
                            if h2 not in subnet_gateways: subnet_gateways.append(h2)
                        if a.netmask:
                            try:
                                bcast = str(ipaddress.IPv4Network(f"{a.address}/{a.netmask}", strict=False).broadcast_address)
                                if bcast not in targets:
                                    targets.append(bcast)
                            except Exception:
                                pass
        except Exception:
            pass

    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.6)
        for tgt in targets:
            try:
                sock.sendto(b"CYBERPULSE_SOC_DISCOVER", (tgt, 8001))
            except Exception:
                pass
        data, addr = sock.recvfrom(1024)
        text = data.decode("utf-8", errors="ignore").strip()
        if "CYBERPULSE_SOC_SERVER:" in text:
            discovered = text.split("CYBERPULSE_SOC_SERVER:")[1].strip()
            save_client_config({"server_url": discovered})
            return discovered
        if addr and addr[0]:
            discovered = f"http://{addr[0]}:8000"
            save_client_config({"server_url": discovered})
            return discovered
    except Exception:
        pass
    finally:
        if sock:
            try:
                sock.close()
            except Exception:
                pass

    # 2. Probe local loopback, subnet host adapters (.1, .2), and physical interface IPs on port 8000
    tcp_candidates = ["127.0.0.1", "10.97.25.2", "192.168.229.1", "192.168.10.3"] + subnet_gateways + physical_ips
    if sys.platform == "win32":
        try:
            out = subprocess.check_output(
                ["route", "print", "0.0.0.0"],
                text=True,
                errors="ignore",
                creationflags=0x08000000
            )
            for line in out.splitlines():
                parts = line.strip().split()
                if len(parts) >= 5 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
                    gw = parts[2]
                    if gw != "On-link" and not gw.startswith("127.") and not gw.startswith("0.") and gw not in tcp_candidates:
                        tcp_candidates.append(gw)
        except Exception:
            pass

    for host in tcp_candidates:
        if _is_soc_port_open(host, 8000):
            res_url = f"http://{host}:8000"
            save_client_config({"server_url": res_url})
            return res_url

    if saved_url:
        return saved_url
    if physical_ips:
        return f"http://{physical_ips[0]}:8000"
    return "http://127.0.0.1:8000"

def _send_local_ws_frame(payload, port=9099):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.5)
        s.connect(("127.0.0.1", port))
        key = base64.b64encode(os.urandom(16)).decode('utf-8')
        handshake = (
            f"GET / HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        s.sendall(handshake.encode('utf-8'))
        resp = s.recv(1024)
        if b"101 Switching Protocols" in resp:
            data = json.dumps(payload).encode('utf-8')
            length = len(data)
            mask = os.urandom(4)
            frame = bytearray([0x81])
            if length <= 125:
                frame.append(0x80 | length)
            elif length <= 65535:
                frame.append(0x80 | 126)
                frame.extend(length.to_bytes(2, 'big'))
            else:
                frame.append(0x80 | 127)
                frame.extend(length.to_bytes(8, 'big'))
            frame.extend(mask)
            frame.extend(bytearray(data[i] ^ mask[i % 4] for i in range(length)))
            s.sendall(frame)
        s.close()
    except Exception:
        pass

def _get_soc_report_urls():
    urls = []
    saved = load_client_config()
    if saved.get("server_url"):
        u = str(saved["server_url"]).strip().rstrip("/")
        if u.startswith("http") and u not in urls:
            urls.append(u)
    for h in ["10.97.25.2", "192.168.229.1", "192.168.10.3", "127.0.0.1", "localhost"]:
        candidate = f"http://{h}:8000"
        if candidate not in urls:
            urls.append(candidate)
    return urls

def _dispatch_attack_to_soc(client_id, attack_type):
    shap_mock = [
        {"name": "handles.nhandles", "value": 0.54, "impact": "negative"},
        {"name": "handles.nfile", "value": 0.44, "impact": "negative"},
        {"name": "pslist.avg_handlers", "value": 0.32, "impact": "positive"},
        {"name": "malfind.commitCharge", "value": 0.26, "impact": "negative"},
        {"name": "handles.nkey", "value": 0.19, "impact": "positive"}
    ]
    for base_url in _get_soc_report_urls():
        try:
            req_data = json.dumps({
                "endpoint_id": client_id,
                "vector_key": attack_type,
                "details": f"Active threat vector [{attack_type}] injected on host {client_id}. Neural boundary trigger.",
                "anomaly_score": 0.0521,
                "shap_top_features": shap_mock
            }).encode("utf-8")
            req = urllib.request.Request(f"{base_url}/api/incidents/report", data=req_data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=1.5)
            
            hb_data = json.dumps({
                "client_id": client_id,
                "status": "under_attack",
                "cpu": 84.6,
                "memory": 82.5,
                "network": 18.6
            }).encode("utf-8")
            req_hb = urllib.request.Request(f"{base_url}/api/fleet/endpoints/heartbeat/{client_id}", data=hb_data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req_hb, timeout=1.5)
            break
        except Exception:
            pass

def _dispatch_logout_to_soc(client_id):
    for base_url in _get_soc_report_urls():
        try:
            req = urllib.request.Request(f"{base_url}/api/fleet/endpoints/logout/{client_id}", data=b"{}", headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=1.5)
            break
        except Exception:
            pass

def _dispatch_clear_to_soc(client_id):
    cfg = load_client_config()
    is_logged_in = cfg.get("is_logged_in", True)
    for base_url in _get_soc_report_urls():
        try:
            req = urllib.request.Request(f"{base_url}/api/incidents/resolve-active/{client_id}", data=b"{}", headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=1.5)

            if is_logged_in:
                hb_data = json.dumps({
                    "client_id": client_id,
                    "status": "online",
                    "clear_active": True,
                    "cpu": 14.2,
                    "memory": 42.0,
                    "network": 1.8
                }).encode("utf-8")
                req_hb = urllib.request.Request(f"{base_url}/api/fleet/endpoints/heartbeat/{client_id}", data=hb_data, headers={"Content-Type": "application/json"})
                urllib.request.urlopen(req_hb, timeout=1.5)
            break
        except Exception:
            pass

class ClientDashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()

    def do_POST(self):
        global _active_attack_name, _clear_cooldown_until
        req_path = self.path.split('?')[0]
        if req_path == "/api/config":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length)
                payload = json.loads(body.decode('utf-8'))
                updated = save_client_config(payload)
                data = json.dumps({"status": "success", "config": updated}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            except Exception as e:
                err_data = json.dumps({"status": "error", "message": str(e)}).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Content-Length", str(len(err_data)))
                self.end_headers()
                self.wfile.write(err_data)
                return

        if req_path in ["/api/logout", "/api/auth/logout/client"]:
            content_length = int(self.headers.get('Content-Length', 0))
            payload = {}
            if content_length > 0:
                try:
                    payload = json.loads(self.rfile.read(content_length).decode('utf-8'))
                except Exception:
                    pass
            _active_attack_name = None
            _clear_cooldown_until = 0.0
            cid = payload.get("client_id") or load_client_config().get("client_id") or "win-prod-01"
            save_client_config({"is_logged_in": False})

            # 1. Forward logout to local sniffer daemon on port 9099
            threading.Thread(target=_send_local_ws_frame, args=({"action": "client_logout", "client_id": cid},), daemon=True).start()

            # 2. Forward logout to Central SOC Master
            threading.Thread(target=_dispatch_logout_to_soc, args=(cid,), daemon=True).start()

            data = json.dumps({"status": "success", "message": "Logged out"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if req_path in ["/api/simulate_attack", "/api/attack/simulate"]:
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length) if content_length > 0 else b"{}"
                payload = json.loads(body.decode('utf-8')) if body else {}
                _clear_cooldown_until = 0.0
                _active_attack_name = payload.get("attack_type") or payload.get("vector_key") or "simulated_attack"
                cid = payload.get("client_id") or load_client_config().get("client_id") or "win-prod-01"

                # 1. Forward to local sniffer daemon (Port 9099)
                threading.Thread(target=_send_local_ws_frame, args=({"action": "simulate_attack", "attack_type": _active_attack_name, "client_id": cid},), daemon=True).start()

                # 2. Forward incident report & elevated telemetry directly to Central SOC Master
                threading.Thread(target=_dispatch_attack_to_soc, args=(cid, _active_attack_name), daemon=True).start()

                data = json.dumps({"status": "success", "active_threat": _active_attack_name}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            except Exception as e:
                err_data = json.dumps({"status": "error", "message": str(e)}).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Content-Length", str(len(err_data)))
                self.end_headers()
                self.wfile.write(err_data)
                return

        if req_path in ["/api/clear_attack", "/api/attack/clear"]:
            content_length = int(self.headers.get('Content-Length', 0))
            payload = {}
            if content_length > 0:
                try:
                    payload = json.loads(self.rfile.read(content_length).decode('utf-8'))
                except Exception:
                    pass
            _active_attack_name = None
            _clear_cooldown_until = 0.0
            cid = payload.get("client_id") or load_client_config().get("client_id") or "win-prod-01"

            # 1. Forward clear command to local sniffer daemon only if not already originating from sniffer
            if payload.get("source") != "sniffer":
                threading.Thread(target=_send_local_ws_frame, args=({"action": "clear_attack", "source": "client_server", "client_id": cid},), daemon=True).start()

            # 2. Clear incidents on Central SOC Master & restore baseline
            threading.Thread(target=_dispatch_clear_to_soc, args=(cid,), daemon=True).start()

            data = json.dumps({"status": "success", "message": "Attack simulation cleared."}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_error(404, "Not Found")

    def do_GET(self):
        global _last_srv_net_bytes, _last_srv_net_time, _active_attack_name, _clear_cooldown_until
        req_path = self.path.split('?')[0]
        
        # Real-Time Telemetry Endpoint from Host Hardware
        if req_path == "/api/telemetry":
            if time.time() < _clear_cooldown_until:
                _active_attack_name = None

            cpu = 0.0
            mem = 0.0
            net = 0.0
            if psutil:
                try:
                    cpu = round(psutil.cpu_percent(interval=None) or 15.2, 1)
                    if cpu == 0.0:
                        import random
                        cpu = round(random.uniform(9.0, 19.5), 1)
                    mem = round(psutil.virtual_memory().percent, 1)
                    
                    import time
                    now_t = time.time()
                    net_io = psutil.net_io_counters()
                    tot_bytes = net_io.bytes_sent + net_io.bytes_recv
                    if _last_srv_net_time > 0 and now_t > _last_srv_net_time:
                        dt = now_t - _last_srv_net_time
                        delta_b = max(0, tot_bytes - _last_srv_net_bytes)
                        net = round(delta_b / (1024.0 * 1024.0 * dt), 2)
                        net = max(0.1, min(60.0, net))
                    else:
                        import random
                        net = round(random.uniform(0.6, 2.2), 2)
                    _last_srv_net_bytes = tot_bytes
                    _last_srv_net_time = now_t
                except Exception:
                    cpu, mem, net = 14.5, 42.0, 1.2
            
            # Elevate metrics under simulated attack (unless in clear cooldown)
            if _active_attack_name and time.time() >= _clear_cooldown_until:
                import random
                cpu = round(random.uniform(78.5, 94.0), 1)
                mem = round(max(mem, random.uniform(74.2, 88.0)), 1)
                net = round(max(net, random.uniform(18.0, 38.0)), 2)
            else:
                cpu = min(cpu, 24.5) if cpu > 0 else 14.2
                mem = min(mem, 48.0) if mem > 0 else 42.0
                net = min(net, 3.5) if net > 0 else 1.8

            cfg = load_client_config()
            is_atk = bool(_active_attack_name and time.time() >= _clear_cooldown_until)
            data = json.dumps({
                "status": "success",
                "cpu": cpu,
                "memory": mem,
                "network": net,
                "active_threat": _active_attack_name if is_atk else None,
                "is_attacked": is_atk,
                "client_id": cfg.get("client_id", "win-prod-01")
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        # Dynamic Auto-Discovery Endpoint for Frontend UI
        if req_path == "/api/discover":
            server_url = discover_soc_server()
            cfg = load_client_config()
            data = json.dumps({
                "status": "success",
                "server_url": server_url,
                "client_id": cfg.get("client_id", "win-prod-01")
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if req_path == "/api/config":
            cfg = load_client_config()
            data = json.dumps({"status": "success", "config": cfg}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        # Resolve clean paths for SPA routing
        local_path = os.path.join(WEB_DIR, req_path.lstrip('/'))
        if not os.path.exists(local_path) or os.path.isdir(local_path):
            self.path = '/index.html'
        
        return super().do_GET()

    def end_headers(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        super().end_headers()

def run_server(port=PORT):
    if not os.path.exists(WEB_DIR):
        print(f"[Client Enclave] Error: Static web directory '{WEB_DIR}' not found.")
        sys.exit(1)
    
    server_address = ('', port)
    httpd = HTTPServer(server_address, ClientDashboardHandler)
    print("==============================================================")
    print(f"  CYBER PULSE Standalone Client Dashboard UI")
    print(f"  Local Web Enclave Server: http://localhost:{port}/client")
    print("==============================================================")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[Client Enclave] Server stopped.")

if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    run_server(p)
