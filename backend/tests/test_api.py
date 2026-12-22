"""Flask REST API integration tests for app.py.

Requires Flask to be installed (e.g. inside Docker image or local venv):
  python -m unittest discover -s backend/tests -p "test_api.py" -v
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from app import create_app

    FLASK_AVAILABLE = True
except ModuleNotFoundError:
    FLASK_AVAILABLE = False


@unittest.skipUnless(FLASK_AVAILABLE, "Flask belum terpasang di environment Python saat ini.")
class ApiEndpointsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "api_test.db")
        self.app = create_app(db_path=self.db_path, seed=True, serve_frontend=False)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_health_and_headers(self) -> None:
        for path in ("/health", "/api/health"):
            res = self.client.get(path)
            self.assertEqual(res.status_code, 200)
            self.assertIn("X-Handled-By", res.headers)
            body = res.get_json()
            self.assertEqual(body["status"], "healthy")
            self.assertIn("container_id", body)

    def test_full_item_and_borrow_return_cycle(self) -> None:
        # 1. Create item
        res = self.client.post(
            "/items",
            json={
                "code": "NET-TEST-01",
                "name": "Router Uji API",
                "category": "Router",
                "total_stock": 5,
            },
        )
        self.assertEqual(res.status_code, 201)
        item_id = res.get_json()["data"]["id"]

        # 2. Borrow 2 units
        res = self.client.post(
            "/borrow",
            json={
                "item_id": item_id,
                "borrower_name": "Muhamad Risho Aulia Alghifari",
                "borrower_nim": "101012300085",
                "lab_class": "TT-47-01 / Modul 5 VLAN",
                "quantity": 2,
            },
        )
        self.assertEqual(res.status_code, 201)
        borrow_body = res.get_json()
        loan_id = borrow_body["data"]["id"]
        self.assertEqual(borrow_body["updated_item"]["available_stock"], 3)

        # 3. Attempting to delete item with active loan returns 409
        res = self.client.delete(f"/items/{item_id}")
        self.assertEqual(res.status_code, 409)

        # 4. Return item -> stock restored to 5
        res = self.client.put(
            f"/return/{loan_id}",
            json={"return_condition": "Baik", "notes": "Kabel lengkap"},
        )
        self.assertEqual(res.status_code, 200)
        ret_body = res.get_json()
        self.assertEqual(ret_body["data"]["status"], "Dikembalikan")
        self.assertEqual(ret_body["updated_item"]["available_stock"], 5)

        # 5. Double return -> 409
        res = self.client.put(f"/return/{loan_id}", json={})
        self.assertEqual(res.status_code, 409)

        # 6. Now item can be deleted
        res = self.client.delete(f"/items/{item_id}")
        self.assertEqual(res.status_code, 200)

    def test_validation_and_not_found_status_codes(self) -> None:
        res = self.client.post("/items", json={"name": "", "total_stock": -1})
        self.assertEqual(res.status_code, 400)

        res = self.client.get("/items/999999")
        self.assertEqual(res.status_code, 404)

        res = self.client.put("/return/999999", json={})
        self.assertEqual(res.status_code, 404)

        res = self.client.post("/borrow", data="{bad json", content_type="application/json")
        self.assertEqual(res.status_code, 400)


if __name__ == "__main__":
    unittest.main()
