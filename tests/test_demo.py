"""Checks that the runnable demo stays isolated and exposes real workflow behavior."""
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
from app.policy import today_ist, valid_date
from app.process_lock import process_lock
from scripts.demo import build_demo


class DemoTests(unittest.TestCase):
    def test_process_lock_refuses_concurrent_open_and_allows_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "worker.lock"
            with process_lock(path):
                with self.assertRaises(RuntimeError):
                    with process_lock(path):
                        self.fail("second worker must not acquire lock")
            with process_lock(path):
                self.assertTrue(path.exists())

    def test_demo_end_to_end(self):
        with tempfile.TemporaryDirectory() as folder:
            app = build_demo(folder)
            with TestClient(app) as client:
                h = client.get("/health").json()
                self.assertEqual(h["mode"], "demo")
                self.assertFalse(h["ai_configured"])
                self.assertFalse(h["eval_enabled"])
                self.assertEqual(client.get("/").status_code, 200)
                self.assertEqual(
                    client.post(
                        "/api/eval/conversations",
                        json={"awb": "DEMO-001", "tms_api_key": "bogus"}
                    ).status_code,
                    404
                )

                queue = client.get("/api/ops/conversations").json()
                self.assertEqual(len(queue), 12)
                self.assertTrue(any(r["state"] == "RESOLVED" for r in queue))
                self.assertTrue(any(r["state"] == "HUMAN_TAKEOVER" for r in queue))

                row = next(r for r in queue if r["awb"] == "DEMO-001")
                cid = row["id"]
                customer = f"/api/customer/{cid}"
                self.assertEqual(client.get(f"/chat/{cid}").status_code, 200)
                self.assertEqual(client.get(customer).json()["mode"], "demo")

                today = today_ist()
                target = next(
                    today + timedelta(days=i)
                    for i in range(4)
                    if valid_date((today + timedelta(days=i)).isoformat(), today)
                )
                res = client.post(
                    customer + "/messages",
                    json={"text": f"Deliver {target.isoformat()} morning"}
                )
                self.assertEqual(res.status_code, 200)
                self.assertIn("confirm", res.json()["messages"][0]["text"].lower())
                self.assertEqual(client.get(customer).json()["state"], "AWAITING_CONFIRMATION")
                detail = client.get(f"/api/ops/conversations/{cid}").json()
                self.assertFalse(detail["actions"])

                res = client.post(customer + "/messages", json={"text": "Yes"})
                self.assertEqual(res.status_code, 200)
                detail = client.get(f"/api/ops/conversations/{cid}").json()
                self.assertEqual(detail["conversation"]["state"], "RESOLVED")
                self.assertEqual(detail["actions"][0]["status"], "succeeded")

                self.assertEqual(
                    client.post(customer + "/messages", json={"text": "Yes"}).status_code,
                    200
                )
                detail = client.get(f"/api/ops/conversations/{cid}").json()
                self.assertEqual(len(detail["actions"]), 1)

                manual = next(r for r in queue if r["awb"] == "DEMO-005")
                mid = manual["id"]
                self.assertEqual(client.post(f"/api/ops/conversations/{mid}/takeover").status_code, 200)
                self.assertEqual(
                    client.post(f"/api/ops/conversations/{mid}/messages",
                                json={"text": "We are checking your request."}).status_code,
                    200
                )
                self.assertEqual(client.get(f"/api/customer/{mid}").json()["state"], "HUMAN_TAKEOVER")

                metrics = client.get("/api/ops/metrics").json()
                self.assertEqual(metrics["ingested"], 12)
                self.assertGreaterEqual(metrics["rescued"], 3)

            # Opening same demo after shutdown retains state without duplicate seeding.
            app2 = build_demo(folder)
            with TestClient(app2) as client:
                queue = client.get("/api/ops/conversations").json()
                self.assertEqual(len(queue), 12)
                self.assertEqual(next(r["state"] for r in queue if r["awb"] == "DEMO-001"), "RESOLVED")


if __name__ == "__main__":
    unittest.main()
