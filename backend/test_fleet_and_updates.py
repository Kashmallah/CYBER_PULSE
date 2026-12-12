import unittest
import os
import sys
import json
import sqlite3

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fastapi.testclient import TestClient
from server_api import app, get_db

class TestFleetAndUpdates(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        # Ensure win-prod-01 is restored from any quarantine before fleet testing
        self.client.post("/api/fleet/endpoints/reconnect/win-prod-01")

    def test_01_edit_endpoint_details(self):
        """Test editing client machine details on Manage Fleet page updates SQLite DB."""
        # 1. Edit win-prod-01
        update_payload = {
            "hostname": "WIN10-FINANCE-PRIMARY",
            "ip_address": "192.168.10.150",
            "os_type": "Windows 10",
            "location_name": "Executive Command & Finance Hub",
            "passcode": "secureClientPass456",
            "geo_lat": 40.7128,
            "geo_lng": -74.0060
        }
        res = self.client.put("/api/fleet/endpoints/win-prod-01", json=update_payload)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["endpoint"]["hostname"], "WIN10-FINANCE-PRIMARY")
        self.assertEqual(data["endpoint"]["ip_address"], "192.168.10.150")
        self.assertEqual(data["endpoint"]["os_type"], "Windows 10")
        self.assertEqual(data["endpoint"]["location_name"], "Executive Command & Finance Hub")
        self.assertEqual(data["endpoint"]["passcode"], "secureClientPass456")

        # 2. Verify directly from SQLite database
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT hostname, ip_address, os_type, location_name, passcode, geo_lat, geo_lng FROM endpoints WHERE id = 'win-prod-01'")
        row = c.fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row["hostname"], "WIN10-FINANCE-PRIMARY")
        self.assertEqual(row["ip_address"], "192.168.10.150")
        self.assertEqual(row["os_type"], "Windows 10")
        self.assertEqual(row["location_name"], "Executive Command & Finance Hub")
        self.assertEqual(row["passcode"], "secureClientPass456")
        self.assertAlmostEqual(row["geo_lat"], 40.7128, places=3)
        self.assertAlmostEqual(row["geo_lng"], -74.0060, places=3)
        print("[PASS] Test Edit Endpoint persisted in SQLite database successfully.")

    def test_02_windows_client_heartbeat_online_status(self):
        """Test that Windows client heartbeats keep the client online on the server dashboard."""
        # 1. Client logs in or sends heartbeat
        hb_res = self.client.post("/api/fleet/endpoints/heartbeat/win-prod-01", json={
            "client_id": "win-prod-01",
            "ip_address": "192.168.10.150"
        })
        self.assertEqual(hb_res.status_code, 200)
        self.assertEqual(hb_res.json()["node_status"], "online")

        # 2. Query /api/fleet/endpoints and verify status is 'online'
        list_res = self.client.get("/api/fleet/endpoints")
        self.assertEqual(list_res.status_code, 200)
        endpoints = list_res.json()["endpoints"]
        win_node = next((e for e in endpoints if e["id"] == "win-prod-01"), None)
        self.assertIsNotNone(win_node)
        self.assertEqual(win_node["status"], "online")
        print("[PASS] Test Windows Client shows online on server fleet after heartbeat.")

    def test_03_websocket_heartbeat_handling(self):
        """Test that client_heartbeat over WebSocket maintains online status."""
        with self.client.websocket_connect("/ws/soc") as ws:
            ws.send_json({
                "type": "client_heartbeat",
                "client_id": "win-prod-01"
            })
        
        # Verify endpoint is still online
        list_res = self.client.get("/api/fleet/endpoints")
        endpoints = list_res.json()["endpoints"]
        win_node = next((e for e in endpoints if e["id"] == "win-prod-01"), None)
        self.assertEqual(win_node["status"], "online")
        print("[PASS] Test WebSocket client heartbeat processed successfully.")

    def test_04_client_version_and_update_package(self):
        """Test client version endpoint and download availability for startup auto-update."""
        res = self.client.get("/api/client/version")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("version", data)
        self.assertIn("hash", data)
        self.assertIn("download_url", data)

        # Check that download_url can be fetched
        dl_res = self.client.get("/download/client_enclave.zip")
        self.assertEqual(dl_res.status_code, 200)
        self.assertGreater(len(dl_res.content), 1000000) # > 1MB
        print(f"[PASS] Test Client package download ready for auto-update ({len(dl_res.content)/(1024*1024):.2f} MB).")

    def test_05_client_logout_shows_offline_on_server(self):
        """Test that client logout immediately marks endpoint offline and stays offline against stale heartbeats."""
        # 1. Bring client online via client login
        login_res = self.client.post("/api/auth/login/client", json={"client_id": "win-prod-01", "passcode": "secureClientPass456"})
        self.assertEqual(login_res.status_code, 200)
        ep_list = self.client.get("/api/fleet/endpoints").json()["endpoints"]
        win = next(e for e in ep_list if e["id"] == "win-prod-01")
        self.assertEqual(win["status"], "online")

        # 2. Client logs out
        logout_res = self.client.post("/api/fleet/endpoints/logout/win-prod-01")
        self.assertEqual(logout_res.status_code, 200)

        # 3. Server dashboard queries endpoints - must show offline immediately
        ep_list_after = self.client.get("/api/fleet/endpoints").json()["endpoints"]
        win_after = next(e for e in ep_list_after if e["id"] == "win-prod-01")
        self.assertEqual(win_after["status"], "offline")
        self.assertEqual(win_after["cpu_usage"], 0.0)

        # 4. In-flight heartbeat after logout must be ignored and not revive endpoint to online
        hb_after = self.client.post("/api/fleet/endpoints/heartbeat/win-prod-01", json={"client_id": "win-prod-01"})
        self.assertEqual(hb_after.status_code, 200)
        self.assertEqual(hb_after.json()["status"], "ignored")

        ep_list_check = self.client.get("/api/fleet/endpoints").json()["endpoints"]
        win_check = next(e for e in ep_list_check if e["id"] == "win-prod-01")
        self.assertEqual(win_check["status"], "offline")

        # 5. Agent WebSocket reconnect while offline does not revive endpoint to online
        with self.client.websocket_connect("/ws/agent/win-prod-01") as ws:
            ep_list_ws = self.client.get("/api/fleet/endpoints").json()["endpoints"]
            win_ws = next(e for e in ep_list_ws if e["id"] == "win-prod-01")
            self.assertEqual(win_ws["status"], "offline")

        print("[PASS] Test Client Logout marks endpoint offline immediately on server dashboard.")

if __name__ == "__main__":
    unittest.main()
