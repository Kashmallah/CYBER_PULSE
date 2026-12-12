#!/usr/bin/env python3
"""
CYBER PULSE - Endpoint Client Automated Dependency Bootstrapper
Ensures all required Python packages (PyTorch CPU, psutil, websockets, scikit-learn, etc.)
are fully installed in the local environment without requiring any user intervention.
"""

import sys
import os
import subprocess
import shutil

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REQUIREMENTS_PATH = os.path.join(BASE_DIR, "requirements.txt")

CORE_MODULES = [
    ("websockets", "websockets"),
    ("psutil", "psutil"),
    ("numpy", "numpy"),
]

OPTIONAL_MODULES = [
    ("joblib", "joblib"),
    ("scikit-learn", "sklearn"),
    ("torch", "torch"),
]

def log(msg: str):
    print(f"[CYBER PULSE Bootstrap] {msg}", flush=True)

def get_missing_modules(modules_list):
    missing = []
    for pkg_name, import_name in modules_list:
        try:
            __import__(import_name)
        except ImportError:
            missing.append(pkg_name)
    return missing

def install_dependencies():
    core_missing = get_missing_modules(CORE_MODULES)
    py_exe = sys.executable

    # 1. Install Core Dependencies FIRST (websockets, psutil, numpy) - Fast & Essential
    if core_missing:
        log(f"Installing essential sniffer dependencies: {', '.join(core_missing)}...")
        try:
            subprocess.call([py_exe, "-m", "pip", "install", *core_missing, "--no-warn-script-location", "--quiet"], cwd=BASE_DIR)
        except Exception as e:
            log(f"[WARNING] Core pip install error: {e}")

    # Verify core dependencies
    still_missing_core = get_missing_modules(CORE_MODULES)
    if still_missing_core:
        log(f"[ERROR] Could not install critical sniffer dependencies: {still_missing_core}")
        return False

    # 2. Install ML helpers (joblib, scikit-learn)
    ml_missing = get_missing_modules([("joblib", "joblib"), ("scikit-learn", "sklearn")])
    if ml_missing:
        log(f"Installing machine learning utilities: {', '.join(ml_missing)}...")
        try:
            subprocess.call([py_exe, "-m", "pip", "install", *ml_missing, "--no-warn-script-location", "--quiet"], cwd=BASE_DIR)
        except Exception:
            pass

    # 3. Optional PyTorch inference engine
    torch_missing = get_missing_modules([("torch", "torch")])
    if torch_missing:
        log("Attempting PyTorch CPU runtime setup (non-blocking)...")
        try:
            cmd_torch = [
                py_exe, "-m", "pip", "install", "torch",
                "--index-url", "https://download.pytorch.org/whl/cpu",
                "--no-warn-script-location", "--quiet"
            ]
            # Use short timeout so it doesn't block client launch if network is slow/offline
            subprocess.call(cmd_torch, cwd=BASE_DIR, timeout=45)
        except Exception:
            log("[NOTE] PyTorch offline fallback active. Analytical heuristic defense models ready.")

    log("Client enclave environment verified and operational!")
    return True

if __name__ == "__main__":
    success = install_dependencies()
    sys.exit(0 if success else 1)
