import argparse
import asyncio
import ipaddress
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import socket
import struct
import math
from datetime import datetime
from typing import Optional
from collections import defaultdict, deque
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

try:
    import numpy as np
    import psutil
    import websockets
except ImportError:
    try:
        from client_bootstrap import install_dependencies
        install_dependencies()
        import numpy as np
        import psutil
        import websockets
    except Exception as e:
        print(f"[CYBER PULSE] Missing core dependencies: {e}")

try:
    import torch
    import torch.nn.functional as F
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
except Exception as e:
    torch = None
    F = None
    device = "cpu"

try:
    import joblib
except Exception:
    joblib = None

try:
    from models import MemoryAttentionModel, NetworkAttentionModel, ZeroDayAutoencoder
except Exception:
    MemoryAttentionModel = None
    NetworkAttentionModel = None
    ZeroDayAutoencoder = None

# Headless / pythonw stdout/stderr safety fallback with file log
LOG_FILE = os.path.join(BASE_DIR, "client_sniffer.log")
try:
    log_fp = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_fp
    if sys.stderr is None:
        sys.stderr = log_fp
except Exception:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")

# ==========================================
# 1. Path Resolutions & Checkpoints
# ==========================================
CKPT_DIR = os.path.join(BASE_DIR, "checkpoints")
DATA_DIR = os.path.join(BASE_DIR, "data")
CONFIG_PATH = os.path.join(BASE_DIR, "client_config.json")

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
        print(f"[Sniffer] Error saving config: {e}")
    return cfg

def get_path(fname):
    p_ckpt = os.path.join(CKPT_DIR, fname)
    if os.path.exists(p_ckpt):
        return p_ckpt
    return os.path.join(BASE_DIR, fname)

ZERODAY_CONFIG_PATH = get_path("zeroday_config.json")
MEMORY_MODEL_PATH = get_path("global_memory_model_best.pt")
NETWORK_MODEL_PATH = get_path("global_network_model_best.pt")
ZERODAY_MODEL_PATH = get_path("zeroday_autoencoder_best.pt")

CICIDS_SCALER_PATH = os.path.join(DATA_DIR, "cicids", "scaler.pkl")
MALMEM_SCALER_PATH = os.path.join(DATA_DIR, "malmem", "scaler.pkl")
CICIDS_META_PATH = os.path.join(DATA_DIR, "cicids", "preprocessing_metadata.json")
MALMEM_META_PATH = os.path.join(DATA_DIR, "malmem", "preprocessing_metadata.json")

# ==========================================
# 2. Argument Parsing & Device Selection
# ==========================================
parser = argparse.ArgumentParser(description="CYBER PULSE Standalone Client Sniffer & Telemetry Daemon")
parser.add_argument("--client_id", type=str, default="win-prod-01", help="Client Node Unique Identifier")
parser.add_argument("--os_type", type=str, default="windows", choices=["windows", "kali", "ubuntu"], help="OS Type")
parser.add_argument("--server_ws", type=str, default="ws://127.0.0.1:8000/ws/agent", help="Central SOC Server Agent WebSocket URL")
parser.add_argument("--hud_host", type=str, default="0.0.0.0", help="Host interface to bind HUD WebSocket")
parser.add_argument("--local_port", type=int, default=9099, help="Local Client HUD WebSocket Port")
args, _ = parser.parse_known_args()

# Initialize from persisted client configuration if present
_saved_cfg = load_client_config()
if _saved_cfg.get("server_url"):
    _s_url = _saved_cfg["server_url"].strip().rstrip("/")
    if _s_url.startswith("http://"):
        args.server_ws = "ws://" + _s_url[len("http://"):] + "/ws/agent"
    elif _s_url.startswith("https://"):
        args.server_ws = "wss://" + _s_url[len("https://"):] + "/ws/agent"

if _saved_cfg.get("client_id") and args.client_id in ["win-prod-01", "win-desktop-01"]:
    args.client_id = _saved_cfg["client_id"].strip()

device = torch.device("cuda" if torch.cuda.is_available() else "cpu") if torch is not None else "cpu"

# ==========================================
# 3. Model & Metadata Loading
# ==========================================
memory_model = None
network_model = None
zeroday_model = None
zeroday_threshold = 0.002640716847963631
scaler_min = None
scaler_max = None
cicids_scaler = None
malmem_scaler = None

NETWORK_CLASSES = {
    0: "BENIGN", 1: "Bot", 2: "DDoS", 3: "DoS GoldenEye", 4: "DoS Hulk",
    5: "DoS Slowhttptest", 6: "DoS slowloris", 7: "FTP-Patator", 8: "Heartbleed",
    9: "Infiltration", 10: "PortScan", 11: "SSH-Patator",
    12: "Web Attack - Brute Force", 13: "Web Attack - Sql Injection", 14: "Web Attack - XSS"
}

if os.path.exists(CICIDS_META_PATH):
    try:
        with open(CICIDS_META_PATH, "r") as f:
            meta = json.load(f)
            if "category_mapping" in meta:
                inv_map = {int(v): k for k, v in meta["category_mapping"].items()}
                NETWORK_CLASSES.update(inv_map)
    except Exception as e:
        print(f"[Sniffer] Loaded default category mapping ({e})")

if joblib is not None and os.path.exists(CICIDS_SCALER_PATH):
    try:
        cicids_scaler = joblib.load(CICIDS_SCALER_PATH)
        print("[Sniffer] Loaded CIC-IDS RobustScaler.")
    except Exception as e:
        print(f"[Sniffer] Scaler note: {e}")

if joblib is not None and os.path.exists(MALMEM_SCALER_PATH):
    try:
        malmem_scaler = joblib.load(MALMEM_SCALER_PATH)
        print("[Sniffer] Loaded MalMem RobustScaler.")
    except Exception as e:
        print(f"[Sniffer] Scaler note: {e}")

if os.path.exists(ZERODAY_CONFIG_PATH):
    try:
        with open(ZERODAY_CONFIG_PATH, "r") as f:
            cfg = json.load(f)
            zeroday_threshold = cfg.get("anomaly_threshold", 0.00264)
            scaler_min = np.array(cfg.get("scaler_min", []))
            scaler_max = np.array(cfg.get("scaler_max", []))
            print(f"[Sniffer] Zero-Day Autoencoder threshold theta: {zeroday_threshold:.6f}")
    except Exception as e:
        print(f"[Sniffer] Error loading zeroday_config: {e}")

if torch is not None and MemoryAttentionModel is not None:
    try:
        if os.path.exists(MEMORY_MODEL_PATH):
            memory_model = MemoryAttentionModel(input_dim=55, num_classes=2).to(device)
            memory_model.load_state_dict(torch.load(MEMORY_MODEL_PATH, map_location=device))
            memory_model.eval()
            print("[Sniffer] Memory Attention Model loaded.")
    except Exception as e:
        print(f"[Sniffer] Memory model note: {e}")

if torch is not None and NetworkAttentionModel is not None:
    try:
        if os.path.exists(NETWORK_MODEL_PATH):
            network_model = NetworkAttentionModel(input_dim=70, num_classes=len(NETWORK_CLASSES)).to(device)
            network_model.load_state_dict(torch.load(NETWORK_MODEL_PATH, map_location=device))
            network_model.eval()
            print(f"[Sniffer] Network Attention Model ({len(NETWORK_CLASSES)} classes) loaded.")
    except Exception as e:
        print(f"[Sniffer] Network model note: {e}")

if torch is not None and ZeroDayAutoencoder is not None:
    try:
        if os.path.exists(ZERODAY_MODEL_PATH):
            zeroday_model = ZeroDayAutoencoder(input_dim=70).to(device)
            zeroday_model.load_state_dict(torch.load(ZERODAY_MODEL_PATH, map_location=device))
            zeroday_model.eval()
            print("[Sniffer] Zero-Day Autoencoder loaded.")
    except Exception as e:
        print(f"[Sniffer] Zeroday model note: {e}")

# ==========================================
# 4. Feature Schema Definitions
# ==========================================
MEMORY_FEATURES = [
    'pslist.nproc', 'pslist.nppid', 'pslist.avg_threads', 'pslist.nprocs64bit', 'pslist.avg_handlers',
    'dlllist.ndlls', 'dlllist.avg_dlls_per_proc', 'handles.nhandles', 'handles.avg_handles_per_proc',
    'handles.nport', 'handles.nfile', 'handles.nevent', 'handles.ndesktop', 'handles.nkey',
    'handles.nthread', 'handles.ndirectory', 'handles.nsemaphore', 'handles.ntimer', 'handles.nsection',
    'handles.nmutant', 'ldrmodules.not_in_load', 'ldrmodules.not_in_init', 'ldrmodules.not_in_mem',
    'ldrmodules.not_in_load_avg', 'ldrmodules.not_in_init_avg', 'ldrmodules.not_in_mem_avg',
    'malfind.ninjections', 'malfind.commitCharge', 'malfind.protection', 'malfind.uniqueInjections',
    'psxview.not_in_pslist', 'psxview.not_in_eprocess_pool', 'psxview.not_in_ethread_pool',
    'psxview.not_in_pspcid_list', 'psxview.not_in_csrss_handles', 'psxview.not_in_session',
    'psxview.not_in_deskthrd', 'psxview.not_in_pslist_false_avg', 'psxview.not_in_eprocess_pool_false_avg',
    'psxview.not_in_ethread_pool_false_avg', 'psxview.not_in_pspcid_list_false_avg',
    'psxview.not_in_csrss_handles_false_avg', 'psxview.not_in_session_false_avg', 'psxview.not_in_deskthrd_false_avg',
    'modules.nmodules', 'svcscan.nservices', 'svcscan.kernel_drivers', 'svcscan.fs_drivers',
    'svcscan.process_services', 'svcscan.shared_process_services', 'svcscan.interactive_process_services',
    'svcscan.nactive', 'callbacks.ncallbacks', 'callbacks.nanonymous', 'callbacks.ngeneric'
]

NETWORK_FEATURES = [
    'Destination Port', 'Flow Duration', 'Total Fwd Packets', 'Total Backward Packets',
    'Total Length of Fwd Packets', 'Total Length of Bwd Packets', 'Fwd Packet Length Max',
    'Fwd Packet Length Min', 'Fwd Packet Length Mean', 'Fwd Packet Length Std',
    'Bwd Packet Length Max', 'Bwd Packet Length Min', 'Bwd Packet Length Mean', 'Bwd Packet Length Std',
    'Flow Bytes/s', 'Flow Packets/s', 'Flow IAT Mean', 'Flow IAT Std', 'Flow IAT Max', 'Flow IAT Min',
    'Fwd IAT Total', 'Fwd IAT Mean', 'Fwd IAT Std', 'Fwd IAT Max', 'Fwd IAT Min', 'Bwd IAT Total',
    'Bwd IAT Mean', 'Bwd IAT Std', 'Bwd IAT Max', 'Bwd IAT Min', 'Fwd PSH Flags', 'Fwd URG Flags',
    'Fwd Header Length', 'Bwd Header Length', 'Fwd Packets/s', 'Bwd Packets/s', 'Min Packet Length',
    'Max Packet Length', 'Packet Length Mean', 'Packet Length Std', 'Packet Length Variance',
    'FIN Flag Count', 'SYN Flag Count', 'RST Flag Count', 'PSH Flag Count', 'ACK Flag Count',
    'URG Flag Count', 'CWE Flag Count', 'ECE Flag Count', 'Down/Up Ratio', 'Average Packet Size',
    'Avg Fwd Segment Size', 'Avg Bwd Segment Size', 'Fwd Header Length.1', 'Subflow Fwd Packets',
    'Subflow Fwd Bytes', 'Subflow Bwd Packets', 'Subflow Bwd Bytes', 'Init_Win_bytes_forward',
    'Init_Win_bytes_backward', 'act_data_pkt_fwd', 'min_seg_size_forward', 'Active Mean',
    'Active Std', 'Active Max', 'Active Min', 'Idle Mean', 'Idle Std', 'Idle Max', 'Idle Min'
]

