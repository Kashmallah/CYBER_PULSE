#!/usr/bin/env python3
"""
Utility: Clear Attack Simulation & Restore Clean Baseline Telemetry
Resets sniffer state, clears any active attack injection, and restores SECURE shield status.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from attack_helper import clear_simulation

if __name__ == "__main__":
    arg1 = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    if arg1 in ["win-prod-01", "win-prod-1", "prod-01"] or not (arg1.replace(".", "").isdigit() or arg1 == "localhost"):
        client_id = arg1
        host = sys.argv[2] if len(sys.argv) > 2 and (sys.argv[2].replace(".", "").isdigit() or sys.argv[2] == "localhost") else "127.0.0.1"
        port = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3].isdigit() else 9099
    else:
        host = arg1
        port = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 9099
        client_id = sys.argv[3] if len(sys.argv) > 3 else "win-prod-01"

    print(f"\n[*] Sending clear simulation command for [{client_id}] to CYBER PULSE daemon (host={host}, port={port})...")
    clear_simulation(host=host, port=port, client_id=client_id)
    print("[+] Normal baseline telemetry restored.\n")
