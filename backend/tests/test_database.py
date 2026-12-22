"""Pure-stdlib unit tests for database.py (zero external dependencies).

Ideal for both local verification and Jenkins CI/CD Stage 2 (Syntax & Integrity Test).
Run with: python -m unittest discover -s backend/tests -p "test_database.py" -v
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import database as db  # noqa: E402


class DatabaseWorkflowTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_lab_hardware.db")
        db.init_db(db_path=self.db_path, seed=True)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_idempotent_seed_and_health(self) -> None:
        items_before = db.list_items(db_path=self.db_path)
        self.assertEqual(len(items_before), len(db.DEFAULT_SEED_ITEMS))

        # Re-running init_db (simulating multiple Docker replicas starting) must not duplicate seeds
        db.init_db(db_path=self.db_path, seed=True)
        items_after = db.list_items(db_path=self.db_path)
        self.assertEqual(len(items_after), len(db.DEFAULT_SEED_ITEMS))

        health = db.check_db_health(db_path=self.db_path)
        self.assertEqual(health["db_status"], "connected")
        self.assertEqual(health["items_count"], len(db.DEFAULT_SEED_ITEMS))

    def test_item_crud_and_validation(self) -> None:
        created = db.create_item(
            {
                "name": "MikroTik hEX S (RB760iGS)",
                "category": "Router",
                "total_stock": 4,
                "location": "Rak C1",
                "description": "Gigabit Ethernet router untuk praktikum BGP",
            },
            db_path=self.db_path,
        )
        self.assertTrue(created["code"].startswith("NET-RTR-"))
        self.assertEqual(created["total_stock"], 4)
        self.assertEqual(created["available_stock"], 4)
        self.assertEqual(created["status"], "Tersedia")

        # Duplicate code rejected
        with self.assertRaises(db.ConflictError):
            db.create_item(
                {
                    "code": created["code"],
                    "name": "Duplikat Router",
                    "category": "Router",
                    "total_stock": 2,
                },
                db_path=self.db_path,
            )

        # Invalid stock rejected
        with self.assertRaises(db.ValidationError):
            db.create_item(
                {"name": "Switch Invalid", "category": "Switch", "total_stock": -3},
                db_path=self.db_path,
            )

        # Update metadata and stock
        updated = db.update_item(
            created["id"],
            {"total_stock": 7, "condition": "Perlu Kalibrasi"},
            db_path=self.db_path,
        )
        self.assertEqual(updated["total_stock"], 7)
        self.assertEqual(updated["available_stock"], 7)
        self.assertEqual(updated["condition"], "Perlu Kalibrasi")

        # Delete item succeeds when no active loans
        deleted = db.delete_item(created["id"], db_path=self.db_path)
        self.assertEqual(deleted["id"], created["id"])

        with self.assertRaises(db.NotFoundError):
            db.get_item(created["id"], db_path=self.db_path)

    def test_borrow_and_return_workflow_and_stock_integrity(self) -> None:
        items = db.list_items(db_path=self.db_path)
        router = items[0]
        initial_stock = router["available_stock"]

        # Borrow 3 units
        borrow_res = db.borrow_item(
            {
                "item_id": router["id"],
                "borrower_name": "Muhammad Nabil Nafis Savero",
                "borrower_nim": "101012300147",
                "lab_class": "TT-47-01 / Modul 4 OSPF",
                "quantity": 3,
                "notes": "Adaptor lengkap",
            },
            db_path=self.db_path,
        )
        loan = borrow_res["loan"]
        self.assertEqual(loan["status"], db.LOAN_STATUS_BORROWED)
        self.assertEqual(borrow_res["item"]["available_stock"], initial_stock - 3)
        self.assertEqual(borrow_res["item"]["borrowed_stock"], 3)

        # Cannot reduce total_stock below currently borrowed quantity
        with self.assertRaises(db.ConflictError):
            db.update_item(router["id"], {"total_stock": 2}, db_path=self.db_path)

        # Cannot delete item while active loan exists
        with self.assertRaises(db.ConflictError):
            db.delete_item(router["id"], db_path=self.db_path)

        # Cannot delete active loan directly
        with self.assertRaises(db.ConflictError):
            db.delete_loan(loan["id"], db_path=self.db_path)

        # Cannot borrow more than available
        with self.assertRaises(db.ConflictError):
            db.borrow_item(
                {
                    "item_id": router["id"],
                    "borrower_name": "Muhammad Fizhuka Ihza",
                    "borrower_nim": "101012330399",
                    "quantity": initial_stock,
                },
                db_path=self.db_path,
            )

        # Return borrowed units -> stock restored
        return_res = db.return_item(
            loan["id"],
            {"return_condition": "Baik", "notes": "Reset factory selesai"},
            db_path=self.db_path,
        )
        self.assertEqual(return_res["loan"]["status"], db.LOAN_STATUS_RETURNED)
        self.assertIsNotNone(return_res["loan"]["returned_at"])
        self.assertEqual(return_res["item"]["available_stock"], initial_stock)
        self.assertEqual(return_res["item"]["borrowed_stock"], 0)

        # Double return must fail with ConflictError
        with self.assertRaises(db.ConflictError):
            db.return_item(loan["id"], {}, db_path=self.db_path)

        # Deleting returned loan history succeeds
        deleted_loan = db.delete_loan(loan["id"], db_path=self.db_path)
        self.assertEqual(deleted_loan["id"], loan["id"])

    def test_concurrent_borrow_prevents_overselling(self) -> None:
        scarce = db.create_item(
            {"name": "Switch Terbatas", "category": "Switch", "total_stock": 3},
            db_path=self.db_path,
        )

        successes: list[int] = []
        conflicts: list[str] = []
        errors: list[Exception] = []
        lock = threading.Lock()

        def worker(idx: int) -> None:
            try:
                res = db.borrow_item(
                    {
                        "item_id": scarce["id"],
                        "borrower_name": f"Praktikan {idx}",
                        "borrower_nim": f"101012300{idx:03d}",
                        "quantity": 1,
                    },
                    db_path=self.db_path,
                )
                with lock:
                    successes.append(res["loan"]["id"])
            except db.ConflictError as exc:
                with lock:
                    conflicts.append(exc.message)
            except Exception as exc:
                with lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(len(successes), 3)
        self.assertEqual(len(conflicts), 7)

        refreshed = db.get_item(scarce["id"], db_path=self.db_path)
        self.assertEqual(refreshed["available_stock"], 0)
        self.assertEqual(refreshed["status"], "Habis Dipinjam")

    def test_persistence_across_reinit(self) -> None:
        created = db.create_item(
            {"code": "NET-IMM-99", "name": "Alat Uji Persistensi", "category": "Lainnya", "total_stock": 2},
            db_path=self.db_path,
        )
        # Re-initialize DB connection on same file path (simulates container recreation on Named Volume)
        db.init_db(db_path=self.db_path, seed=True)
        fetched = db.get_item(created["id"], db_path=self.db_path)
        self.assertEqual(fetched["code"], "NET-IMM-99")
        self.assertEqual(fetched["name"], "Alat Uji Persistensi")


if __name__ == "__main__":
    unittest.main()