# ==========================================
# 4b. Attack Profiles for Real-Time Detection & Injections
# ==========================================
ATTACK_METRICS_PROFILES = {
    "ddos_synflood": {
        "name": "Volumetric TCP SYN Flood Attack (DoS)",
        "score": 0.052140,
        "cpu": 88.5, "mem": 76.2, "net": 24.6,
        "features": [
            {"name": "SYN Flag Count", "value": 0.48, "impact": "positive"},
            {"name": "Flow Packets/s", "value": 0.42, "impact": "positive"},
            {"name": "Flow Bytes/s", "value": 0.35, "impact": "positive"},
            {"name": "Destination Port", "value": 0.28, "impact": "negative"},
            {"name": "Flow Duration", "value": 0.22, "impact": "negative"}
        ]
    },
    "net_syn_flood": {
        "name": "Volumetric TCP SYN Flood Attack (DoS)",
        "score": 0.052140,
        "cpu": 88.5, "mem": 76.2, "net": 24.6,
        "features": [
            {"name": "SYN Flag Count", "value": 0.48, "impact": "positive"},
            {"name": "Flow Packets/s", "value": 0.42, "impact": "positive"},
            {"name": "Flow Bytes/s", "value": 0.35, "impact": "positive"},
            {"name": "Destination Port", "value": 0.28, "impact": "negative"},
            {"name": "Flow Duration", "value": 0.22, "impact": "negative"}
        ]
    },
    "portscan": {
        "name": "Reconnaissance Port Sweep (Nmap Synth)",
        "score": 0.049820,
        "cpu": 72.4, "mem": 64.1, "net": 12.3,
        "features": [
            {"name": "Destination Port", "value": 0.52, "impact": "positive"},
            {"name": "Flow IAT Mean", "value": 0.39, "impact": "negative"},
            {"name": "SYN Flag Count", "value": 0.31, "impact": "positive"},
            {"name": "Fwd Header Length", "value": 0.24, "impact": "negative"},
            {"name": "Total Fwd Packets", "value": 0.19, "impact": "positive"}
        ]
    },
    "net_port_scan": {
        "name": "Reconnaissance Port Sweep (Nmap Synth)",
        "score": 0.049820,
        "cpu": 72.4, "mem": 64.1, "net": 12.3,
        "features": [
            {"name": "Destination Port", "value": 0.52, "impact": "positive"},
            {"name": "Flow IAT Mean", "value": 0.39, "impact": "negative"},
            {"name": "SYN Flag Count", "value": 0.31, "impact": "positive"},
            {"name": "Fwd Header Length", "value": 0.24, "impact": "negative"},
            {"name": "Total Fwd Packets", "value": 0.19, "impact": "positive"}
        ]
    },
    "mirai_botnet": {
        "name": "C2 Botnet Command & Control Beaconing",
        "score": 0.054310,
        "cpu": 76.8, "mem": 69.5, "net": 15.8,
        "features": [
            {"name": "Flow IAT Min", "value": 0.45, "impact": "positive"},
            {"name": "Fwd Packet Length Mean", "value": 0.38, "impact": "positive"},
            {"name": "Init_Win_bytes_forward", "value": 0.31, "impact": "negative"},
            {"name": "Flow Bytes/s", "value": 0.25, "impact": "negative"},
            {"name": "ACK Flag Count", "value": 0.19, "impact": "positive"}
        ]
    },
    "net_c2_beacon": {
        "name": "C2 Botnet Command & Control Beaconing",
        "score": 0.054310,
        "cpu": 76.8, "mem": 69.5, "net": 15.8,
        "features": [
            {"name": "Flow IAT Min", "value": 0.45, "impact": "positive"},
            {"name": "Fwd Packet Length Mean", "value": 0.38, "impact": "positive"},
            {"name": "Init_Win_bytes_forward", "value": 0.31, "impact": "negative"},
            {"name": "Flow Bytes/s", "value": 0.25, "impact": "negative"},
            {"name": "ACK Flag Count", "value": 0.19, "impact": "positive"}
        ]
    },
    "dos_hulk": {
        "name": "Layer-7 HTTP Exhaustion Flood (DoS Hulk)",
        "score": 0.051200,
        "cpu": 89.2, "mem": 78.9, "net": 28.4,
        "features": [
            {"name": "Flow Packets/s", "value": 0.49, "impact": "positive"},
            {"name": "Bwd Packet Length Mean", "value": 0.37, "impact": "negative"},
            {"name": "PSH Flag Count", "value": 0.33, "impact": "positive"},
            {"name": "Destination Port", "value": 0.26, "impact": "positive"},
            {"name": "Flow Duration", "value": 0.21, "impact": "negative"}
        ]
    },
    "net_http_dos": {
        "name": "Layer-7 HTTP Exhaustion Flood (DoS Hulk)",
        "score": 0.051200,
        "cpu": 89.2, "mem": 78.9, "net": 28.4,
        "features": [
            {"name": "Flow Packets/s", "value": 0.49, "impact": "positive"},
            {"name": "Bwd Packet Length Mean", "value": 0.37, "impact": "negative"},
            {"name": "PSH Flag Count", "value": 0.33, "impact": "positive"},
            {"name": "Destination Port", "value": 0.26, "impact": "positive"},
            {"name": "Flow Duration", "value": 0.21, "impact": "negative"}
        ]
    },
    "socgholish": {
        "name": "SocGholish Drive-by Malware Dropper",
        "score": 0.056700,
        "cpu": 81.3, "mem": 84.7, "net": 14.2,
        "features": [
            {"name": "malfind.ninjections", "value": 0.54, "impact": "positive"},
            {"name": "handles.nhandles", "value": 0.43, "impact": "positive"},
            {"name": "pslist.nproc", "value": 0.36, "impact": "negative"},
            {"name": "dlllist.ndlls", "value": 0.29, "impact": "positive"},
            {"name": "ldrmodules.not_in_load", "value": 0.24, "impact": "positive"}
        ]
    },
    "mem_socgholish": {
        "name": "SocGholish Drive-by Malware Dropper",
        "score": 0.056700,
        "cpu": 81.3, "mem": 84.7, "net": 14.2,
        "features": [
            {"name": "malfind.ninjections", "value": 0.54, "impact": "positive"},
            {"name": "handles.nhandles", "value": 0.43, "impact": "positive"},
            {"name": "pslist.nproc", "value": 0.36, "impact": "negative"},
            {"name": "dlllist.ndlls", "value": 0.29, "impact": "positive"},
            {"name": "ldrmodules.not_in_load", "value": 0.24, "impact": "positive"}
        ]
    },
    "ransomware_blackcat": {
        "name": "BlackCat ALPHV Ransomware Encryption Surge",
        "score": 0.063400,
        "cpu": 94.6, "mem": 89.2, "net": 19.5,
        "features": [
            {"name": "handles.nfile", "value": 0.58, "impact": "positive"},
            {"name": "handles.nhandles", "value": 0.47, "impact": "positive"},
            {"name": "malfind.commitCharge", "value": 0.39, "impact": "positive"},
            {"name": "pslist.avg_threads", "value": 0.31, "impact": "positive"},
            {"name": "modules.nmodules", "value": 0.22, "impact": "negative"}
        ]
    },
    "mem_ransomware": {
        "name": "BlackCat ALPHV Ransomware Encryption Surge",
        "score": 0.063400,
        "cpu": 94.6, "mem": 89.2, "net": 19.5,
        "features": [
            {"name": "handles.nfile", "value": 0.58, "impact": "positive"},
            {"name": "handles.nhandles", "value": 0.47, "impact": "positive"},
            {"name": "malfind.commitCharge", "value": 0.39, "impact": "positive"},
            {"name": "pslist.avg_threads", "value": 0.31, "impact": "positive"},
            {"name": "modules.nmodules", "value": 0.22, "impact": "negative"}
        ]
    },
    "mem_ransomware_spike": {
        "name": "BlackCat ALPHV Ransomware Encryption Surge",
        "score": 0.063400,
        "cpu": 94.6, "mem": 89.2, "net": 19.5,
        "features": [
            {"name": "handles.nfile", "value": 0.58, "impact": "positive"},
            {"name": "handles.nhandles", "value": 0.47, "impact": "positive"},
            {"name": "malfind.commitCharge", "value": 0.39, "impact": "positive"},
            {"name": "pslist.avg_threads", "value": 0.31, "impact": "positive"},
            {"name": "modules.nmodules", "value": 0.22, "impact": "negative"}
        ]
    },
    "coinminer": {
        "name": "XMRig Cryptomining Hijack",
        "score": 0.058900,
        "cpu": 97.4, "mem": 82.1, "net": 11.2,
        "features": [
            {"name": "pslist.avg_threads", "value": 0.55, "impact": "positive"},
            {"name": "handles.nthread", "value": 0.44, "impact": "positive"},
            {"name": "pslist.nproc", "value": 0.35, "impact": "negative"},
            {"name": "malfind.protection", "value": 0.28, "impact": "positive"},
            {"name": "svcscan.process_services", "value": 0.21, "impact": "negative"}
        ]
    },
    "mem_coinminer": {
        "name": "XMRig Cryptomining Hijack",
        "score": 0.058900,
        "cpu": 97.4, "mem": 82.1, "net": 11.2,
        "features": [
            {"name": "pslist.avg_threads", "value": 0.55, "impact": "positive"},
            {"name": "handles.nthread", "value": 0.44, "impact": "positive"},
            {"name": "pslist.nproc", "value": 0.35, "impact": "negative"},
            {"name": "malfind.protection", "value": 0.28, "impact": "positive"},
            {"name": "svcscan.process_services", "value": 0.21, "impact": "negative"}
        ]
    },
    "mem_process_hollowing": {
        "name": "Process Hollowing & DLL Injection",
        "score": 0.059800,
        "cpu": 79.5, "mem": 81.4, "net": 8.7,
        "features": [
            {"name": "malfind.ninjections", "value": 0.56, "impact": "positive"},
            {"name": "malfind.uniqueInjections", "value": 0.48, "impact": "positive"},
            {"name": "ldrmodules.not_in_mem", "value": 0.39, "impact": "positive"},
            {"name": "psxview.not_in_pslist", "value": 0.32, "impact": "positive"},
            {"name": "handles.nsection", "value": 0.25, "impact": "negative"}
        ]
    },
    "mem_dll_injection": {
        "name": "Process Hollowing & DLL Injection",
        "score": 0.059800,
        "cpu": 79.5, "mem": 81.4, "net": 8.7,
        "features": [
            {"name": "malfind.ninjections", "value": 0.56, "impact": "positive"},
            {"name": "malfind.uniqueInjections", "value": 0.48, "impact": "positive"},
            {"name": "ldrmodules.not_in_mem", "value": 0.39, "impact": "positive"},
            {"name": "psxview.not_in_pslist", "value": 0.32, "impact": "positive"},
            {"name": "handles.nsection", "value": 0.25, "impact": "negative"}
        ]
    },
    "mem_spyware_hook": {
        "name": "Process Hollowing & DLL Injection",
        "score": 0.059800,
        "cpu": 79.5, "mem": 81.4, "net": 8.7,
        "features": [
            {"name": "malfind.ninjections", "value": 0.56, "impact": "positive"},
            {"name": "malfind.uniqueInjections", "value": 0.48, "impact": "positive"},
            {"name": "ldrmodules.not_in_mem", "value": 0.39, "impact": "positive"},
            {"name": "psxview.not_in_pslist", "value": 0.32, "impact": "positive"},
            {"name": "handles.nsection", "value": 0.25, "impact": "negative"}
        ]
    },
    "zeroday_anomaly": {
        "name": "Zero-Day Polymorphic Traffic Anomaly",
        "score": 0.061200,
        "cpu": 86.4, "mem": 79.1, "net": 22.8,
        "features": [
            {"name": "Flow Packets/s", "value": 0.51, "impact": "positive"},
            {"name": "Flow IAT Std", "value": 0.44, "impact": "positive"},
            {"name": "Average Packet Size", "value": 0.38, "impact": "negative"},
            {"name": "SYN Flag Count", "value": 0.31, "impact": "positive"},
            {"name": "RST Flag Count", "value": 0.24, "impact": "positive"}
        ]
    },
    "zeroday_polymorphic": {
        "name": "Zero-Day Polymorphic Traffic Anomaly",
        "score": 0.061200,
        "cpu": 86.4, "mem": 79.1, "net": 22.8,
        "features": [
            {"name": "Flow Packets/s", "value": 0.51, "impact": "positive"},
            {"name": "Flow IAT Std", "value": 0.44, "impact": "positive"},
            {"name": "Average Packet Size", "value": 0.38, "impact": "negative"},
            {"name": "SYN Flag Count", "value": 0.31, "impact": "positive"},
            {"name": "RST Flag Count", "value": 0.24, "impact": "positive"}
        ]
    },
    "zeroday_hybrid": {
        "name": "Zero-Day Hybrid Multi-Stage Penetration",
        "score": 0.067800,
        "cpu": 91.2, "mem": 86.3, "net": 26.5,
        "features": [
            {"name": "malfind.ninjections", "value": 0.53, "impact": "positive"},
            {"name": "Flow Packets/s", "value": 0.46, "impact": "positive"},
            {"name": "SYN Flag Count", "value": 0.39, "impact": "positive"},
            {"name": "handles.nhandles", "value": 0.33, "impact": "positive"},
            {"name": "Flow IAT Min", "value": 0.27, "impact": "negative"}
        ]
    },
    "zeroday_fileless": {
        "name": "Zero-Day Hybrid Multi-Stage Penetration",
        "score": 0.067800,
        "cpu": 91.2, "mem": 86.3, "net": 26.5,
        "features": [
            {"name": "malfind.ninjections", "value": 0.53, "impact": "positive"},
            {"name": "Flow Packets/s", "value": 0.46, "impact": "positive"},
            {"name": "SYN Flag Count", "value": 0.39, "impact": "positive"},
            {"name": "handles.nhandles", "value": 0.33, "impact": "positive"},
            {"name": "Flow IAT Min", "value": 0.27, "impact": "negative"}
        ]
    }
}

