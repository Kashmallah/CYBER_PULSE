#!/usr/bin/env python3
"""
CYBER PULSE - Endpoint Client Automated Update Engine
Executes on desktop app / enclave startup before the sniffer daemon or web UI loads.
Queries SOC Master /api/client/version, compares against local version.json,
and automatically downloads & applies updates when available.
"""

import os
import sys
import json
import urllib.request
import zipfile
import shutil
import argparse
import time

def log(msg: str):
    print(f"[AutoUpdate] {msg}", flush=True)

def discover_server(preferred_host=None, port=8000) -> str:
    """Finds the active SOC Master base URL using LAN discovery or loopback candidates."""
    if preferred_host and preferred_host not in ["127.0.0.1", "localhost", "0.0.0.0"]:
        cand = f"http://{preferred_host}:{port}"
        try:
            with urllib.request.urlopen(f"{cand}/api/health", timeout=0.8) as resp:
                if resp.status == 200:
                    return cand
        except Exception:
            pass

    # Try client_server's discover_soc_server if available
    try:
        from client_server import discover_soc_server
        discovered = discover_soc_server()
        if discovered:
            return discovered.rstrip("/")
    except Exception:
        pass

    # Probe physical LAN and localhost candidates
    for cand in ["http://10.97.25.2:8000", "http://192.168.229.1:8000", "http://192.168.10.3:8000", f"http://127.0.0.1:{port}", f"http://localhost:{port}"]:
        try:
            with urllib.request.urlopen(f"{cand}/api/health", timeout=0.6) as resp:
                if resp.status == 200:
                    return cand
        except Exception:
            pass

    return f"http://{preferred_host or '127.0.0.1'}:{port}"

def get_local_version(version_file: str) -> dict:
    if os.path.exists(version_file):
        try:
            with open(version_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception as e:
            log(f"Warning reading local version.json: {e}")
    return {"version": "0.0.0", "hash": "none"}

def check_and_update(target_dir: str = None, server_url: str = None) -> bool:
    """
    Checks for available client package updates from SOC Master.
    Downloads and applies updates first before client launches.
    Returns True if an update was applied, False otherwise.
    """
    if not target_dir:
        target_dir = os.path.abspath(os.path.dirname(__file__))

    version_file = os.path.join(target_dir, "version.json")
    local_meta = get_local_version(version_file)
    local_ver = str(local_meta.get("version", "0.0.0"))
    local_hash = str(local_meta.get("hash", ""))

    log("=" * 64)
    log("CYBER PULSE ENDPOINT ENCLAVE - STARTUP UPDATE CHECK")
    log(f"Target Directory: {target_dir}")
    log(f"Current Version:  v{local_ver}")

    base_url = (server_url or discover_server()).rstrip("/")
    log(f"SOC Master URL:   {base_url}")
    log("=" * 64)

    version_api_url = f"{base_url}/api/client/version"
    remote_meta = None
    try:
        req = urllib.request.Request(version_api_url, headers={"User-Agent": "CyberPulse-Updater/2.4"})
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            if resp.status == 200:
                remote_meta = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        log(f"SOC Master update server not reachable ({e}). Starting with cached v{local_ver}.")
        return False

    if not remote_meta or not isinstance(remote_meta, dict):
        log("No valid remote version metadata returned. Skipping update.")
        return False

    remote_ver = str(remote_meta.get("version", "")).strip()
    remote_hash = str(remote_meta.get("hash", "")).strip()
    download_url = remote_meta.get("download_url") or f"{base_url}/download/client_enclave.zip"

    # Resolve relative URL if needed
    if download_url.startswith("/"):
        download_url = f"{base_url}{download_url}"

    log(f"SOC Master Version: v{remote_ver} (checksum: {remote_hash[:8]})")

    # Determine if update is required
    needs_update = False
    if local_ver == "0.0.0":
        needs_update = True
    elif remote_ver and remote_ver != local_ver:
        needs_update = True
    elif remote_hash and remote_hash not in ["", "unknown", "DYNAMIC"] and remote_hash != local_hash:
        needs_update = True

    if not needs_update:
        log(f"Client Enclave is up to date (v{local_ver}). Starting client components...")
        return False

    log(f"New client package detected (v{remote_ver}). Downloading update first...")
    temp_zip = os.path.join(target_dir, "temp_client_update.zip")

    try:
        req = urllib.request.Request(download_url, headers={"User-Agent": "CyberPulse-Updater/2.4"})
        with urllib.request.urlopen(req, timeout=45) as resp, open(temp_zip, "wb") as out_f:
            total_size = resp.getheader("Content-Length")
            copied = 0
            block_size = 65536
            while True:
                chunk = resp.read(block_size)
                if not chunk:
                    break
                out_f.write(chunk)
                copied += len(chunk)

        log(f"Downloaded {copied / (1024*1024):.2f} MB. Extracting client files...")

        # Extract safely over target directory, preserving python venvs, sqlite dbs, and local configs
        PROTECTED_PREFIXES = (".venv", "data", "logs", "__pycache__", ".git")
        PROTECTED_EXTENSIONS = (".db", ".sqlite", ".log")

        with zipfile.ZipFile(temp_zip, "r") as zf:
            for member in zf.infolist():
                norm_name = member.filename.replace("\\", "/")
                # Skip protected directories or files
                if any(norm_name.startswith(p) for p in PROTECTED_PREFIXES):
                    continue
                if any(norm_name.endswith(ext) for ext in PROTECTED_EXTENSIONS):
                    continue
                zf.extract(member, target_dir)

        if os.path.exists(temp_zip):
            try:
                os.remove(temp_zip)
            except Exception:
                pass

        # Write updated version.json
        with open(version_file, "w", encoding="utf-8") as vf:
            json.dump({
                "version": remote_ver,
                "hash": remote_hash,
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "download_url": "/download/client_enclave.zip"
            }, vf, indent=2)

        log(f"SUCCESS: Client Enclave successfully updated to version {remote_ver}!")
        return True

    except Exception as e:
        log(f"ERROR: Client auto-update failed: {e}. Falling back to existing client installation.")
        if os.path.exists(temp_zip):
            try:
                os.remove(temp_zip)
            except Exception:
                pass
        return False

def main():
    parser = argparse.ArgumentParser(description="CYBER PULSE Endpoint Client Auto-Updater")
    parser.add_argument("--target_dir", type=str, default=None, help="Target installation directory")
    parser.add_argument("--server_url", type=str, default=None, help="Base URL of SOC Master Server")
    parser.add_argument("--server_host", type=str, default=None, help="Hostname / IP of SOC Master Server")
    args = parser.parse_args()

    s_url = args.server_url
    if not s_url and args.server_host:
        s_url = f"http://{args.server_host}:8000"

    t_dir = args.target_dir
    if not t_dir:
        # Default to client_enclave directory if running from repo, or current directory
        if os.path.exists("client_enclave"):
            t_dir = os.path.abspath("client_enclave")
        else:
            t_dir = os.path.abspath(".")

    check_and_update(t_dir, s_url)

if __name__ == "__main__":
    main()
