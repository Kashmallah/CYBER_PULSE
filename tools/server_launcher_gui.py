"""
CYBER PULSE - Central SOC Master Server Dashboard Desktop Launcher
Automated launcher that initializes backend services, local sniffer, and launches the native desktop app window.
"""

import os
import sys
import time
import socket
import subprocess
import webbrowser

def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0

def get_base_dir() -> str:
    if getattr(sys, 'frozen', False):
        # Running as PyInstaller executable
        exe_dir = os.path.dirname(sys.executable)
        # Check if running from root or tools
        if os.path.exists(os.path.join(exe_dir, "backend", "server_api.py")):
            return exe_dir
        parent_dir = os.path.dirname(exe_dir)
        if os.path.exists(os.path.join(parent_dir, "backend", "server_api.py")):
            return parent_dir
        return r"C:\Users\kashm\Desktop\CYBER_PULSE"
    else:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        parent_dir = os.path.dirname(script_dir)
        if os.path.exists(os.path.join(parent_dir, "backend", "server_api.py")):
            return parent_dir
        return r"C:\Users\kashm\Desktop\CYBER_PULSE"

def find_python() -> str:
    base_dir = get_base_dir()
    venv_py = os.path.join(base_dir, ".venv", "Scripts", "pythonw.exe")
    if os.path.exists(venv_py):
        return venv_py
    venv_py = os.path.join(base_dir, ".venv", "Scripts", "python.exe")
    if os.path.exists(venv_py):
        return venv_py

    # Try standard Python 3.10 path
    py310 = r"C:\Users\kashm\AppData\Local\Programs\Python\Python310\pythonw.exe"
    if os.path.exists(py310):
        return py310

    py310_con = r"C:\Users\kashm\AppData\Local\Programs\Python\Python310\python.exe"
    if os.path.exists(py310_con):
        return py310_con

    return "pythonw"

def main():
    base_dir = get_base_dir()
    os.chdir(base_dir)

    py_cmd = find_python()
    creation_flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW

    # 1. Initialize SQLite Database if missing
    core_db = os.path.join(base_dir, "backend", "cyberpulse_core.db")
    if not os.path.exists(core_db):
        db_init_script = os.path.join(base_dir, "backend", "db_init.py")
        if os.path.exists(db_init_script):
            subprocess.run([py_cmd, db_init_script], cwd=base_dir, creationflags=creation_flags)

    # 2. Check & start SOC Backend Server (port 8000)
    if not is_port_in_use(8000):
        server_script = os.path.join(base_dir, "backend", "server_api.py")
        if os.path.exists(server_script):
            subprocess.Popen([py_cmd, server_script], cwd=base_dir, creationflags=creation_flags)

    # 3. Check & start Local Sniffer (port 9099)
    if not is_port_in_use(9099):
        sniffer_script = os.path.join(base_dir, "sniffer", "live_sniffer.py")
        if not os.path.exists(sniffer_script):
            sniffer_script = os.path.join(base_dir, "live_sniffer.py")
        if os.path.exists(sniffer_script):
            subprocess.Popen(
                [py_cmd, sniffer_script, "--client_id", "win-prod-01", "--os_type", "windows", "--server_ws", "ws://127.0.0.1:8000/ws/agent"],
                cwd=base_dir,
                creationflags=creation_flags
            )

    # 4. Launch Desktop Window
    electron_exe = os.path.join(base_dir, "desktop", "node_modules", "electron", "dist", "electron.exe")
    desktop_app_dir = os.path.join(base_dir, "desktop")
    server_url = "http://localhost:8000/server"

    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)

    # Detached creation flags to ensure window remains open when launcher exits
    detached_flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0

    if os.path.exists(electron_exe) and os.path.exists(desktop_app_dir):
        try:
            subprocess.Popen([electron_exe, desktop_app_dir], cwd=base_dir, env=env, creationflags=detached_flags, close_fds=True)
            return
        except Exception:
            pass

    # Fallback to Edge or Chrome native app mode
    edge_paths = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe")
    ]
    for ep in edge_paths:
        if os.path.exists(ep):
            try:
                subprocess.Popen([ep, f"--app={server_url}", "--window-size=1440,900"], creationflags=detached_flags, close_fds=True)
                return
            except Exception:
                pass

    chrome_paths = [
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe")
    ]
    for cp in chrome_paths:
        if os.path.exists(cp):
            try:
                subprocess.Popen([cp, f"--app={server_url}", "--window-size=1440,900"], creationflags=detached_flags, close_fds=True)
                return
            except Exception:
                pass

    webbrowser.open(server_url)

if __name__ == "__main__":
    main()