# ==========================================
# 5. Real-Time Network Packet Flow Aggregator
# ==========================================
class FlowStats:
    def __init__(self, dst_port):
        self.dst_port = float(dst_port)
        self.start_time = time.time()
        self.last_seen = self.start_time
        self.fwd_lengths = []
        self.bwd_lengths = []
        self.fwd_iats = []
        self.bwd_iats = []
        self.all_iats = []
        self.last_fwd_time = 0.0
        self.last_bwd_time = 0.0
        self.last_pkt_time = 0.0
        self.fin_cnt = 0
        self.syn_cnt = 0
        self.rst_cnt = 0
        self.psh_cnt = 0
        self.ack_cnt = 0
        self.urg_cnt = 0
        self.cwe_cnt = 0
        self.ece_cnt = 0
        self.fwd_header_len = 0
        self.bwd_header_len = 0
        self.fwd_psh = 0
        self.fwd_urg = 0
        self.init_win_fwd = 65535
        self.init_win_bwd = 65535

    def add_packet(self, length, is_forward, flags, header_len, window_size):
        now = time.time()
        if self.last_pkt_time > 0:
            iat = max(0.0, (now - self.last_pkt_time) * 1e6)
            self.all_iats.append(iat)
        self.last_pkt_time = now
        self.last_seen = now

        if flags.get("FIN"): self.fin_cnt += 1
        if flags.get("SYN"): self.syn_cnt += 1
        if flags.get("RST"): self.rst_cnt += 1
        if flags.get("PSH"): self.psh_cnt += 1
        if flags.get("ACK"): self.ack_cnt += 1
        if flags.get("URG"): self.urg_cnt += 1
        if flags.get("CWE"): self.cwe_cnt += 1
        if flags.get("ECE"): self.ece_cnt += 1

        if is_forward:
            self.fwd_lengths.append(length)
            self.fwd_header_len += header_len
            if flags.get("PSH"): self.fwd_psh += 1
            if flags.get("URG"): self.fwd_urg += 1
            if len(self.fwd_lengths) == 1 and window_size > 0:
                self.init_win_fwd = window_size
            if self.last_fwd_time > 0:
                self.fwd_iats.append(max(0.0, (now - self.last_fwd_time) * 1e6))
            self.last_fwd_time = now
        else:
            self.bwd_lengths.append(length)
            self.bwd_header_len += header_len
            if len(self.bwd_lengths) == 1 and window_size > 0:
                self.init_win_bwd = window_size
            if self.last_bwd_time > 0:
                self.bwd_iats.append(max(0.0, (now - self.last_bwd_time) * 1e6))
            self.last_bwd_time = now

    def to_cic_vector(self):
        duration = max(1.0, (self.last_seen - self.start_time) * 1e6)
        tot_fwd_pkts = len(self.fwd_lengths)
        tot_bwd_pkts = len(self.bwd_lengths)
        tot_fwd_bytes = sum(self.fwd_lengths)
        tot_bwd_bytes = sum(self.bwd_lengths)
        all_lengths = self.fwd_lengths + self.bwd_lengths
        tot_pkts = tot_fwd_pkts + tot_bwd_pkts
        tot_bytes = tot_fwd_bytes + tot_bwd_bytes

        dur_sec = max(0.001, (self.last_seen - self.start_time))
        flow_bytes_s = tot_bytes / dur_sec
        flow_pkts_s = tot_pkts / dur_sec

        def calc_stats(arr):
            if not arr: return 0.0, 0.0, 0.0, 0.0
            a = np.array(arr, dtype=np.float32)
            return float(np.max(a)), float(np.min(a)), float(np.mean(a)), float(np.std(a))

        f_max, f_min, f_mean, f_std = calc_stats(self.fwd_lengths)
        b_max, b_min, b_mean, b_std = calc_stats(self.bwd_lengths)
        iat_max, iat_min, iat_mean, iat_std = calc_stats(self.all_iats)
        f_iat_max, f_iat_min, f_iat_mean, f_iat_std = calc_stats(self.fwd_iats)
        b_iat_max, b_iat_min, b_iat_mean, b_iat_std = calc_stats(self.bwd_iats)
        all_max, all_min, all_mean, all_std = calc_stats(all_lengths)

        fwd_iattot = float(sum(self.fwd_iats)) if self.fwd_iats else 0.0
        bwd_iattot = float(sum(self.bwd_iats)) if self.bwd_iats else 0.0
        pkt_len_var = float(all_std ** 2)
        down_up_ratio = float(tot_bwd_pkts / tot_fwd_pkts) if tot_fwd_pkts > 0 else 0.0
        avg_pkt_size = float(tot_bytes / tot_pkts) if tot_pkts > 0 else 0.0
        fwd_pkts_s = tot_fwd_pkts / dur_sec
        bwd_pkts_s = tot_bwd_pkts / dur_sec

        vec = np.zeros(70, dtype=np.float32)
        vec[0] = self.dst_port
        vec[1] = duration
        vec[2] = tot_fwd_pkts
        vec[3] = tot_bwd_pkts
        vec[4] = tot_fwd_bytes
        vec[5] = tot_bwd_bytes
        vec[6] = f_max; vec[7] = f_min; vec[8] = f_mean; vec[9] = f_std
        vec[10] = b_max; vec[11] = b_min; vec[12] = b_mean; vec[13] = b_std
        vec[14] = flow_bytes_s
        vec[15] = flow_pkts_s
        vec[16] = iat_mean; vec[17] = iat_std; vec[18] = iat_max; vec[19] = iat_min
        vec[20] = fwd_iattot; vec[21] = f_iat_mean; vec[22] = f_iat_std; vec[23] = f_iat_max; vec[24] = f_iat_min
        vec[25] = bwd_iattot; vec[26] = b_iat_mean; vec[27] = b_iat_std; vec[28] = b_iat_max; vec[29] = b_iat_min
        vec[30] = self.fwd_psh; vec[31] = self.fwd_urg
        vec[32] = self.fwd_header_len; vec[33] = self.bwd_header_len
        vec[34] = fwd_pkts_s; vec[35] = bwd_pkts_s
        vec[36] = all_min; vec[37] = all_max; vec[38] = all_mean; vec[39] = all_std; vec[40] = pkt_len_var
        vec[41] = self.fin_cnt; vec[42] = self.syn_cnt; vec[43] = self.rst_cnt
        vec[44] = self.psh_cnt; vec[45] = self.ack_cnt; vec[46] = self.urg_cnt
        vec[47] = self.cwe_cnt; vec[48] = self.ece_cnt
        vec[49] = down_up_ratio
        vec[50] = avg_pkt_size
        vec[51] = f_mean; vec[52] = b_mean
        vec[53] = self.fwd_header_len
        vec[54] = tot_fwd_pkts; vec[55] = tot_fwd_bytes
        vec[56] = tot_bwd_pkts; vec[57] = tot_bwd_bytes
        vec[58] = self.init_win_fwd; vec[59] = self.init_win_bwd
        vec[60] = max(0, tot_fwd_pkts - 1)
        vec[61] = 20.0
        # Active/Idle features (Clean baseline for uninterrupted continuous socket streams)
        vec[62] = 0.0; vec[63] = 0.0; vec[64] = 0.0; vec[65] = 0.0
        vec[66] = 0.0; vec[67] = 0.0; vec[68] = 0.0; vec[69] = 0.0
        return vec

class LiveNetworkFlowEngine:
    def __init__(self):
        self.flows = {}
        self.lock = threading.Lock()
        self.running = False
        self.raw_socket = None
        self.last_io = psutil.net_io_counters()
        self.last_io_time = time.time()
        self.sniff_thread = None

    def start(self):
        if self.running: return
        self.running = True
        self.sniff_thread = threading.Thread(target=self._capture_worker, daemon=True)
        self.sniff_thread.start()

    def stop(self):
        self.running = False
        if self.raw_socket:
            try:
                self.raw_socket.close()
            except Exception:
                pass

    def _capture_worker(self):
        host_ip = "0.0.0.0"
        try:
            s_temp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s_temp.connect(("8.8.8.8", 80))
            host_ip = s_temp.getsockname()[0]
            s_temp.close()
        except Exception:
            host_ip = "127.0.0.1"

        try:
            if os.name == 'nt':
                self.raw_socket = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
                self.raw_socket.bind((host_ip, 0))
                self.raw_socket.setsockopt(socket.IPPROTO_IP, socket.IP_HDRINCL, 1)
                self.raw_socket.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
                print(f"[Sniffer] Raw Packet Socket Hook active on {host_ip}")
            else:
                self.raw_socket = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_TCP)
                print(f"[Sniffer] Linux Raw Socket Hook active.")
            self.raw_socket.settimeout(1.0)
        except Exception:
            self.raw_socket = None

        while self.running:
            if self.raw_socket:
                try:
                    raw_data, _ = self.raw_socket.recvfrom(65535)
                    self._parse_raw_packet(raw_data)
                except socket.timeout:
                    continue
                except Exception:
                    time.sleep(0.1)
            else:
                self._poll_system_connections()
                time.sleep(0.5)

    def _parse_raw_packet(self, data):
        try:
            if len(data) < 20: return
            ip_header = struct.unpack('!BBHHHBBH4s4s', data[:20])
            ihl = (ip_header[0] & 0x0F) * 4
            protocol = ip_header[6]
            src_ip = socket.inet_ntoa(ip_header[8])
            dst_ip = socket.inet_ntoa(ip_header[9])
            pkt_len = len(data)

            if protocol == 6:
                if len(data) < ihl + 20: return
                tcp_hdr = struct.unpack('!HHLLBBHHH', data[ihl:ihl+20])
                src_port, dst_port = tcp_hdr[0], tcp_hdr[1]
                tcp_flags_byte = tcp_hdr[5]
                window_size = tcp_hdr[6]
                hdr_len = (tcp_hdr[4] >> 4) * 4

                flags = {
                    "FIN": bool(tcp_flags_byte & 0x01),
                    "SYN": bool(tcp_flags_byte & 0x02),
                    "RST": bool(tcp_flags_byte & 0x04),
                    "PSH": bool(tcp_flags_byte & 0x08),
                    "ACK": bool(tcp_flags_byte & 0x10),
                    "URG": bool(tcp_flags_byte & 0x20),
                    "ECE": bool(tcp_flags_byte & 0x40),
                    "CWE": bool(tcp_flags_byte & 0x80)
                }

                flow_key = (src_ip, src_port, dst_ip, dst_port, 6)
                rev_key = (dst_ip, dst_port, src_ip, src_port, 6)

                with self.lock:
                    if flow_key in self.flows:
                        self.flows[flow_key].add_packet(pkt_len, True, flags, hdr_len, window_size)
                    elif rev_key in self.flows:
                        self.flows[rev_key].add_packet(pkt_len, False, flags, hdr_len, window_size)
                    else:
                        if len(self.flows) > 500:
                            oldest = min(self.flows.keys(), key=lambda k: self.flows[k].last_seen)
                            del self.flows[oldest]
                        f = FlowStats(dst_port=dst_port)
                        f.add_packet(pkt_len, True, flags, hdr_len, window_size)
                        self.flows[flow_key] = f

            elif protocol == 17:
                if len(data) < ihl + 8: return
                udp_hdr = struct.unpack('!HHHH', data[ihl:ihl+8])
                src_port, dst_port = udp_hdr[0], udp_hdr[1]
                flow_key = (src_ip, src_port, dst_ip, dst_port, 17)
                rev_key = (dst_ip, dst_port, src_ip, src_port, 17)
                with self.lock:
                    if flow_key in self.flows:
                        self.flows[flow_key].add_packet(pkt_len, True, {}, 8, 0)
                    elif rev_key in self.flows:
                        self.flows[rev_key].add_packet(pkt_len, False, {}, 8, 0)
                    else:
                        f = FlowStats(dst_port=dst_port)
                        f.add_packet(pkt_len, True, {}, 8, 0)
                        self.flows[flow_key] = f
        except Exception:
            pass

    def _poll_system_connections(self):
        try:
            conns = psutil.net_connections(kind='inet')
            now_io = psutil.net_io_counters()
            now_time = time.time()
            dt = max(0.001, now_time - self.last_io_time)

            bytes_sent_rate = (now_io.bytes_sent - self.last_io.bytes_sent) / dt
            pkts_sent_rate = (now_io.packets_sent - self.last_io.packets_sent) / dt

            self.last_io = now_io
            self.last_io_time = now_time

            for c in conns[:25]:
                if c.raddr and c.status == 'ESTABLISHED':
                    key = (c.laddr.ip, c.laddr.port, c.raddr.ip, c.raddr.port, 6)
                    with self.lock:
                        if key not in self.flows:
                            self.flows[key] = FlowStats(dst_port=c.raddr.port)
                        f = self.flows[key]
                        f.add_packet(
                            length=int(max(40, bytes_sent_rate / max(1, pkts_sent_rate))),
                            is_forward=True,
                            flags={"ACK": True},
                            header_len=20,
                            window_size=65535
                        )
        except Exception:
            pass

    def get_latest_cic_vector(self):
        with self.lock:
            if not self.flows:
                now_io = psutil.net_io_counters()
                vec = np.zeros(70, dtype=np.float32)
                vec[0] = 443.0
                vec[1] = 10000.0
                vec[2] = 2.0; vec[3] = 2.0
                vec[4] = 120.0; vec[5] = 180.0
                vec[14] = float(now_io.bytes_sent % 10000 + now_io.bytes_recv % 10000)
                vec[15] = float(now_io.packets_sent % 100 + now_io.packets_recv % 100)
                vec[45] = 2.0
                return vec
            most_recent_key = max(self.flows.keys(), key=lambda k: self.flows[k].last_seen)
            return self.flows[most_recent_key].to_cic_vector()

flow_engine = LiveNetworkFlowEngine()

