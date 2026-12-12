"""
CYBER PULSE Attack Simulation Framework - Shared Client Injection Engine
Enables client-side attack simulation against the live detection daemon without requiring external packages.
"""

import socket
import base64
import os
import json
import time
import sys
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

def get_candidate_soc_urls(host="127.0.0.1"):
    urls = []
    # Highest priority: local host endpoints if target is local
    if host in ["127.0.0.1", "localhost", "0.0.0.0"]:
        urls.extend([f"http://{host}:8000", "http://127.0.0.1:8000", "http://localhost:8000"])
    
    env_url = os.environ.get("CYBERPULSE_SOC_URL")
    if env_url:
        u = env_url.strip().rstrip("/")
        if u not in urls:
            urls.append(u)

    base_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(base_dir, "client_config.json"),
        os.path.join(base_dir, "..", "client_config.json"),
        os.path.join(base_dir, "..", "client_enclave", "client_config.json"),
        os.path.join(os.environ.get("ProgramFiles", "C:\\Program Files"), "CyberPulse Client", "client_config.json"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "CyberPulse", "client_config.json"),
        os.path.expanduser("~/.cyberpulse/client_enclave/client_config.json"),
        os.path.expanduser("~/Desktop/testattack/client_config.json"),
    ]
    for p in candidates:
        if p and os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    if cfg.get("server_url"):
                        u = str(cfg["server_url"]).strip().rstrip("/")
                        if u and u not in urls:
                            urls.append(u)
            except Exception:
                pass

    # High priority local network host IPs
    for top_url in ["http://10.97.25.2:8000", "http://192.168.229.1:8000", "http://192.168.10.3:8000"]:
        if top_url not in urls:
            urls.append(top_url)

    # Discover gateway / local subnet host IP
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.4)
        s.connect(("8.8.8.8", 80))
        my_ip = s.getsockname()[0]
        s.close()
        parts = my_ip.split(".")
        if len(parts) == 4:
            gw1 = f"http://{parts[0]}.{parts[1]}.{parts[2]}.1:8000"
            gw2 = f"http://{parts[0]}.{parts[1]}.{parts[2]}.2:8000"
            if gw1 not in urls: urls.append(gw1)
            if gw2 not in urls: urls.append(gw2)
    except Exception:
        pass

    for fallback in [f"http://{host}:8000", "http://127.0.0.1:8000", "http://localhost:8000"]:
        if fallback not in urls:
            urls.append(fallback)
    return urls

def get_soc_server_url(host="127.0.0.1"):
    candidates = get_candidate_soc_urls(host=host)
    return candidates[0] if candidates else f"http://{host}:8000"