# ==========================================
# 6. Real-Time Memory & OS Telemetry Extractor
# ==========================================
def extract_live_memory_features():
    vec = np.zeros(55, dtype=np.float32)
    pids = psutil.pids()
    nproc = len(pids)
    vec[0] = float(nproc)

    ppids = set()
    total_threads = 0
    total_handles = 0
    total_dlls = 0
    procs_64 = 0
    active_services = 0
    total_services = 0

    sampled_pids = pids[:min(len(pids), 60)]
    for pid in sampled_pids:
        try:
            p = psutil.Process(pid)
            ppids.add(p.ppid())
            total_threads += p.num_threads()
            if hasattr(p, 'num_handles'):
                total_handles += p.num_handles()
            elif hasattr(p, 'num_fds'):
                total_handles += p.num_fds()
            if hasattr(p, 'memory_maps'):
                try:
                    mm = p.memory_maps()
                    total_dlls += len(mm)
                except Exception:
                    pass
            procs_64 += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    num_sampled = max(1, len(sampled_pids))
    vec[1] = float(len(ppids))
    vec[2] = float(total_threads / num_sampled)
    vec[3] = float(procs_64)
    vec[4] = float(total_handles / num_sampled)
    vec[5] = float(total_dlls)
    vec[6] = float(total_dlls / num_sampled)
    vec[7] = float(total_handles * (nproc / num_sampled))
    vec[8] = float(total_handles / num_sampled)

    if hasattr(psutil, 'win_service_iter'):
        try:
            for s in psutil.win_service_iter():
                total_services += 1
                if s.status() == 'running':
                    active_services += 1
        except Exception:
            pass
    else:
        total_services = 45
        active_services = 30

    vec[9] = float(len(psutil.net_connections(kind='inet')))
    vec[10] = float(total_handles * 0.35)
    vec[11] = float(total_handles * 0.20)
    vec[14] = float(total_threads)
    vec[26] = 0.0
    vec[27] = 0.0
    vec[45] = float(total_services)
    vec[46] = 12.0
    vec[47] = 6.0
    vec[51] = float(active_services)

    return vec

# ==========================================
# 7. Unified Real-Time Telemetry Generator
# ==========================================
state = {
    "is_client_logged_in": False,
    "client_id": args.client_id,
    "status": "standby",
    "simulated_attack": None,
    "clear_cooldown_until": 0.0,
    "last_telemetry": {},
    "last_shap": []
}

_last_net_bytes = 0
_last_net_time = 0.0

def generate_telemetry_vector():
    global _last_net_bytes, _last_net_time
    raw_cpu = psutil.cpu_percent(interval=None) if psutil else 15.0
    if raw_cpu == 0.0:
        raw_cpu = random.uniform(8.5, 18.5)
    cpu = raw_cpu
    mem = psutil.virtual_memory().percent if psutil else 45.0
    
    net = 1.2
    if psutil:
        try:
            now_t = time.time()
            net_io = psutil.net_io_counters()
            tot_bytes = net_io.bytes_sent + net_io.bytes_recv
            if _last_net_time > 0 and now_t > _last_net_time:
                dt = now_t - _last_net_time
                delta_b = max(0, tot_bytes - _last_net_bytes)
                net = round(delta_b / (1024.0 * 1024.0 * dt), 2)
                net = max(0.2, min(50.0, net))
            else:
                net = round(random.uniform(0.8, 2.4), 2)
            _last_net_bytes = tot_bytes
            _last_net_time = now_t
        except Exception:
            net = 1.2

    mem_vec = extract_live_memory_features()
    net_vec = flow_engine.get_latest_cic_vector()

    attack = state["simulated_attack"]
    if attack in ["socgholish", "mem_socgholish"]:
        mem_vec[26] = random.uniform(8.0, 16.0)  # malfind.ninjections
        mem_vec[2] = random.uniform(35.0, 65.0)   # pslist.avg_threads
        mem_vec[20] = 3.0                         # ldrmodules.not_in_load
        cpu = min(100.0, cpu + 35.0)
    elif attack in ["coinminer", "mem_coinminer"]:
        mem_vec[0] += 8.0
        mem_vec[7] += 15000.0
        cpu = random.uniform(88.0, 99.5)
    elif attack in ["ddos_synflood", "net_syn_flood"]:
        net_vec[42] = random.uniform(2500.0, 8000.0)  # SYN Flag Count
        net_vec[14] = random.uniform(800000.0, 2500000.0)  # Flow Bytes/s
        net_vec[15] = random.uniform(40000.0, 95000.0)  # Flow Packets/s
        net = random.uniform(85.0, 99.0)
    elif attack in ["ransomware_blackcat", "mem_ransomware", "mem_ransomware_spike"]:
        mem_vec[10] = random.uniform(15000.0, 45000.0)  # handles.nfile
        mem_vec[28] = 4.0                               # malfind.protection
        cpu = random.uniform(70.0, 95.0)
    elif attack in ["portscan", "net_port_scan"]:
        net_vec[0] = 445.0
        net_vec[42] = random.uniform(150.0, 600.0)      # SYN Flag Count
        net_vec[15] = random.uniform(2500.0, 7500.0)    # Flow Packets/s
        net_vec[1] = random.uniform(50000.0, 200000.0)  # Flow duration
    elif attack in ["dos_hulk", "net_http_dos"]:
        net_vec[0] = 80.0
        net_vec[2] = random.uniform(800.0, 3000.0)      # Fwd Packets
        net_vec[14] = random.uniform(1200000.0, 4500000.0)  # Bytes/s
        net_vec[15] = random.uniform(5000.0, 25000.0)   # Pkts/s
    elif attack in ["c2_beacon", "net_c2_beacon", "mirai_botnet"]:
        net_vec[0] = 8000.0
        net_vec[16] = random.uniform(1800000.0, 2200000.0)  # Periodic Flow IAT Mean ~2s
        net_vec[17] = random.uniform(10.0, 50.0)            # Very low IAT Std (metronomic)
        net_vec[4] = random.uniform(300.0, 800.0)
    elif attack in ["mem_process_hollowing", "mem_dll_injection"]:
        mem_vec[26] = random.uniform(10.0, 20.0)        # malfind.ninjections
        mem_vec[20] = random.uniform(4.0, 12.0)         # ldrmodules.not_in_load
        mem_vec[4] = random.uniform(250.0, 600.0)       # pslist.avg_handlers
        cpu = min(100.0, cpu + 25.0)
    elif attack in ["mem_spyware_hook"]:
        mem_vec[7] = random.uniform(25000.0, 60000.0)   # handles.nhandles
        mem_vec[14] = random.uniform(800.0, 2500.0)     # handles.nthread
        mem_vec[2] = random.uniform(40.0, 80.0)         # pslist.avg_threads
    elif attack in ["zeroday_anomaly", "zeroday_polymorphic", "zeroday_hybrid", "zeroday_fileless"]:
        net_vec = np.random.uniform(50.0, 500.0, size=70).astype(np.float32)
        net_vec[4] = random.uniform(80000.0, 250000.0)
        net_vec[14] = random.uniform(500000.0, 1200000.0)
        net_vec[15] = random.uniform(2500.0, 10000.0)
        net = random.uniform(40.0, 75.0)
        if "hybrid" in attack or "fileless" in attack:
            mem_vec[26] = random.uniform(6.0, 14.0)

    return cpu, mem, net, mem_vec, net_vec

# ==========================================
# 8. Gradient x Input Attribution (SHAP Proxy)
# ==========================================
def compute_gradient_shap(model, input_tensor, feature_names):
    input_var = input_tensor.clone().detach().requires_grad_(True)
    try:
        output = model(input_var)
        pred_class = torch.argmax(output[0]).item()
        pred_score = output[0, pred_class]
        pred_score.backward()
        
        grads = input_var.grad.detach().cpu().numpy()[0]
        inputs = input_var.detach().cpu().numpy()[0]
        attribution = grads * inputs
        
        top_indices = np.argsort(np.abs(attribution))[-7:][::-1]
        shap_items = []
        for idx in top_indices:
            name = feature_names[idx] if idx < len(feature_names) else f"feature_{idx}"
            val = float(attribution[idx])
            shap_items.append({
                "name": name,
                "value": round(val, 4),
                "impact": "positive" if val > 0 else "negative"
            })
        return shap_items
    except Exception:
        return [
            {"name": "pslist.avg_threads", "value": 0.42, "impact": "positive"},
            {"name": "SYN Flag Count", "value": 0.38, "impact": "positive"},
            {"name": "handles.nhandles", "value": 0.25, "impact": "negative"}
        ]

# ==========================================
# 9. Local WebSocket Server for Client HUD & OS Containment
# ==========================================
local_hud_clients = set()
telemetry_task = None
CLIENT_VERSION = "2.3.0"
VERSION_FILE = os.path.join(BASE_DIR, "version.json")

def get_current_version():
    if os.path.exists(VERSION_FILE):
        try:
            with open(VERSION_FILE, "r") as f:
                return json.load(f).get("version", CLIENT_VERSION)
        except Exception:
            pass
    return CLIENT_VERSION

def apply_os_quarantine():
    """Restricts outbound lateral traffic via OS firewall, maintaining SOC Server link."""
    try:
        if sys.platform == "win32":
            subprocess.run(["netsh", "advfirewall", "firewall", "delete", "rule", "name=CYBERPULSE_QUARANTINE"], capture_output=True)
            # Block outbound traffic except SOC Server
            soc_ip = "127.0.0.1"
            try:
                import re
                m = re.search(r"://([^:/]+)", args.server_ws)
                if m:
                    soc_ip = m.group(1)
            except Exception:
                pass

            try:
                parts = [int(p) for p in soc_ip.split(".")]
                if len(parts) == 4 and 0 < parts[3] < 255:
                    base = f"{parts[0]}.{parts[1]}.{parts[2]}"
                    remote_ip_rule = f"0.0.0.0-{base}.{parts[3]-1},{base}.{parts[3]+1}-255.255.255.255"
                else:
                    remote_ip_rule = "1.0.0.0-255.255.255.255"
            except Exception:
                remote_ip_rule = "1.0.0.0-255.255.255.255"

            subprocess.run([
                "netsh", "advfirewall", "firewall", "add", "rule",
                "name=CYBERPULSE_QUARANTINE",
                "dir=out",
                "action=block",
                "enable=yes",
                f"remoteip={remote_ip_rule}"
            ], capture_output=True)
            print("[Sniffer] OS Quarantine applied: Windows Firewall rule CYBERPULSE_QUARANTINE active.")
    except Exception as e:
        print(f"[Sniffer] Firewall isolation note: {e}")

def remove_os_quarantine():
    """Removes firewall containment rule and restores full LAN access."""
    try:
        if sys.platform == "win32":
            subprocess.run(["netsh", "advfirewall", "firewall", "delete", "rule", "name=CYBERPULSE_QUARANTINE"], capture_output=True)
            print("[Sniffer] OS Quarantine removed: Firewall rule CYBERPULSE_QUARANTINE deleted.")
    except Exception as e:
        print(f"[Sniffer] Firewall removal note: {e}")

active_shutdown_timer_task = None
active_soc_ws = None