def send_ws_payload(payload, host="127.0.0.1", port=9099, timeout=2.0):
    """
    Connects to the local CYBER PULSE Sniffer Daemon via standard library RFC 6455 WebSocket.
    Zero external dependencies required (no 'websockets' pip package needed).
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((host, port))
    except Exception as e:
        return False, f"Could not connect to sniffer daemon on {host}:{port}. ({e})"

    try:
        # 1. Perform WebSocket HTTP 101 Handshake
        key = base64.b64encode(os.urandom(16)).decode('utf-8')
        handshake = (
            f"GET / HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        s.sendall(handshake.encode('utf-8'))
        resp = s.recv(2048)
        if b"101 Switching Protocols" not in resp:
            s.close()
            return False, f"WebSocket handshake rejected by daemon on {host}:{port}"

        # 2. Frame JSON payload into RFC 6455 Masked Text Frame
        data = json.dumps(payload).encode('utf-8')
        length = len(data)
        mask = os.urandom(4)
        frame = bytearray([0x81])  # FIN bit set + text opcode (0x1)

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
        time.sleep(0.35)

        # 3. Gracefully send RFC 6455 masked close frame (Opcode 0x8)
        try:
            close_mask = os.urandom(4)
            close_frame = bytearray([0x88, 0x80]) + close_mask
            s.sendall(close_frame)
            time.sleep(0.05)
        except Exception:
            pass
        s.close()
        return True, "Payload dispatched successfully."
    except Exception as e:
        try:
            s.close()
        except Exception:
            pass
        return False, f"Socket transmission error: {e}"

def inject_attack(attack_type, title, category, model_evaluated, simulated_features, client_id="win-prod-01", host="127.0.0.1", port=9099):
    """
    Injects an attack test scenario into the CYBER PULSE Client Sniffer & Central SOC Master.
    """
    print("\n" + "="*70, flush=True)
    print(f"  CYBER PULSE CLIENT-SIDE ATTACK TEST HARNESS", flush=True)
    print("="*70, flush=True)
    print(f"[*] Scenario Name:     {title}", flush=True)
    print(f"[*] Attack Vector:     {attack_type}", flush=True)
    print(f"[*] Threat Category:   {category}", flush=True)
    print(f"[*] Evaluated Model:   {model_evaluated}", flush=True)
    print(f"[*] Client Endpoint:   {client_id}", flush=True)
    print(f"[*] Daemon Socket:     ws://{host}:{port}", flush=True)
    print("-" * 70, flush=True)
    print("[*] Simulated Feature Telemetry Signatures:", flush=True)
    for k, v in simulated_features.items():
        print(f"    - {k:28}: {v}", flush=True)
    print("-" * 70, flush=True)

    # 1. Dispatch injection command to local sniffer daemon on port 9099
    payload = {
        "action": "simulate_attack",
        "attack_type": attack_type,
        "client_id": client_id
    }

    ws_ok, ws_msg = send_ws_payload(payload, host=host, port=port)
    if ws_ok:
        print(f"[+] [SUCCESS] Attack vector [{attack_type}] injected into local sniffer daemon (ws://{host}:{port}).", flush=True)
    else:
        print(f"[*] Note: Local sniffer socket at ws://{host}:{port} ({ws_msg}).", flush=True)

    # 2. Dispatch to local client web server (port 5174) for zero-latency UI update
    for p in [5174]:
        for h in [host, "127.0.0.1", "localhost"]:
            try:
                req_local = urllib.request.Request(
                    f"http://{h}:{p}/api/simulate_attack",
                    data=json.dumps({"attack_type": attack_type, "client_id": client_id}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                urllib.request.urlopen(req_local, timeout=0.6)
                break
            except Exception:
                pass

    # 3. Dispatch guaranteed direct report & elevated telemetry to Central SOC Master
    shap_mock = [
        {"name": k, "value": 0.45, "impact": "negative"} for k in list(simulated_features.keys())[:5]
    ]
    soc_reported = False
    for soc_server in get_candidate_soc_urls(host=host):
        try:
            # Inform SOC Master of simulation
            try:
                req_sim = urllib.request.Request(
                    f"{soc_server}/api/simulate_attack",
                    data=json.dumps({"attack_type": attack_type, "client_id": client_id}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                urllib.request.urlopen(req_sim, timeout=1.0)
            except Exception:
                pass

            # Direct incident creation
            req_data = json.dumps({
                "endpoint_id": client_id,
                "vector_key": attack_type,
                "details": f"Active simulated threat vector [{title}] executed against host {client_id}. Neural boundary classification trigger.",
                "anomaly_score": 0.0514,
                "shap_top_features": shap_mock
            }).encode("utf-8")
            req = urllib.request.Request(f"{soc_server}/api/incidents/report", data=req_data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=1.5)
            print(f"[+] [SUCCESS] Incident report transmitted to Central SOC Master at {soc_server}.", flush=True)

            # Elevate endpoint telemetry under attack load
            hb_data = json.dumps({
                "client_id": client_id,
                "status": "under_attack",
                "cpu": 88.5,
                "memory": 76.2,
                "network": 24.6
            }).encode("utf-8")
            req_hb = urllib.request.Request(f"{soc_server}/api/fleet/endpoints/heartbeat/{client_id}", data=hb_data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req_hb, timeout=1.5)
            print(f"[+] [SUCCESS] Endpoint telemetry elevated to active attack load (CPU: 88.5%, RAM: 76.2%, NET: 24.6 MB/s).", flush=True)
            soc_reported = True
            break
        except Exception:
            continue
    if not soc_reported:
        print("[*] Note: Central SOC Master REST dispatch deferred (local daemon will synchronize).", flush=True)

    print("\n[+] WHAT TO OBSERVE ON YOUR DASHBOARD:", flush=True)
    print(f"    1. Client Desktop HUD (http://localhost:5174/client):", flush=True)
    print(f"       - 3D Holographic Integrity Shield turns RED: 'THREAT IDENTIFIED'", flush=True)
    print(f"       - GradientSHAP Feature Attribution chart highlights contributing malicious attributes", flush=True)
    print(f"    2. Central SOC Master (http://localhost:8000 or Desktop App):", flush=True)
    print(f"       - Global 3D Attack Hub records incident on endpoint [{client_id}]", flush=True)
    print(f"       - Threat Monitoring & Incident Logs list attack with automated SOAR Containment Playbook", flush=True)
    print("="*70 + "\n", flush=True)
    return True

def clear_simulation(host="127.0.0.1", port=9099, client_id="win-prod-01"):
    """
    Clears any active simulated attack on the sniffer daemon and Central SOC Master.
    """
    payload = {"action": "clear_attack"}
    success, msg = send_ws_payload(payload, host=host, port=port)
    if success:
        print("[+] [SUCCESS] Attack simulation cleared on local sniffer daemon.", flush=True)
    else:
        print(f"[*] Local daemon note: {msg}", flush=True)

    # Dispatch clear_attack to local port 5174
    try:
        req_c = urllib.request.Request(
            f"http://127.0.0.1:5174/api/clear_attack",
            data=json.dumps({"client_id": client_id}).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )
        urllib.request.urlopen(req_c, timeout=0.6)
    except Exception:
        pass

    for soc_server in get_candidate_soc_urls(host=host):
        try:
            req = urllib.request.Request(f"{soc_server}/api/incidents/resolve-active/{client_id}", data=b"{}", headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=1.5)
            ep_status = "online"
            try:
                ep_chk = json.loads(urllib.request.urlopen(f"{soc_server}/api/fleet/endpoints", timeout=1.0).read().decode("utf-8"))
                for ep in ep_chk.get("endpoints", []):
                    if ep.get("id", "").lower() == client_id.lower() and ep.get("status") == "offline":
                        ep_status = "offline"
                        break
            except Exception:
                pass
            hb_data = json.dumps({
                "client_id": client_id,
                "status": ep_status,
                "cpu": 14.2 if ep_status == "online" else 0.0,
                "memory": 42.0 if ep_status == "online" else 0.0,
                "network": 1.8 if ep_status == "online" else 0.0
            }).encode("utf-8")
            req_hb = urllib.request.Request(f"{soc_server}/api/fleet/endpoints/heartbeat/{client_id}", data=hb_data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req_hb, timeout=1.5)
            print(f"[+] [SUCCESS] Central SOC Master incidents cleared and baseline restored at {soc_server}.", flush=True)
            break
        except Exception:
            continue

    return True