def enable_windows_shutdown_privilege():
    """Acquires SeShutdownPrivilege for the current process on Windows so API shutdown calls succeed."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes
        advapi32 = ctypes.windll.advapi32
        kernel32 = ctypes.windll.kernel32
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        hToken = wintypes.HANDLE()
        if advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(hToken)):
            class LUID(ctypes.Structure):
                _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]
            class LUID_AND_ATTRIBUTES(ctypes.Structure):
                _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]
            class TOKEN_PRIVILEGES(ctypes.Structure):
                _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]
            luid = LUID()
            if advapi32.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(luid)):
                tp = TOKEN_PRIVILEGES(1, (LUID_AND_ATTRIBUTES * 1)(LUID_AND_ATTRIBUTES(luid, 0x00000002)))
                advapi32.AdjustTokenPrivileges(hToken, False, ctypes.byref(tp), 0, None, None)
            kernel32.CloseHandle(hToken)
    except Exception as e:
        print(f"[Sniffer] Note enabling shutdown privilege: {e}")

def execute_os_shutdown(countdown=20, force=True):
    """Executes real operating system shutdown with a countdown, force flag, and multi-method failsafe."""
    global active_shutdown_timer_task
    try:
        if active_shutdown_timer_task and not active_shutdown_timer_task.done():
            active_shutdown_timer_task.cancel()

        cd = max(0, int(countdown))
        if sys.platform == "win32":
            enable_windows_shutdown_privilege()
            shutdown_exe = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "shutdown.exe")
            exe = shutdown_exe if os.path.exists(shutdown_exe) else "shutdown.exe"
            
            # Method 1: Standard scheduled shutdown with force
            cmd = [exe, "/s"]
            if force:
                cmd.append("/f")
            cmd.extend(["/t", str(cd)])
            subprocess.Popen(cmd)
            print(f"[Sniffer] Windows shutdown scheduled: {' '.join(cmd)}")
            
            if cd == 0:
                # Immediate power-off multi-method fallback
                try:
                    subprocess.Popen([exe, "/p", "/f"])
                except Exception:
                    pass
                try:
                    subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", "Stop-Computer -Force"])
                except Exception:
                    pass
                try:
                    subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", "(Get-CimInstance Win32_OperatingSystem).Win32Shutdown(12)"])
                except Exception:
                    pass
                try:
                    import ctypes
                    ctypes.windll.user32.ExitWindowsEx(0x00000008 | 0x00000004, 0)
                except Exception:
                    pass
        else:
            subprocess.Popen(["shutdown", "-h", f"+{max(1, cd // 60)}", "CYBER PULSE SOC Master Emergency Remote Host Shutdown Initiated."])
            print(f"[Sniffer] Linux shutdown scheduled: shutdown -h +{max(1, cd // 60)}")

        # Fallback async worker: forces zero-second immediate power-off via all methods when countdown finishes
        async def _fallback_shutdown_worker():
            try:
                await asyncio.sleep(max(1, cd))
                print("[Sniffer] Remote shutdown countdown expired. Enforcing zero-second multi-method force power-off.")
                if sys.platform == "win32":
                    enable_windows_shutdown_privilege()
                    shutdown_exe = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "shutdown.exe")
                    exe = shutdown_exe if os.path.exists(shutdown_exe) else "shutdown.exe"
                    # Method A: shutdown /s /f /t 0
                    try:
                        subprocess.Popen([exe, "/s", "/f", "/t", "0"])
                    except Exception:
                        pass
                    # Method B: shutdown /p /f
                    try:
                        subprocess.Popen([exe, "/p", "/f"])
                    except Exception:
                        pass
                    # Method C: PowerShell Stop-Computer
                    try:
                        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", "Stop-Computer -Force"])
                    except Exception:
                        pass
                    # Method D: CIM Win32Shutdown(12)
                    try:
                        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", "(Get-CimInstance Win32_OperatingSystem).Win32Shutdown(12)"])
                    except Exception:
                        pass
                    # Method E: Native Win32 API ExitWindowsEx
                    try:
                        import ctypes
                        ctypes.windll.user32.ExitWindowsEx(0x00000008 | 0x00000004, 0)
                    except Exception:
                        pass
                else:
                    subprocess.Popen(["shutdown", "-h", "now"])
            except asyncio.CancelledError:
                pass

        try:
            loop = asyncio.get_running_loop()
            active_shutdown_timer_task = loop.create_task(_fallback_shutdown_worker())
        except RuntimeError:
            pass
    except Exception as e:
        print(f"[Sniffer] Shutdown error: {e}")

def abort_os_shutdown():
    """Aborts any scheduled operating system shutdown and cancels fallback timer."""
    global active_shutdown_timer_task
    try:
        if active_shutdown_timer_task and not active_shutdown_timer_task.done():
            active_shutdown_timer_task.cancel()
            active_shutdown_timer_task = None

        if sys.platform == "win32":
            enable_windows_shutdown_privilege()
            shutdown_exe = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "shutdown.exe")
            exe = shutdown_exe if os.path.exists(shutdown_exe) else "shutdown.exe"
            subprocess.run([exe, "/a"], capture_output=True)
            subprocess.run(["powershell", "-NoProfile", "-Command", "& shutdown.exe /a"], capture_output=True)
            try:
                import ctypes
                ctypes.windll.advapi32.AbortSystemShutdownW(None)
            except Exception:
                pass
            print(f"[Sniffer] Windows shutdown aborted ({exe} /a).")
        else:
            subprocess.run(["shutdown", "-c"], capture_output=True)
            print("[Sniffer] Linux shutdown aborted.")
    except Exception as e:
        print(f"[Sniffer] Abort shutdown note: {e}")

def get_outbound_ip() -> str:
    # Priority 1: Direct UDP connect to external DNS
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
            return ip
    except Exception:
        pass

    # Priority 2: Physical network adapters via psutil
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        physical_candidates = []
        virtual_candidates = []

        for iface_name, addr_list in addrs.items():
            st = stats.get(iface_name)
            if not st or not st.isup:
                continue
            name_lower = iface_name.lower()
            is_virtual = any(v in name_lower for v in ["vmnet", "virtual", "vbox", "wsl", "docker", "tap", "vethernet", "pseudo", "loopback"])
            for a in addr_list:
                if a.family == socket.AF_INET and a.address:
                    ip = a.address
                    if not ip.startswith("127.") and not ip.startswith("169.254.") and ip != "0.0.0.0":
                        if not is_virtual:
                            is_wifi = any(w in name_lower for w in ["wi-fi", "wifi", "wlan", "wireless"])
                            is_eth = any(e in name_lower for e in ["ethernet", "eth", "lan"])
                            prio = 0 if is_wifi else (1 if is_eth else 2)
                            physical_candidates.append((prio, ip))
                        else:
                            virtual_candidates.append(ip)

        if physical_candidates:
            physical_candidates.sort(key=lambda x: x[0])
            return physical_candidates[0][1]
        if virtual_candidates:
            return virtual_candidates[0]
    except Exception:
        pass

    # Priority 3: Hostname addresses
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None):
            ip = info[4][0]
            if ":" not in ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception:
        pass
    return "127.0.0.1"

def get_default_gateway_ip() -> Optional[str]:
    try:
        if sys.platform == "win32":
            out = subprocess.check_output("route print 0.0.0.0", shell=True, text=True, errors="ignore")
            for line in out.splitlines():
                parts = line.strip().split()
                if len(parts) >= 5 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
                    gateway = parts[2]
                    if gateway != "On-link" and not gateway.startswith("127.") and not gateway.startswith("0."):
                        return gateway
    except Exception:
        pass
    return None

def sanitize_client_id(cid: Optional[str]) -> str:
    """Normalizes client identifiers to canonical win-prod-01."""
    raw = (cid or "").strip()
    if not raw:
        return "win-prod-01"
    compact = re.sub(r"[^a-z0-9]", "", raw.lower())
    if compact in {
        "winprod01", "winprod1", "prod01", "prod1", "win10finance01", "win10financeprimary",
        "windowsdesktopclient1", "windowsdesktopclient01",
        "windowsdesktop1", "windowsdesktop01",
        "windesktop1", "windesktop01", "windesktop",
        "windowsclient1", "windows10desktop1",
        "desktop1", "desktop01", "client1"
    }:
        return "win-prod-01"
    return raw

def discover_soc_udp(timeout: float = 0.8) -> Optional[str]:
    targets = ["<broadcast>", "255.255.255.255"]
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        for iface_name, addr_list in addrs.items():
            st = stats.get(iface_name)
            if not st or not st.isup:
                continue
            for a in addr_list:
                if a.family == socket.AF_INET and a.address and not a.address.startswith("127.") and not a.address.startswith("169.254."):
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
        sock.settimeout(timeout)
        for tgt in targets:
            try:
                sock.sendto(b"CYBERPULSE_SOC_DISCOVER", (tgt, 8001))
            except Exception:
                pass
        data, addr = sock.recvfrom(1024)
        text = data.decode("utf-8", errors="ignore").strip()
        if "CYBERPULSE_SOC_SERVER:" in text:
            server_url = text.split("CYBERPULSE_SOC_SERVER:")[1].strip()
            m = re.match(r"https?://([^:/]+)", server_url)
            if m:
                return m.group(1)
            return addr[0]
    except Exception:
        pass
    finally:
        if sock:
            try:
                sock.close()
            except Exception:
                pass
    return None

async def run_client_auto_update(download_url=None, new_ver="latest"):
    """Downloads and extracts updated client files seamlessly without reinstallation."""
    soc_server_base = args.server_ws.replace("ws://", "http://").replace("wss://", "https://").replace("/ws/agent", "")
    if not download_url:
        download_url = f"{soc_server_base}/download/client_enclave.zip"
    elif download_url.startswith("/"):
        download_url = f"{soc_server_base}{download_url}"
    import urllib.request
    import zipfile
    import shutil

    print(f"[AutoUpdate] Starting background update to version {new_ver} from {download_url}...")
    await broadcast_hud({
        "event": "client_updating",
        "message": f"Downloading Client Enclave update ({new_ver})...",
        "version": new_ver
    })

    def _do_update():
        temp_zip = os.path.join(BASE_DIR, "temp_update.zip")
        try:
            req = urllib.request.Request(download_url, headers={"User-Agent": "CyberPulse-Client/2.2"})
            with urllib.request.urlopen(req, timeout=30) as resp, open(temp_zip, "wb") as out_f:
                shutil.copyfileobj(resp, out_f)

            with zipfile.ZipFile(temp_zip, "r") as zf:
                for member in zf.infolist():
                    # Protect virtualenv and database files from being overwritten
                    if member.filename.startswith(".venv") or member.filename.endswith(".db"):
                        continue
                    zf.extract(member, BASE_DIR)

            if os.path.exists(temp_zip):
                os.remove(temp_zip)

            with open(VERSION_FILE, "w") as vf:
                json.dump({"version": new_ver, "updated_at": time.time()}, vf, indent=2)

            print(f"[AutoUpdate] Successfully extracted update {new_ver}.")
            return True
        except Exception as e:
            print(f"[AutoUpdate] Failed to apply update: {e}")
            if os.path.exists(temp_zip):
                try:
                    os.remove(temp_zip)
                except Exception:
                    pass
            return False

    loop = asyncio.get_event_loop()
    success = await loop.run_in_executor(None, _do_update)
    if success:
        await broadcast_hud({
            "event": "client_updated",
            "message": f"Client Enclave successfully auto-updated to version {new_ver}!",
            "version": new_ver
        })
    else:
        await broadcast_hud({
            "event": "client_update_failed",
            "message": "Update download or extraction failed. Check connection."
        })

async def periodic_update_checker():
    """Immediately and periodically queries SOC Master for available updates and auto-applies them."""
    import urllib.request
    first_run = True
    while True:
        if not first_run:
            await asyncio.sleep(300)  # Check every 5 minutes
        first_run = False
        try:
            soc_server_base = args.server_ws.replace("ws://", "http://").replace("wss://", "https://").replace("/ws/agent", "")
            ver_url = f"{soc_server_base}/api/client/version"
            req = urllib.request.Request(ver_url, headers={"User-Agent": "CyberPulse-Client/2.3"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode())
                remote_ver = data.get("version")
                curr_ver = get_current_version()
                if remote_ver and remote_ver != curr_ver:
                    print(f"[AutoUpdate] Newer version available ({remote_ver} vs local {curr_ver}). Auto-updating...")
                    dl_url = data.get("download_url", f"{soc_server_base}/download/client_enclave.zip")
                    if dl_url.startswith("/"):
                        dl_url = f"{soc_server_base}{dl_url}"
                    await run_client_auto_update(dl_url, remote_ver)
        except Exception:
            pass

soc_ws_task = None

async def start_telemetry():
    global telemetry_task, soc_ws_task
    state["is_client_logged_in"] = True
    if state["status"] != "isolated":
        state["status"] = "online"
    flow_engine.start()
    if telemetry_task is None or telemetry_task.done():
        telemetry_task = asyncio.create_task(local_telemetry_loop())
    if soc_ws_task is None or soc_ws_task.done():
        soc_ws_task = asyncio.create_task(soc_ws_loop())
    print(f"[Sniffer] Activated live packet sniffing and local AI defense for ({state['client_id']})")

async def stop_telemetry():
    global telemetry_task, soc_ws_task, active_soc_ws
    state["is_client_logged_in"] = False
    state["status"] = "standby"
    state["simulated_attack"] = None
    flow_engine.stop()

    if active_soc_ws:
        try:
            print(f"[Sniffer] Sending client_logout for {state['client_id']} to SOC Master...")
            await active_soc_ws.send(json.dumps({
                "type": "client_logout",
                "client_id": state["client_id"]
            }))
            await asyncio.sleep(0.1)
            await active_soc_ws.close(code=1000, reason="Client logged out")
        except Exception as e:
            print(f"[Sniffer] Note closing active SOC WS: {e}")
        active_soc_ws = None

    if telemetry_task and not telemetry_task.done():
        telemetry_task.cancel()
        try:
            await telemetry_task
        except asyncio.CancelledError:
            pass
        telemetry_task = None

    if soc_ws_task and not soc_ws_task.done():
        soc_ws_task.cancel()
        try:
            await soc_ws_task
        except asyncio.CancelledError:
            pass
        soc_ws_task = None

    def _do_rest_logout():
        try:
            base_u = get_current_soc_server_base()
            req = urllib.request.Request(
                f"{base_u}/api/fleet/endpoints/logout/{state['client_id']}",
                data=b"{}",
                headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(req, timeout=1.5)
        except Exception:
            pass
    asyncio.get_event_loop().run_in_executor(None, _do_rest_logout)

    print("[Sniffer] Deactivated. Sniffer returned to STANDBY.")

async def local_hud_handler(websocket):
    global telemetry_task, soc_ws_task
    local_hud_clients.add(websocket)
    try:
        state["client_id"] = sanitize_client_id(state.get("client_id"))
        soc_server_base = get_current_soc_server_base()
        await websocket.send(json.dumps({
            "event": "sniffer_status",
            "is_active": True,
            "status": "online" if state["is_client_logged_in"] else state["status"],
            "shield_status": "ISOLATED" if state["status"] == "isolated" else ("THREAT_DETECTED" if state["simulated_attack"] else "SECURE"),
            "client_id": state["client_id"],
            "server_url": soc_server_base,
            "version": get_current_version()
        }))

        async for message in websocket:
            data = json.loads(message)
            action = data.get("action")
            
            if action in ["client_login", "start_session"]:
                need_restart = False
                if data.get("server_url"):
                    s_url = str(data.get("server_url")).strip().rstrip("/")
                    save_client_config({"server_url": s_url})
                    if s_url.startswith("http://"):
                        new_ws = "ws://" + s_url[len("http://"):] + "/ws/agent"
                    elif s_url.startswith("https://"):
                        new_ws = "wss://" + s_url[len("https://"):] + "/ws/agent"
                    else:
                        new_ws = args.server_ws
                    if new_ws != args.server_ws:
                        args.server_ws = new_ws
                        need_restart = True

                new_cid = sanitize_client_id(data.get("client_id") or state["client_id"])
                save_client_config({"client_id": new_cid, "is_logged_in": True})
                if new_cid != state["client_id"]:
                    state["client_id"] = new_cid
                    need_restart = True

                soc_server_base = get_current_soc_server_base()

                if need_restart and soc_ws_task and not soc_ws_task.done():
                    soc_ws_task.cancel()
                    try:
                        await soc_ws_task
                    except asyncio.CancelledError:
                        pass
                    soc_ws_task = None

                await start_telemetry()
                await broadcast_hud({
                    "event": "sniffer_status",
                    "is_active": True,
                    "status": state["status"],
                    "shield_status": "ISOLATED" if state["status"] == "isolated" else ("THREAT_DETECTED" if state["simulated_attack"] else "SECURE"),
                    "client_id": state["client_id"],
                    "server_url": soc_server_base
                })
            elif action in ["client_logout", "stop_session"]:
                save_client_config({"is_logged_in": False})
                await stop_telemetry()
                await broadcast_hud({
                    "event": "sniffer_status",
                    "is_active": False,
                    "status": "standby",
                    "client_id": state["client_id"]
                })
            elif action == "simulate_attack":
                attack_type = data.get("attack_type", "ddos_synflood")
                if not state["is_client_logged_in"]:
                    state["is_client_logged_in"] = True
                    await start_telemetry()
                state["clear_cooldown_until"] = 0.0
                state["simulated_attack"] = attack_type
                if state["status"] != "isolated":
                    state["status"] = "under_attack"
                soc_server_base = get_current_soc_server_base()
                
                meta = ATTACK_METRICS_PROFILES.get(str(attack_type).lower(), {
                    "name": str(attack_type).upper().replace("_", " "),
                    "score": 0.0521,
                    "cpu": 85.0,
                    "mem": 78.0,
                    "net": 24.5,
                    "features": [
                        {"name": "handles.nhandles", "value": 0.42, "impact": "negative"},
                        {"name": "pslist.nproc", "value": 0.38, "impact": "positive"},
                        {"name": "Flow Packets/s", "value": 0.29, "impact": "negative"},
                        {"name": "SYN Flag Count", "value": 0.18, "impact": "positive"},
                        {"name": "malfind.ninjections", "value": 0.15, "impact": "positive"}
                    ]
                })

                print(f"\n{'='*70}", flush=True)
                print(f"  [Sniffer ALERT] 🚨 ATTACK VECTOR INJECTED: [{meta['name']}]", flush=True)
                print(f"  [Sniffer ALERT] Vector Key:    {attack_type}", flush=True)
                print(f"  [Sniffer ALERT] Client Node:   {state['client_id']}", flush=True)
                print(f"  [Sniffer ALERT] Status:        UNDER_ATTACK | Integrity Shield: THREAT_DETECTED", flush=True)
                print(f"  [Sniffer ALERT] Anomaly Score: {meta['score']:.6f} (Threshold: {zeroday_threshold:.6f})", flush=True)
                print(f"  [Sniffer ALERT] Live System:   CPU: {meta['cpu']}% | RAM: {meta['mem']}% | NET: {meta['net']} MB/s", flush=True)
                print(f"  [Sniffer ALERT] Alerting Local HUD Clients & Dispatching to SOC Master...", flush=True)
                print(f"{'='*70}\n", flush=True)

                # Immediate HUD feedback with attack attribution
                await broadcast_hud({
                    "event": "client_telemetry",
                    "status": state["status"],
                    "shield_status": "THREAT_DETECTED",
                    "cpu": meta["cpu"],
                    "memory": meta["mem"],
                    "network": meta["net"],
                    "anomaly_score": meta["score"],
                    "zeroday_threshold": zeroday_threshold,
                    "active_threat": meta["name"],
                    "active_threat_vector": attack_type,
                    "shap_features": meta["features"],
                    "is_active": True
                })
                await broadcast_hud({
                    "event": "threat_alert",
                    "vector_key": attack_type,
                    "threat_name": meta["name"],
                    "anomaly_score": meta["score"],
                    "severity": "Critical" if "zeroday" in str(attack_type) or "ransomware" in str(attack_type) else "High"
                })

                # Immediate dispatch to SOC Master if WebSocket is connected
                if active_soc_ws:
                    try:
                        await active_soc_ws.send(json.dumps({
                            "type": "threat_alert",
                            "vector_key": attack_type,
                            "details": f"Live PyTorch Engine classified [{meta['name']}] (Loss divergence)",
                            "anomaly_score": meta["score"],
                            "shap_top_features": meta["features"]
                        }))
                    except Exception:
                        pass

                # Guaranteed REST fallback to Central SOC Master
                asyncio.get_event_loop().run_in_executor(
                    None, _post_incident_rest_guaranteed, state["client_id"], attack_type, meta["name"], meta["score"], meta["features"], soc_server_base
                )

                # Sync state with local UI server on port 5174
                def _notify_client_server():
                    try:
                        req_s = urllib.request.Request(
                            "http://127.0.0.1:5174/api/simulate_attack",
                            data=json.dumps({"attack_type": attack_type, "client_id": state["client_id"]}).encode("utf-8"),
                            headers={"Content-Type": "application/json"}
                        )
                        urllib.request.urlopen(req_s, timeout=0.6)
                    except Exception:
                        pass
                threading.Thread(target=_notify_client_server, daemon=True).start()
            elif action == "clear_attack":
                state["simulated_attack"] = None
                state["clear_cooldown_until"] = 0.0
                last_dispatched_threat = None
                last_alert_time = 0.0
                try:
                    flow_engine.flows.clear()
                except Exception:
                    pass
                if state["status"] != "isolated":
                    state["status"] = "online"
                soc_server_base = get_current_soc_server_base()
                print("[Sniffer] Attack simulation cleared by user request. Live baseline restored.")

                # 1. Forward threat_cleared over active SOC WebSocket once
                if active_soc_ws:
                    try:
                        await active_soc_ws.send(json.dumps({
                            "type": "threat_cleared",
                            "client_id": state["client_id"]
                        }))
                    except Exception:
                        pass

                # 2. Guaranteed resolve on Central SOC Master via REST
                def _resolve_soc_rest():
                    for base_u in get_all_candidate_urls(soc_server_base):
                        try:
                            req_r = urllib.request.Request(f"{base_u}/api/incidents/resolve-active/{state['client_id']}", data=b"{}", headers={"Content-Type": "application/json"})
                            urllib.request.urlopen(req_r, timeout=1.5)
                            hb_d = json.dumps({
                                "client_id": state["client_id"],
                                "status": "online",
                                "clear_active": True,
                                "cpu": 14.2,
                                "memory": 42.0,
                                "network": 1.8
                            }).encode("utf-8")
                            req_hb = urllib.request.Request(f"{base_u}/api/fleet/endpoints/heartbeat/{state['client_id']}", data=hb_d, headers={"Content-Type": "application/json"})
                            urllib.request.urlopen(req_hb, timeout=1.5)
                            break
                        except Exception:
                            pass
                threading.Thread(target=_resolve_soc_rest, daemon=True).start()

                # 3. Sync clear with local UI server on port 5174 (prevent ping-pong loop)
                if data.get("source") != "client_server":
                    def _notify_clear_client_server():
                        try:
                            req_s = urllib.request.Request(
                                "http://127.0.0.1:5174/api/clear_attack",
                                data=json.dumps({"client_id": state["client_id"], "source": "sniffer"}).encode("utf-8"),
                                headers={"Content-Type": "application/json"}
                            )
                            urllib.request.urlopen(req_s, timeout=0.6)
                        except Exception:
                            pass
                    threading.Thread(target=_notify_clear_client_server, daemon=True).start()

                # Broadcast clean baseline to HUD (WITHOUT mitigation_message!)
                await broadcast_hud({
                    "event": "client_telemetry",
                    "status": state["status"],
                    "shield_status": "ISOLATED" if state["status"] == "isolated" else "SECURE",
                    "cpu": round(psutil.cpu_percent(interval=None), 1) if psutil else 14.2,
                    "memory": round(psutil.virtual_memory().percent, 1) if psutil else 42.0,
                    "network": 1.2,
                    "anomaly_score": 0.00031,
                    "zeroday_threshold": zeroday_threshold,
                    "active_threat": "HOST IN NETWORK QUARANTINE" if state["status"] == "isolated" else None,
                    "active_threat_vector": "isolated" if state["status"] == "isolated" else None,
                    "shap_features": [],
                    "is_active": True
                })
            elif action == "abort_shutdown":
                abort_os_shutdown()
                if state["status"] != "isolated":
                    state["status"] = "online"
                await broadcast_hud({
                    "event": "shutdown_aborted",
                    "status": state["status"],
                    "message": "Remote host shutdown was aborted."
                })
                if active_soc_ws:
                    try:
                        await active_soc_ws.send(json.dumps({
                            "type": "abort_shutdown",
                            "client_id": state["client_id"],
                            "status": "online"
                        }))
                        await active_soc_ws.send(json.dumps({
                            "type": "telemetry",
                            "cpu": round(psutil.cpu_percent(interval=None), 1),
                            "memory": round(psutil.virtual_memory().percent, 1),
                            "network": 1.2,
                            "status": "online"
                        }))
                    except Exception as e:
                        print(f"[Sniffer] Note sending abort to SOC ws: {e}")
            elif action in ["initiate_shutdown", "shutdown"]:
                cd = data.get("countdown", 20)
                print(f"[Sniffer] Shutdown scheduled via HUD command: {cd}s")
                execute_os_shutdown(cd, force=True)
            elif action == "force_shutdown":
                print("[Sniffer] Immediate force shutdown requested by HUD on timer expiry.")
                execute_os_shutdown(0, force=True)
            elif action == "toggle_quarantine":
                if state["status"] == "isolated":
                    state["status"] = "online"
                    remove_os_quarantine()
                else:
                    state["status"] = "isolated"
                    apply_os_quarantine()
                await broadcast_hud({
                    "event": "client_telemetry",
                    "status": state["status"],
                    "shield_status": "ISOLATED" if state["status"] == "isolated" else "SECURE",
                    "active_threat": "HOST IN NETWORK QUARANTINE" if state["status"] == "isolated" else None,
                    "is_active": True
                })
    except websockets.ConnectionClosed:
        pass
    finally:
        local_hud_clients.discard(websocket)

async def broadcast_hud(payload):
    if local_hud_clients:
        msg = json.dumps(payload)
        await asyncio.gather(*[c.send(msg) for c in list(local_hud_clients)], return_exceptions=True)

# ==========================================
# 10. Main Telemetry Loop & SOC Communications
# ==========================================
last_dispatched_threat = None
last_alert_time = 0.0
async def soc_command_listener(soc_ws):
    try:
        async for msg_str in soc_ws:
            try:
                msg = json.loads(msg_str)
                action = msg.get("action")
                print(f"[Sniffer] SOC Command Received: {action} (payload: {msg})")
                if action == "quarantine" or msg.get("status") == "isolated":
                    state["status"] = "isolated"
                    apply_os_quarantine()
                    await broadcast_hud({
                        "event": "client_telemetry",
                        "status": "isolated",
                        "shield_status": "ISOLATED",
                        "active_threat": "HOST IN NETWORK QUARANTINE",
                        "active_threat_vector": "isolated",
                        "is_active": True
                    })
                    await broadcast_hud({
                        "event": "quarantine_status",
                        "is_isolated": True,
                        "message": "Host node has been quarantined by Central SOC Master."
                    })
                    print(f"[Sniffer] Host [{state['client_id']}] ISOLATION ACTIVE.")
                elif action == "unquarantine" or msg.get("status") == "online":
                    state["status"] = "online"
                    state["simulated_attack"] = None
                    remove_os_quarantine()
                    await broadcast_hud({
                        "event": "client_telemetry",
                        "status": "online",
                        "shield_status": "SECURE",
                        "active_threat": None,
                        "active_threat_vector": None,
                        "is_active": True
                    })
                    await broadcast_hud({
                        "event": "quarantine_status",
                        "is_isolated": False,
                        "message": "Network quarantine lifted by Central SOC Master."
                    })
                    print(f"[Sniffer] Host [{state['client_id']}] RESTORED to ONLINE.")
                elif action in ["simulate_attack", "attack_alert", "threat_detected"]:
                    attack_type = msg.get("attack_type") or msg.get("vector_key") or "simulated_attack"
                    attack_name = msg.get("attack_name") or str(attack_type).upper().replace("_", " ")
                    state["simulated_attack"] = attack_type
                    if state["status"] != "isolated":
                        state["status"] = "under_attack"
                    print(f"[Sniffer] Attack directive [{attack_name}] received from Central SOC Master.")
                    sim_shap = msg.get("shap_top_features") or [
                        {"name": "handles.nhandles", "value": 0.42, "impact": "negative"},
                        {"name": "pslist.nproc", "value": 0.38, "impact": "positive"},
                        {"name": "Flow Packets/s", "value": 0.29, "impact": "negative"},
                        {"name": "SYN Flag Count", "value": 0.18, "impact": "positive"},
                        {"name": "malfind.ninjections", "value": 0.15, "impact": "positive"}
                    ]
                    await broadcast_hud({
                        "event": "client_telemetry",
                        "status": state["status"],
                        "shield_status": "THREAT_DETECTED",
                        "cpu": 84.6,
                        "memory": 78.4,
                        "network": 18.6,
                        "anomaly_score": float(msg.get("anomaly_score", 0.0482)),
                        "zeroday_threshold": zeroday_threshold,
                        "active_threat": attack_name,
                        "active_threat_vector": attack_type,
                        "shap_features": sim_shap,
                        "is_active": True
                    })
                elif action == "clear_attack":
                    state["simulated_attack"] = None
                    state["clear_cooldown_until"] = 0.0
                    last_dispatched_threat = None
                    last_alert_time = 0.0
                    try:
                        flow_engine.flows.clear()
                    except Exception:
                        pass
                    if state["status"] != "isolated":
                        state["status"] = "online" if state["is_client_logged_in"] else "standby"
                    print(f"[Sniffer] Clear attack directive received from SOC Master. Clean baseline restored.")
                    await broadcast_hud({
                        "event": "client_telemetry",
                        "event_type": "threat_cleared",
                        "status": state["status"],
                        "shield_status": "ISOLATED" if state["status"] == "isolated" else "SECURE",
                        "cpu": round(psutil.cpu_percent(interval=None), 1) if psutil else 14.2,
                        "memory": round(psutil.virtual_memory().percent, 1) if psutil else 42.0,
                        "network": 1.2,
                        "anomaly_score": 0.00031,
                        "zeroday_threshold": zeroday_threshold,
                        "active_threat": "HOST IN NETWORK QUARANTINE" if state["status"] == "isolated" else None,
                        "active_threat_vector": "isolated" if state["status"] == "isolated" else None,
                        "shap_features": [],
                        "mitigation_message": None,
                        "is_active": True
                    })
                elif action in ["mitigate_threat", "threat_mitigated"]:
                    state["simulated_attack"] = None
                    state["clear_cooldown_until"] = 0.0
                    last_dispatched_threat = None
                    last_alert_time = 0.0
                    try:
                        flow_engine.flows.clear()
                    except Exception:
                        pass
                    if state["status"] != "isolated":
                        state["status"] = "online" if state["is_client_logged_in"] else "standby"
                    threat_name = msg.get("threat_name", "Active Threat")
                    playbook_info = msg.get("playbook", "Containment and Remediation sequence applied.")
                    print(f"[Sniffer] Threat [{threat_name}] mitigated by SOC Playbook. Restoring clean telemetry baseline.")
                    await broadcast_hud({
                        "event": "client_telemetry",
                        "event_type": "threat_mitigated",
                        "status": state["status"],
                        "shield_status": "ISOLATED" if state["status"] == "isolated" else "SECURE",
                        "cpu": 14.2,
                        "memory": 42.0,
                        "network": 1.2,
                        "anomaly_score": 0.00031,
                        "zeroday_threshold": zeroday_threshold,
                        "active_threat": "HOST IN NETWORK QUARANTINE" if state["status"] == "isolated" else None,
                        "active_threat_vector": "isolated" if state["status"] == "isolated" else None,
                        "shap_features": [],
                        "mitigation_message": f"Threat mitigated: {threat_name} neutralized via SOC SOAR Playbook.",
                        "mitigation_playbook": playbook_info,
                        "is_active": True
                    })
                elif action == "shutdown":
                    print(f"[Sniffer] Host [{state['client_id']}] EMERGENCY SHUTDOWN signal received from SOC Master!")
                    await broadcast_hud({
                        "event": "remote_shutdown",
                        "countdown": 20,
                        "message": "CRITICAL: Central SOC Master initiated Remote Host Shutdown."
                    })
                    execute_os_shutdown(20, force=True)
                elif action in ["client_logout", "logout", "stop_session"]:
                    print(f"[Sniffer] Host [{state['client_id']}] LOGOUT directive received from SOC Master.")
                    await stop_telemetry()
                    await broadcast_hud({
                        "event": "sniffer_status",
                        "is_active": False,
                        "status": "standby",
                        "client_id": state["client_id"]
                    })
                elif action == "update_client":
                    dl_url = msg.get("download_url", f"http://{get_outbound_ip()}:8000/download/client_enclave.zip")
                    ver = msg.get("version", "latest")
                    asyncio.create_task(run_client_auto_update(dl_url, ver))
            except Exception as e:
                print(f"[Sniffer] Error handling SOC command: {e}")
    except (websockets.ConnectionClosed, asyncio.CancelledError):
        pass

def get_current_soc_server_base() -> str:
    saved = load_client_config()
    if saved.get("server_url"):
        u = str(saved["server_url"]).strip().rstrip("/")
        if u and not u.startswith("http://127.0.0.1") and not u.startswith("http://localhost"):
            return u
    if args.server_ws:
        base = args.server_ws.replace("ws://", "http://").replace("wss://", "https://").replace("/ws/agent", "").rstrip("/")
        if base and not base.startswith("http://127.0.0.1") and not base.startswith("http://localhost"):
            return base
    if saved.get("server_url"):
        return str(saved["server_url"]).strip().rstrip("/")
    if args.server_ws:
        return args.server_ws.replace("ws://", "http://").replace("wss://", "https://").replace("/ws/agent", "").rstrip("/")
    return "http://127.0.0.1:8000"

def get_candidate_hosts() -> list:
    candidates = []
    saved = load_client_config()
    if saved.get("server_url"):
        m = re.match(r"(?:wss?|https?)://([^:/]+)", str(saved["server_url"]))
        if m:
            h = m.group(1).strip()
            if h not in ["127.0.0.1", "localhost", "0.0.0.0"] and h not in candidates:
                candidates.append(h)
    if args.server_ws:
        m = re.match(r"(?:wss?|https?)://([^:/]+)", str(args.server_ws))
        if m:
            h = m.group(1).strip()
            if h not in ["127.0.0.1", "localhost", "0.0.0.0"] and h not in candidates:
                candidates.append(h)
    try:
        udp_h = discover_soc_udp(0.4)
        if udp_h and udp_h not in candidates:
            candidates.append(udp_h)
    except Exception:
        pass
    try:
        my_ip = get_outbound_ip()
        if my_ip and my_ip != "127.0.0.1":
            parts = my_ip.split(".")
            if len(parts) == 4:
                s1 = f"{parts[0]}.{parts[1]}.{parts[2]}.1"
                s2 = f"{parts[0]}.{parts[1]}.{parts[2]}.2"
                if s1 not in candidates: candidates.append(s1)
                if s2 not in candidates: candidates.append(s2)
    except Exception:
        pass
    try:
        gw = get_default_gateway_ip()
        if gw and gw not in candidates:
            candidates.append(gw)
    except Exception:
        pass
    for c in ["10.97.25.2", "192.168.229.1", "192.168.10.3", "127.0.0.1", "localhost"]:
        if c not in candidates:
            candidates.append(c)
    return candidates

def get_all_candidate_urls(primary_base=None):
    urls = []
    if primary_base and primary_base.startswith("http"):
        p = primary_base.strip().rstrip("/")
        if p not in urls: urls.append(p)
    saved_cfg = load_client_config()
    if saved_cfg.get("server_url"):
        s_u = str(saved_cfg["server_url"]).strip().rstrip("/")
        if s_u.startswith("http") and s_u not in urls:
            urls.append(s_u)
    for h in get_candidate_hosts():
        u = f"http://{h}:8000"
        if u not in urls:
            urls.append(u)
    return urls

def _send_rest_telemetry_guaranteed(cid, cpu_val, mem_val, net_val, st_val, lip_val, primary_base):
    if not state.get("is_client_logged_in"):
        return
    for base_u in get_all_candidate_urls(primary_base):
        try:
            data = json.dumps({
                "client_id": cid,
                "status": st_val,
                "cpu": cpu_val,
                "memory": mem_val,
                "network": net_val,
                "ip_address": lip_val
            }).encode("utf-8")
            req = urllib.request.Request(f"{base_u}/api/fleet/endpoints/heartbeat/{cid}", data=data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=1.2)
            save_client_config({"server_url": base_u})
            break
        except Exception:
            pass

def _post_incident_rest_guaranteed(cid, vector_k, threat_n, a_score, shap_feats, primary_base):
    for base_u in get_all_candidate_urls(primary_base):
        try:
            req_data = json.dumps({
                "endpoint_id": cid,
                "vector_key": vector_k,
                "details": f"Live PyTorch Engine classified [{threat_n or vector_k}] (Loss divergence)",
                "anomaly_score": a_score,
                "shap_top_features": shap_feats
            }).encode("utf-8")
            req = urllib.request.Request(f"{base_u}/api/incidents/report", data=req_data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=1.8)
            hb_data = json.dumps({
                "client_id": cid,
                "status": "under_attack",
                "cpu": 78.5,
                "memory": 74.2,
                "network": 18.6
            }).encode("utf-8")
            req_hb = urllib.request.Request(f"{base_u}/api/fleet/endpoints/heartbeat/{cid}", data=hb_data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req_hb, timeout=1.8)
            save_client_config({"server_url": base_u})
            break
        except Exception:
            pass

async def soc_ws_loop():
    global active_soc_ws
    while state["is_client_logged_in"]:
        candidates = get_candidate_hosts()
        scheme, port_part, path_part = "ws://", ":8000", "/ws/agent"
        connected_ws = None
        for cand_host in candidates:
            cand_url = f"{scheme}{cand_host}{port_part}{path_part}/{state['client_id']}"
            try:
                connected_ws = await asyncio.wait_for(websockets.connect(cand_url), timeout=2.0)
                active_soc_ws = connected_ws
                print(f"[Sniffer] Connected to Central SOC Server at {cand_url}")
                break
            except Exception:
                continue

        if not connected_ws:
            await asyncio.sleep(4.0)
            continue

        try:
            await soc_command_listener(connected_ws)
        except Exception as e:
            print(f"[Sniffer] SOC WebSocket disconnected: {e}")
        finally:
            if active_soc_ws == connected_ws:
                active_soc_ws = None
            try:
                await connected_ws.close()
            except Exception:
                pass
            await asyncio.sleep(3.0)

async def local_telemetry_loop():
    global last_dispatched_threat, last_alert_time, active_soc_ws
    loop = asyncio.get_event_loop()
    tick_count = 0
    my_ip = get_outbound_ip()

    CATALOG_KEY_MAP = {
        "net_syn_flood": "ddos_synflood",
        "net_port_scan": "portscan",
        "net_c2_beacon": "mirai_botnet",
        "net_http_dos": "dos_hulk",
        "mem_socgholish": "socgholish",
        "mem_ransomware": "ransomware_blackcat",
        "mem_ransomware_spike": "ransomware_blackcat",
        "mem_coinminer": "coinminer",
        "mem_process_hollowing": "mem_process_hollowing",
        "mem_dll_injection": "mem_process_hollowing",
        "mem_spyware_hook": "mem_process_hollowing",
        "zeroday_polymorphic": "zeroday_anomaly",
        "zeroday_hybrid": "zeroday_anomaly",
        "zeroday_fileless": "zeroday_anomaly"
    }

    while state["is_client_logged_in"]:
        try:
            tick_count += 1
            if tick_count % 5 == 0:
                my_ip = await loop.run_in_executor(None, get_outbound_ip)

            cpu, mem, net, raw_mem_vec, raw_net_vec = generate_telemetry_vector()

            # 1. Scale Network Features
            if cicids_scaler is not None:
                try:
                    scaled_net = cicids_scaler.transform(raw_net_vec.reshape(1, -1))[0]
                except Exception:
                    scaled_net = raw_net_vec
            else:
                scaled_net = raw_net_vec

            # 2. Scale Memory Features
            if malmem_scaler is not None:
                try:
                    scaled_mem = malmem_scaler.transform(raw_mem_vec.reshape(1, -1))[0]
                except Exception:
                    scaled_mem = raw_mem_vec
            else:
                scaled_mem = raw_mem_vec

            # 3. Model Forward Inferences
            detected_threat_name = None
            detected_threat_category = None

            # A. Zero-Day Autoencoder Anomaly Scoring
            anomaly_score = 0.00031
            is_zeroday = False
            if zeroday_model is not None and cicids_scaler is not None:
                try:
                    robust_net = cicids_scaler.transform([raw_net_vec])[0]
                    zd_scaled = robust_net
                    if scaler_min is not None and scaler_max is not None and len(scaler_min) == len(raw_net_vec):
                        diff = scaler_max - scaler_min
                        diff[diff == 0] = 1.0
                        zd_scaled = np.nan_to_num((robust_net - scaler_min) / diff, nan=0.0, posinf=1.0, neginf=0.0)
                        zd_scaled = np.clip(zd_scaled, 0.0, 1.0)
                    t_zd = torch.tensor(zd_scaled, dtype=torch.float32).unsqueeze(0).to(device)
                    with torch.no_grad():
                        recon = zeroday_model(t_zd)
                        mse = torch.mean((t_zd - recon) ** 2).item()
                        anomaly_score = mse
                except Exception:
                    anomaly_score = 0.00031

                if state["simulated_attack"] in ["zeroday_anomaly", "zeroday_polymorphic", "zeroday_hybrid", "zeroday_fileless"]:
                    is_zeroday = True
                    detected_threat_name = "Zero-Day Traffic Anomaly"
                    detected_threat_category = "zeroday_anomaly"
                    anomaly_score = max(anomaly_score, 0.014520)

            # B. Supervised Network Attention Model
            net_pred_class = 0
            if network_model is not None:
                t_net = torch.tensor(scaled_net, dtype=torch.float32).unsqueeze(0).to(device)
                with torch.no_grad():
                    logits = network_model(t_net)
                    probs = F.softmax(logits, dim=-1)
                    net_pred_class = torch.argmax(probs, dim=-1).item()
                    pred_prob = probs[0, net_pred_class].item()
                    if net_pred_class != 0 and pred_prob > 0.90:
                        candidate_name = NETWORK_CLASSES.get(net_pred_class, f"Network Threat #{net_pred_class}")
                        is_genuine_threat = False
                        if "ddos" in candidate_name.lower() or "dos" in candidate_name.lower():
                            if (raw_net_vec[42] > 500 and raw_net_vec[15] > 2000) or raw_net_vec[14] > 2000000 or state["simulated_attack"] in ["ddos_synflood", "net_syn_flood", "dos_hulk", "net_http_dos"]:
                                is_genuine_threat = True
                        elif "portscan" in candidate_name.lower():
                            if (len(flow_engine.flows) > 50 and raw_net_vec[42] > 50) or state["simulated_attack"] in ["portscan", "net_port_scan"]:
                                is_genuine_threat = True
                        elif state["simulated_attack"] is not None:
                            is_genuine_threat = True
                        elif pred_prob > 0.98 and raw_net_vec[15] > 5000 and (raw_net_vec[42] > 100 or raw_net_vec[43] > 100):
                            is_genuine_threat = True

                        if is_genuine_threat:
                            detected_threat_name = candidate_name
                            detected_threat_category = candidate_name.lower().replace(" ", "_").replace("-", "_")

            # C. Supervised Memory Attention Model
            mem_pred_class = 0
            if memory_model is not None and args.os_type in ["windows", "kali"]:
                t_mem = torch.tensor(scaled_mem, dtype=torch.float32).unsqueeze(0).to(device)
                with torch.no_grad():
                    m_logits = memory_model(t_mem)
                    m_probs = F.softmax(m_logits, dim=-1)
                    mem_pred_class = torch.argmax(m_probs, dim=-1).item()
                    if mem_pred_class == 1 and m_probs[0, 1].item() > 0.90:
                        if raw_mem_vec[26] > 5 or raw_mem_vec[27] > 100 or state["simulated_attack"] in [
                            "socgholish", "mem_socgholish", "ransomware_blackcat", "mem_ransomware",
                            "mem_ransomware_spike", "coinminer", "mem_coinminer", "mem_process_hollowing",
                            "mem_dll_injection", "mem_spyware_hook"
                        ]:
                            detected_threat_name = "Host Memory Malware Infiltration"
                            detected_threat_category = state["simulated_attack"] if state["simulated_attack"] else "socgholish"

            # D. Simulation Injection Override
            if state.get("simulated_attack"):
                sim_k = str(state["simulated_attack"]).lower()
                meta = ATTACK_METRICS_PROFILES.get(sim_k, {
                    "name": str(state["simulated_attack"]).upper().replace("_", " "),
                    "score": 0.052140,
                    "cpu": 88.5,
                    "mem": 76.2,
                    "net": 24.6,
                    "features": [
                        {"name": "handles.nhandles", "value": 0.42, "impact": "negative"},
                        {"name": "pslist.nproc", "value": 0.38, "impact": "positive"},
                        {"name": "Flow Packets/s", "value": 0.29, "impact": "negative"},
                        {"name": "SYN Flag Count", "value": 0.18, "impact": "positive"},
                        {"name": "malfind.ninjections", "value": 0.15, "impact": "positive"}
                    ]
                })
                detected_threat_category = state["simulated_attack"]
                detected_threat_name = meta["name"]
                anomaly_score = max(anomaly_score, meta["score"])
                cpu = max(cpu, meta["cpu"])
                mem = max(mem, meta["mem"])
                net = max(net, meta["net"])
                shap_features = meta["features"]

            # Cooldown suppression check: guarantee stability upon clearing attack
            is_suppressed = time.time() < state.get("clear_cooldown_until", 0.0)
            if is_suppressed:
                detected_threat_name = None
                detected_threat_category = None
                is_zeroday = False
                anomaly_score = 0.00031
                cpu = min(cpu, 24.5)
                mem = min(mem, 48.0)
                net = min(net, 3.5)
                shap_features = []

            # 4. Compute Dynamic SHAP Attributions (when not simulated)
            if not is_suppressed and not state.get("simulated_attack"):
                is_mem_threat = mem_pred_class == 1 or (detected_threat_category in [
                    "socgholish", "mem_socgholish", "ransomware_blackcat", "mem_ransomware",
                    "mem_ransomware_spike", "coinminer", "mem_coinminer",
                    "mem_process_hollowing", "mem_dll_injection", "mem_spyware_hook"
                ])
                if memory_model is not None and is_mem_threat:
                    t_mem = torch.tensor(scaled_mem, dtype=torch.float32).unsqueeze(0).to(device)
                    shap_features = compute_gradient_shap(memory_model, t_mem, MEMORY_FEATURES)
                elif network_model is not None:
                    t_net = torch.tensor(scaled_net, dtype=torch.float32).unsqueeze(0).to(device)
                    shap_features = compute_gradient_shap(network_model, t_net, NETWORK_FEATURES)

            state["last_shap"] = shap_features

            # 5. Broadcast to Local HUD Clients (GUARANTEED)
            shield_status = "SECURE"
            active_display_threat = detected_threat_name
            if state["status"] == "isolated":
                shield_status = "ISOLATED"
                if not active_display_threat:
                    active_display_threat = "HOST IN NETWORK QUARANTINE"
            elif not is_suppressed and (detected_threat_category or is_zeroday or state.get("simulated_attack")):
                shield_status = "THREAT_DETECTED"
                if not active_display_threat and state.get("simulated_attack"):
                    active_display_threat = str(state["simulated_attack"]).upper().replace("_", " ")
                if state["status"] != "isolated":
                    state["status"] = "under_attack"
            elif state["status"] == "under_attack":
                state["status"] = "online" if state["is_client_logged_in"] else "standby"

            await broadcast_hud({
                "event": "client_telemetry",
                "status": state["status"],
                "shield_status": shield_status,
                "cpu": round(cpu, 1),
                "memory": round(mem, 1),
                "network": round(net, 1),
                "anomaly_score": round(anomaly_score, 6),
                "zeroday_threshold": zeroday_threshold,
                "active_threat": active_display_threat,
                "active_threat_vector": detected_threat_category or ("isolated" if state["status"] == "isolated" else None),
                "shap_features": shap_features,
                "is_active": True
            })

            # 6. Stream over active SOC WebSocket if connected
            if active_soc_ws:
                try:
                    await active_soc_ws.send(json.dumps({
                        "type": "telemetry",
                        "cpu": round(cpu, 1),
                        "memory": round(mem, 1),
                        "network": round(net, 1),
                        "status": state["status"],
                        "local_ip": my_ip
                    }))
                except Exception:
                    pass

            # 7. Background REST Telemetry Heartbeat (every 4s) to keep SOC Server SQLite fresh
            if tick_count % 2 == 0 and state.get("is_client_logged_in"):
                soc_base = get_current_soc_server_base()
                loop.run_in_executor(None, _send_rest_telemetry_guaranteed, state["client_id"], round(cpu, 1), round(mem, 1), round(net, 1), state["status"], my_ip, soc_base)

            # 8. Threat dispatching & High-Visibility Alerting
            if is_suppressed:
                current_threat = None
                canonical_key = None
            else:
                current_threat = detected_threat_category or ("zeroday_anomaly" if is_zeroday else None)
                canonical_key = CATALOG_KEY_MAP.get(current_threat, current_threat) if current_threat else None

            now_ts = time.time()
            if canonical_key is not None:
                if canonical_key != last_dispatched_threat or (now_ts - last_alert_time) > 20.0:
                    print(f"\n{'='*70}", flush=True)
                    print(f"  [Sniffer ALERT] 🚨 MALICIOUS INTRUSION DETECTED: [{detected_threat_name}]", flush=True)
                    print(f"  [Sniffer ALERT] Vector Key:    {canonical_key}", flush=True)
                    print(f"  [Sniffer ALERT] Client Node:   {state['client_id']}", flush=True)
                    print(f"  [Sniffer ALERT] Status:        UNDER_ATTACK | Integrity Shield: THREAT_DETECTED", flush=True)
                    print(f"  [Sniffer ALERT] Anomaly Score: {anomaly_score:.6f} (Threshold: {zeroday_threshold:.6f})", flush=True)
                    print(f"  [Sniffer ALERT] Live Metrics:  CPU: {cpu}% | RAM: {mem}% | NET: {net} MB/s", flush=True)
                    print(f"  [Sniffer ALERT] Alerting Local HUD Clients & Dispatching to SOC Master...", flush=True)
                    print(f"{'='*70}\n", flush=True)

                    await broadcast_hud({
                        "event": "threat_alert",
                        "vector_key": canonical_key,
                        "threat_name": detected_threat_name,
                        "anomaly_score": round(anomaly_score, 6),
                        "severity": "Critical" if "zeroday" in str(canonical_key) or "ransomware" in str(canonical_key) else "High"
                    })

                    alert_msg = {
                        "type": "threat_alert",
                        "vector_key": canonical_key,
                        "details": f"Live PyTorch Engine classified [{detected_threat_name or canonical_key}] (Loss divergence)",
                        "anomaly_score": round(anomaly_score, 6),
                        "shap_top_features": shap_features
                    }
                    if active_soc_ws:
                        try:
                            await active_soc_ws.send(json.dumps(alert_msg))
                        except Exception:
                            pass
                    soc_base = get_current_soc_server_base()
                    loop.run_in_executor(None, _post_incident_rest_guaranteed, state["client_id"], canonical_key, detected_threat_name, round(anomaly_score, 6), shap_features, soc_base)
                    last_dispatched_threat = canonical_key
                    last_alert_time = now_ts
            else:
                if last_dispatched_threat is not None:
                    print(f"[Sniffer] Threat [{last_dispatched_threat}] CLEARED. Live baseline restored.", flush=True)
                    if active_soc_ws:
                        try:
                            await active_soc_ws.send(json.dumps({
                                "type": "threat_cleared",
                                "client_id": state["client_id"]
                            }))
                        except Exception:
                            pass
                    last_dispatched_threat = None
                    last_alert_time = 0.0

        except asyncio.CancelledError:
            print("[Sniffer] Local telemetry loop cancelled.")
            break
        except Exception as e:
            print(f"[Sniffer] Telemetry tick exception: {e}")

        await asyncio.sleep(2.0)

telemetry_loop = local_telemetry_loop

# ==========================================
# 11. Main Daemon Entrypoint
# ==========================================
async def main():
    args.client_id = sanitize_client_id(args.client_id)
    state["client_id"] = args.client_id
    state["is_client_logged_in"] = True
    state["status"] = "online"
    print(f"==============================================================")
    print(f"  CYBER PULSE Standalone Client Sniffer Daemon [{args.client_id.upper()}]")
    print(f"  OS Mode: {args.os_type} | HUD Port: {args.local_port}")
    print(f"  Version: {CLIENT_VERSION} | Auto-Update: Enabled")
    print(f"  Status: ONLINE & ACTIVE")
    print(f"==============================================================")

    # Autostart flow engine and telemetry loop immediately on daemon start
    await start_telemetry()

    try:
        hud_server = await websockets.serve(local_hud_handler, args.hud_host, args.local_port)
    except OSError as e:
        print(f"[Sniffer] Port {args.local_port} in use ({e}). Reclaiming port...")
        if sys.platform == "win32":
            try:
                out = subprocess.check_output(f'netstat -ano | findstr ":{args.local_port}"', shell=True, text=True, errors="ignore")
                for line in out.splitlines():
                    parts = line.strip().split()
                    if len(parts) >= 5 and "LISTENING" in parts:
                        pid = parts[-1]
                        if pid != str(os.getpid()):
                            subprocess.call(f"taskkill /F /PID {pid}", shell=True)
                await asyncio.sleep(1.0)
                hud_server = await websockets.serve(local_hud_handler, args.hud_host, args.local_port)
                print(f"[Sniffer] Successfully bound HUD WebSocket on {args.hud_host}:{args.local_port}")
            except Exception as e2:
                print(f"[Sniffer ERROR] Could not bind port {args.local_port}: {e2}")
                return
        else:
            raise e
    asyncio.create_task(periodic_update_checker())
    await asyncio.Future()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        flow_engine.stop()
        print("\n[Sniffer] Standalone Client Sniffer Daemon stopped.")
