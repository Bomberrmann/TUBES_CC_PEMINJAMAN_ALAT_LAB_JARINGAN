"""SQLite persistence and transactional workflow logic for Lab Jaringan Hardware Lending.

Designed for multi-replica Docker Compose deployments sharing a single Named Volume
(`lab-hardware-data` mounted at `/data`). Uses SQLite WAL mode, busy_timeout,
and BEGIN IMMEDIATE transactions with lock-retry to guarantee data consistency
under concurrent Grafana k6 stress tests and Data Immunity across container restarts.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

ALLOWED_CATEGORIES = (
    "Router",
    "Switch",
    "Crimping Tool",
    "Cable Tester",
    "Access Point",
    "Kabel & Aksesoris",
    "Lainnya",
)

ALLOWED_CONDITIONS = (
    "Baik",
    "Perlu Kalibrasi",
    "Rusak Ringan",
)

LOAN_STATUS_BORROWED = "Dipinjam"
LOAN_STATUS_RETURNED = "Dikembalikan"

DEFAULT_SEED_ITEMS = (
    {
        "code": "NET-RTR-01",
        "name": "MikroTik",
        "category": "Router",
        "total_stock": 10,
        "condition": "Baik",
        "location": "Rak A1",
        "description": "Praktikum routing jaringan.",
    },
    {
        "code": "NET-SWC-01",
        "name": "Switch",
        "category": "Switch",
        "total_stock": 6,
        "condition": "Baik",
        "location": "Rak A2",
        "description": "Praktikum VLAN & switching.",
    },
    {
        "code": "NET-CRM-01",
        "name": "Crimping Tool",
        "category": "Crimping Tool",
        "total_stock": 15,
        "condition": "Baik",
        "location": "Laci B1",
        "description": "Memasang konektor kabel LAN.",
    },
    {
        "code": "NET-TST-01",
        "name": "LAN Tester",
        "category": "Cable Tester",
        "total_stock": 12,
        "condition": "Baik",
        "location": "Laci B2",
        "description": "Mengecek koneksi kabel UTP.",
    },
    {
        "code": "NET-AP-01",
        "name": "Access Point",
        "category": "Access Point",
        "total_stock": 5,
        "condition": "Baik",
        "location": "Rak A3",
        "description": "Praktikum jaringan nirkabel.",
    },
    {
        "code": "NET-CON-01",
        "name": "Kabel Console",
        "category": "Kabel & Aksesoris",
        "total_stock": 8,
        "condition": "Baik",
        "location": "Laci B3",
        "description": "Konfigurasi perangkat via CLI.",
    },
)

MAX_LOCK_RETRIES = 6
LOCK_RETRY_BASE_SECONDS = 0.05


class AppError(Exception):
    """Base application error carrying an HTTP status code and error code."""

    status_code = 500
    error_code = "INTERNAL_ERROR"

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ValidationError(AppError):
    status_code = 400
    error_code = "VALIDATION_ERROR"


class NotFoundError(AppError):
    status_code = 404
    error_code = "NOT_FOUND"


class ConflictError(AppError):
    status_code = 409
    error_code = "CONFLICT"


def get_db_path(override: str | None = None) -> str:
    """Resolve SQLite database path from explicit argument, DB_PATH env, or local default."""
    if override:
        return override
    env_path = os.getenv("DB_PATH", "").strip()
    if env_path:
        return env_path
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "lab_hardware.db")


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _connect(db_path: str) -> sqlite3.Connection:
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 10000;")
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
    except sqlite3.OperationalError:
        # Fallback cleanly if filesystem doesn't support WAL (rare network mounts)
        pass
    return conn


@contextmanager
def _write_transaction(db_path: str) -> Iterator[sqlite3.Connection]:
    """Open a BEGIN IMMEDIATE SQLite transaction with automatic retry on lock contention."""
    last_err: Exception | None = None
    for attempt in range(MAX_LOCK_RETRIES):
        conn = _connect(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                yield conn
                conn.execute("COMMIT;")
                return
            except Exception:
                try:
                    conn.execute("ROLLBACK;")
                except sqlite3.Error:
                    pass
                raise
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and attempt < MAX_LOCK_RETRIES - 1:
                last_err = exc
                time.sleep(LOCK_RETRY_BASE_SECONDS * (attempt + 1))
                continue
            raise
        finally:
            conn.close()
    if last_err is not None:
        raise last_err


def _serialize_item(row: sqlite3.Row, active_loan_count: int = 0) -> dict[str, Any]:
    total_stock = int(row["total_stock"])
    available_stock = int(row["available_stock"])
    borrowed_stock = max(0, total_stock - available_stock)
    return {
        "id": int(row["id"]),
        "code": row["code"],
        "name": row["name"],
        "category": row["category"],
        "total_stock": total_stock,
        "available_stock": available_stock,
        "borrowed_stock": borrowed_stock,
        "status": "Tersedia" if available_stock > 0 else "Habis Dipinjam",
        "condition": row["condition"],
        "location": row["location"],
        "description": row["description"],
        "active_loan_count": int(active_loan_count),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _serialize_loan(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "item_id": int(row["item_id"]),
        "item_code": row["item_code"],
        "item_name": row["item_name"],
        "item_category": row["item_category"],
        "borrower_name": row["borrower_name"],
        "borrower_nim": row["borrower_nim"],
        "lab_class": row["lab_class"],
        "quantity": int(row["quantity"]),
        "status": row["status"],
        "notes": row["notes"],
        "return_condition": row["return_condition"],
        "borrowed_at": row["borrowed_at"],
        "returned_at": row["returned_at"],
    }


def _require_non_empty_str(value: Any, field: str, min_len: int = 1, max_len: int = 120) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"Field '{field}' wajib berupa teks.", {"field": field})
    cleaned = value.strip()
    if len(cleaned) < min_len:
        raise ValidationError(
            f"Field '{field}' wajib diisi (minimal {min_len} karakter).",
            {"field": field},
        )
    if len(cleaned) > max_len:
        raise ValidationError(
            f"Field '{field}' maksimal {max_len} karakter.",
            {"field": field},
        )
    return cleaned


def _optional_str(value: Any, field: str, default: str = "", max_len: int = 300) -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValidationError(f"Field '{field}' harus berupa teks.", {"field": field})
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ValidationError(
            f"Field '{field}' maksimal {max_len} karakter.",
            {"field": field},
        )
    return cleaned


def _parse_int(value: Any, field: str, min_val: int, max_val: int = 10000) -> int:
    if isinstance(value, bool) or value is None:
        raise ValidationError(f"Field '{field}' wajib berupa bilangan bulat.", {"field": field})
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            f"Field '{field}' wajib berupa bilangan bulat.", {"field": field}
        ) from exc
    if parsed < min_val or parsed > max_val:
        raise ValidationError(
            f"Field '{field}' harus berada di rentang {min_val} hingga {max_val}.",
            {"field": field},
        )
    return parsed


def _generate_item_code(conn: sqlite3.Connection, category: str) -> str:
    prefix_map = {
        "Router": "RTR",
        "Switch": "SWC",
        "Crimping Tool": "CRM",
        "Cable Tester": "TST",
        "Access Point": "AP",
        "Kabel & Aksesoris": "KBL",
    }
    prefix = prefix_map.get(category, "LAB")
    row = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM items;").fetchone()
    seq = int(row["max_id"]) + 1
    while True:
        candidate = f"NET-{prefix}-{seq:02d}"
        exists = conn.execute(
            "SELECT 1 FROM items WHERE UPPER(code) = UPPER(?);", (candidate,)
        ).fetchone()
        if not exists:
            return candidate
        seq += 1


def init_db(db_path: str | None = None, seed: bool = True) -> str:
    """Create schema, indexes, and idempotent seed data safely across replicas."""
    path = get_db_path(db_path)
    with _write_transaction(path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                total_stock INTEGER NOT NULL CHECK(total_stock >= 0),
                available_stock INTEGER NOT NULL CHECK(
                    available_stock >= 0 AND available_stock <= total_stock
                ),
                condition TEXT NOT NULL DEFAULT 'Baik',
                location TEXT NOT NULL DEFAULT 'Rak Lab Jaringan',
                description TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                borrower_name TEXT NOT NULL,
                borrower_nim TEXT NOT NULL,
                lab_class TEXT NOT NULL DEFAULT '',
                quantity INTEGER NOT NULL CHECK(quantity >= 1),
                status TEXT NOT NULL CHECK(status IN ('Dipinjam', 'Dikembalikan')),
                notes TEXT NOT NULL DEFAULT '',
                return_condition TEXT NOT NULL DEFAULT '',
                borrowed_at TEXT NOT NULL,
                returned_at TEXT,
                FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
            );
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_items_category ON items(category);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_loans_item_id ON loans(item_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_loans_status ON loans(status);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_loans_borrowed_at ON loans(borrowed_at DESC);")

        if seed:
            seeded = conn.execute(
                "SELECT value FROM meta WHERE key = 'seeded';"
            ).fetchone()
            item_count = conn.execute("SELECT COUNT(*) AS c FROM items;").fetchone()["c"]
            if seeded is None and int(item_count) == 0:
                now = utc_now_iso()
                for item in DEFAULT_SEED_ITEMS:
                    conn.execute(
                        """
                        INSERT INTO items (
                            code, name, category, total_stock, available_stock,
                            condition, location, description, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            item["code"],
                            item["name"],
                            item["category"],
                            item["total_stock"],
                            item["total_stock"],
                            item["condition"],
                            item["location"],
                            item["description"],
                            now,
                            now,
                        ),
                    )
                conn.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES ('seeded', '1');"
                )
    return path


def check_db_health(db_path: str | None = None) -> dict[str, Any]:
    """Verify database connectivity and return basic record counts."""
    path = get_db_path(db_path)
    conn = _connect(path)
    try:
        conn.execute("SELECT 1;").fetchone()
        items_count = int(conn.execute("SELECT COUNT(*) AS c FROM items;").fetchone()["c"])
        active_loans = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM loans WHERE status = ?;",
                (LOAN_STATUS_BORROWED,),
            ).fetchone()["c"]
        )
        return {
            "db_status": "connected",
            "db_path": path,
            "items_count": items_count,
            "active_loans_count": active_loans,
        }
    finally:
        conn.close()


def get_summary(db_path: str | None = None) -> dict[str, Any]:
    """Return aggregate inventory and loan metrics for the dashboard."""
    path = get_db_path(db_path)
    conn = _connect(path)
    try:
        item_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_items,
                COALESCE(SUM(total_stock), 0) AS total_units,
                COALESCE(SUM(available_stock), 0) AS available_units,
                COALESCE(SUM(total_stock - available_stock), 0) AS borrowed_units
            FROM items;
            """
        ).fetchone()
        loan_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_loans,
                COALESCE(SUM(CASE WHEN status = 'Dipinjam' THEN 1 ELSE 0 END), 0) AS active_loans,
                COALESCE(SUM(CASE WHEN status = 'Dikembalikan' THEN 1 ELSE 0 END), 0) AS returned_loans
            FROM loans;
            """
        ).fetchone()
        cat_rows = conn.execute(
            """
            SELECT category, COUNT(*) AS count, COALESCE(SUM(available_stock), 0) AS available_units
            FROM items
            GROUP BY category
            ORDER BY category ASC;
            """
        ).fetchall()
        return {
            "total_items": int(item_stats["total_items"]),
            "total_units": int(item_stats["total_units"]),
            "available_units": int(item_stats["available_units"]),
            "borrowed_units": int(item_stats["borrowed_units"]),
            "total_loans": int(loan_stats["total_loans"]),
            "active_loans": int(loan_stats["active_loans"]),
            "returned_loans": int(loan_stats["returned_loans"]),
            "categories": [
                {
                    "category": r["category"],
                    "count": int(r["count"]),
                    "available_units": int(r["available_units"]),
                }
                for r in cat_rows
            ],
        }
    finally:
        conn.close()


def list_items(
    db_path: str | None = None,
    search: str | None = None,
    category: str | None = None,
    availability: str | None = None,
) -> list[dict[str, Any]]:
    """List lab hardware items with optional search, category, and availability filters."""
    path = get_db_path(db_path)
    conn = _connect(path)
    try:
        clauses: list[str] = []
        params: list[Any] = []

        if search and search.strip():
            term = f"%{search.strip()}%"
            clauses.append(
                "(i.name LIKE ? OR i.code LIKE ? OR i.category LIKE ? OR i.location LIKE ?)"
            )
            params.extend([term, term, term, term])

        if category and category.strip() and category.strip().lower() != "all":
            clauses.append("i.category = ?")
            params.append(category.strip())

        if availability and availability.strip().lower() in ("available", "tersedia"):
            clauses.append("i.available_stock > 0")
        elif availability and availability.strip().lower() in ("empty", "habis"):
            clauses.append("i.available_stock = 0")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT
                i.*,
                COALESCE(SUM(CASE WHEN l.status = 'Dipinjam' THEN 1 ELSE 0 END), 0) AS active_loan_count
            FROM items i
            LEFT JOIN loans l ON l.item_id = i.id
            {where_sql}
            GROUP BY i.id
            ORDER BY i.id ASC;
        """
        rows = conn.execute(query, params).fetchall()
        return [_serialize_item(row, row["active_loan_count"]) for row in rows]
    finally:
        conn.close()


def get_item(item_id: int, db_path: str | None = None) -> dict[str, Any]:
    """Fetch a single hardware item along with its loan history."""
    path = get_db_path(db_path)
    conn = _connect(path)
    try:
        row = conn.execute(
            """
            SELECT
                i.*,
                COALESCE(SUM(CASE WHEN l.status = 'Dipinjam' THEN 1 ELSE 0 END), 0) AS active_loan_count
            FROM items i
            LEFT JOIN loans l ON l.item_id = i.id
            WHERE i.id = ?
            GROUP BY i.id;
            """,
            (item_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Alat dengan ID {item_id} tidak ditemukan.")

        loan_rows = conn.execute(
            """
            SELECT
                l.*,
                i.code AS item_code,
                i.name AS item_name,
                i.category AS item_category
            FROM loans l
            JOIN items i ON i.id = l.item_id
            WHERE l.item_id = ?
            ORDER BY l.id DESC
            LIMIT 20;
            """,
            (item_id,),
        ).fetchall()
        item_data = _serialize_item(row, row["active_loan_count"])
        item_data["recent_loans"] = [_serialize_loan(r) for r in loan_rows]
        return item_data
    finally:
        conn.close()


def create_item(data: dict[str, Any], db_path: str | None = None) -> dict[str, Any]:
    """Create a new lab hardware item in inventory."""
    if not isinstance(data, dict):
        raise ValidationError("Body request wajib berupa JSON object.")

    name = _require_non_empty_str(data.get("name"), "name", min_len=2, max_len=120)
    category = _optional_str(data.get("category"), "category", default="Lainnya", max_len=60) or "Lainnya"
    total_stock = _parse_int(data.get("total_stock"), "total_stock", min_val=0, max_val=1000)
    condition = _optional_str(data.get("condition"), "condition", default="Baik", max_len=40) or "Baik"
    if condition not in ALLOWED_CONDITIONS:
        raise ValidationError(
            f"Field 'condition' harus salah satu dari: {', '.join(ALLOWED_CONDITIONS)}.",
            {"field": "condition"},
        )
    location = (
        _optional_str(data.get("location"), "location", default="Rak Lab Jaringan", max_len=80)
        or "Rak Lab Jaringan"
    )
    description = _optional_str(data.get("description"), "description", default="", max_len=300)
    raw_code = _optional_str(data.get("code"), "code", default="", max_len=32).upper()
    if raw_code and not re.fullmatch(r"[A-Z0-9_-]{3,32}", raw_code):
        raise ValidationError(
            "Field 'code' hanya boleh berisi huruf, angka, tanda hubung (-), atau underscore (_) (3-32 karakter).",
            {"field": "code"},
        )

    path = get_db_path(db_path)
    with _write_transaction(path) as conn:
        code = raw_code or _generate_item_code(conn, category)
        existing = conn.execute(
            "SELECT id FROM items WHERE UPPER(code) = UPPER(?);", (code,)
        ).fetchone()
        if existing is not None:
            raise ConflictError(f"Kode alat '{code}' sudah terdaftar.", {"field": "code"})

        now = utc_now_iso()
        cursor = conn.execute(
            """
            INSERT INTO items (
                code, name, category, total_stock, available_stock,
                condition, location, description, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                code,
                name,
                category,
                total_stock,
                total_stock,
                condition,
                location,
                description,
                now,
                now,
            ),
        )
        new_id = int(cursor.lastrowid)
        row = conn.execute("SELECT * FROM items WHERE id = ?;", (new_id,)).fetchone()
        return _serialize_item(row, 0)


def update_item(item_id: int, data: dict[str, Any], db_path: str | None = None) -> dict[str, Any]:
    """Update an existing hardware item while preserving borrowed stock invariants."""
    if not isinstance(data, dict) or not data:
        raise ValidationError("Body request wajib berupa JSON object yang tidak kosong.")

    path = get_db_path(db_path)
    with _write_transaction(path) as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?;", (item_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Alat dengan ID {item_id} tidak ditemukan.")

        active_row = conn.execute(
            """
            SELECT
                COUNT(*) AS active_count,
                COALESCE(SUM(quantity), 0) AS borrowed_qty
            FROM loans
            WHERE item_id = ? AND status = ?;
            """,
            (item_id, LOAN_STATUS_BORROWED),
        ).fetchone()
        borrowed_qty = int(active_row["borrowed_qty"])
        active_count = int(active_row["active_count"])

        name = (
            _require_non_empty_str(data["name"], "name", min_len=2, max_len=120)
            if "name" in data
            else row["name"]
        )
        category = (
            _require_non_empty_str(data["category"], "category", min_len=2, max_len=60)
            if "category" in data
            else row["category"]
        )
        location = (
            _require_non_empty_str(data["location"], "location", min_len=2, max_len=80)
            if "location" in data
            else row["location"]
        )
        description = (
            _optional_str(data["description"], "description", default="", max_len=300)
            if "description" in data
            else row["description"]
        )

        if "condition" in data:
            condition = _require_non_empty_str(data["condition"], "condition", min_len=2, max_len=40)
            if condition not in ALLOWED_CONDITIONS:
                raise ValidationError(
                    f"Field 'condition' harus salah satu dari: {', '.join(ALLOWED_CONDITIONS)}.",
                    {"field": "condition"},
                )
        else:
            condition = row["condition"]

        if "code" in data:
            code = _require_non_empty_str(data["code"], "code", min_len=3, max_len=32).upper()
            if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
                raise ValidationError(
                    "Field 'code' hanya boleh berisi huruf, angka, '-', atau '_'.",
                    {"field": "code"},
                )
            dup = conn.execute(
                "SELECT id FROM items WHERE UPPER(code) = UPPER(?) AND id != ?;",
                (code, item_id),
            ).fetchone()
            if dup is not None:
                raise ConflictError(f"Kode alat '{code}' sudah digunakan alat lain.", {"field": "code"})
        else:
            code = row["code"]

        if "total_stock" in data:
            new_total = _parse_int(data["total_stock"], "total_stock", min_val=0, max_val=1000)
            if new_total < borrowed_qty:
                raise ConflictError(
                    f"Total stok baru ({new_total}) tidak boleh kurang dari jumlah yang sedang dipinjam ({borrowed_qty}).",
                    {"borrowed_stock": borrowed_qty},
                )
            new_available = new_total - borrowed_qty
        else:
            new_total = int(row["total_stock"])
            new_available = int(row["available_stock"])

        now = utc_now_iso()
        conn.execute(
            """
            UPDATE items
            SET code = ?, name = ?, category = ?, total_stock = ?, available_stock = ?,
                condition = ?, location = ?, description = ?, updated_at = ?
            WHERE id = ?;
            """,
            (
                code,
                name,
                category,
                new_total,
                new_available,
                condition,
                location,
                description,
                now,
                item_id,
            ),
        )
        updated = conn.execute("SELECT * FROM items WHERE id = ?;", (item_id,)).fetchone()
        return _serialize_item(updated, active_count)


def delete_item(item_id: int, db_path: str | None = None) -> dict[str, Any]:
    """Delete an item only if it has no active unreturned loans."""
    path = get_db_path(db_path)
    with _write_transaction(path) as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?;", (item_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Alat dengan ID {item_id} tidak ditemukan.")

        active_loans = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM loans WHERE item_id = ? AND status = ?;",
                (item_id, LOAN_STATUS_BORROWED),
            ).fetchone()["c"]
        )
        if active_loans > 0:
            raise ConflictError(
                f"Alat '{row['name']}' masih memiliki {active_loans} transaksi peminjaman aktif. Selesaikan pengembalian terlebih dahulu sebelum menghapus alat.",
                {"active_loan_count": active_loans},
            )

        deleted_snapshot = _serialize_item(row, 0)
        conn.execute("DELETE FROM items WHERE id = ?;", (item_id,))
        return deleted_snapshot


def list_loans(
    db_path: str | None = None,
    status: str | None = None,
    search: str | None = None,
    item_id: int | None = None,
) -> list[dict[str, Any]]:
    """List borrowing transactions joined with hardware item metadata."""
    path = get_db_path(db_path)
    conn = _connect(path)
    try:
        clauses: list[str] = []
        params: list[Any] = []

        if status and status.strip() and status.strip().lower() != "all":
            normalized = status.strip().lower()
            if normalized in ("dipinjam", "active", "borrowed"):
                clauses.append("l.status = ?")
                params.append(LOAN_STATUS_BORROWED)
            elif normalized in ("dikembalikan", "returned"):
                clauses.append("l.status = ?")
                params.append(LOAN_STATUS_RETURNED)
            else:
                raise ValidationError(
                    "Parameter 'status' harus berupa 'Dipinjam' atau 'Dikembalikan'.",
                    {"field": "status"},
                )

        if item_id is not None:
            clauses.append("l.item_id = ?")
            params.append(item_id)

        if search and search.strip():
            term = f"%{search.strip()}%"
            clauses.append(
                "(l.borrower_name LIKE ? OR l.borrower_nim LIKE ? OR l.lab_class LIKE ? OR i.name LIKE ? OR i.code LIKE ?)"
            )
            params.extend([term, term, term, term, term])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT
                l.*,
                i.code AS item_code,
                i.name AS item_name,
                i.category AS item_category
            FROM loans l
            JOIN items i ON i.id = l.item_id
            {where_sql}
            ORDER BY
                CASE WHEN l.status = 'Dipinjam' THEN 0 ELSE 1 END ASC,
                l.id DESC;
        """
        rows = conn.execute(query, params).fetchall()
        return [_serialize_loan(r) for r in rows]
    finally:
        conn.close()


def get_loan(loan_id: int, db_path: str | None = None) -> dict[str, Any]:
    """Fetch a single borrowing transaction by ID."""
    path = get_db_path(db_path)
    conn = _connect(path)
    try:
        row = conn.execute(
            """
            SELECT
                l.*,
                i.code AS item_code,
                i.name AS item_name,
                i.category AS item_category
            FROM loans l
            JOIN items i ON i.id = l.item_id
            WHERE l.id = ?;
            """,
            (loan_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Transaksi peminjaman dengan ID {loan_id} tidak ditemukan.")
        return _serialize_loan(row)
    finally:
        conn.close()


def borrow_item(data: dict[str, Any], db_path: str | None = None) -> dict[str, Any]:
    """Borrow networking lab hardware and atomically decrement active available stock."""
    if not isinstance(data, dict):
        raise ValidationError("Body request wajib berupa JSON object.")

    item_id = _parse_int(data.get("item_id"), "item_id", min_val=1, max_val=10_000_000)
    borrower_name = _require_non_empty_str(
        data.get("borrower_name"), "borrower_name", min_len=2, max_len=100
    )
    borrower_nim = _require_non_empty_str(
        data.get("borrower_nim"), "borrower_nim", min_len=5, max_len=24
    )
    if not re.fullmatch(r"[A-Za-z0-9.-]{5,24}", borrower_nim):
        raise ValidationError(
            "Field 'borrower_nim' hanya boleh berisi huruf/angka/titik/tanda hubung (5-24 karakter).",
            {"field": "borrower_nim"},
        )
    quantity = _parse_int(data.get("quantity", 1), "quantity", min_val=1, max_val=100)
    lab_class = _optional_str(data.get("lab_class"), "lab_class", default="", max_len=80)
    notes = _optional_str(data.get("notes"), "notes", default="", max_len=300)

    path = get_db_path(db_path)
    with _write_transaction(path) as conn:
        item_row = conn.execute("SELECT * FROM items WHERE id = ?;", (item_id,)).fetchone()
        if item_row is None:
            raise NotFoundError(f"Alat dengan ID {item_id} tidak ditemukan.")

        available = int(item_row["available_stock"])
        if available < quantity:
            raise ConflictError(
                f"Stok '{item_row['name']}' tidak mencukupi. Tersedia: {available}, diminta: {quantity}.",
                {"available_stock": available, "requested_quantity": quantity},
            )

        now = utc_now_iso()
        new_available = available - quantity
        conn.execute(
            "UPDATE items SET available_stock = ?, updated_at = ? WHERE id = ?;",
            (new_available, now, item_id),
        )
        cursor = conn.execute(
            """
            INSERT INTO loans (
                item_id, borrower_name, borrower_nim, lab_class,
                quantity, status, notes, return_condition, borrowed_at, returned_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, NULL);
            """,
            (
                item_id,
                borrower_name,
                borrower_nim,
                lab_class,
                quantity,
                LOAN_STATUS_BORROWED,
                notes,
                now,
            ),
        )
        loan_id = int(cursor.lastrowid)
        loan_row = conn.execute(
            """
            SELECT
                l.*,
                i.code AS item_code,
                i.name AS item_name,
                i.category AS item_category
            FROM loans l
            JOIN items i ON i.id = l.item_id
            WHERE l.id = ?;
            """,
            (loan_id,),
        ).fetchone()
        updated_item = conn.execute("SELECT * FROM items WHERE id = ?;", (item_id,)).fetchone()
        active_count = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM loans WHERE item_id = ? AND status = ?;",
                (item_id, LOAN_STATUS_BORROWED),
            ).fetchone()["c"]
        )
        return {
            "loan": _serialize_loan(loan_row),
            "item": _serialize_item(updated_item, active_count),
        }


def return_item(
    loan_id: int, data: dict[str, Any] | None = None, db_path: str | None = None
) -> dict[str, Any]:
    """Return a borrowed hardware loan and atomically restore active item stock."""
    payload = data if isinstance(data, dict) else {}
    return_condition = (
        _optional_str(payload.get("return_condition"), "return_condition", default="Baik", max_len=40)
        or "Baik"
    )
    if return_condition not in ALLOWED_CONDITIONS:
        raise ValidationError(
            f"Field 'return_condition' harus salah satu dari: {', '.join(ALLOWED_CONDITIONS)}.",
            {"field": "return_condition"},
        )
    extra_notes = _optional_str(payload.get("notes"), "notes", default="", max_len=300)

    path = get_db_path(db_path)
    with _write_transaction(path) as conn:
        loan_row = conn.execute("SELECT * FROM loans WHERE id = ?;", (loan_id,)).fetchone()
        if loan_row is None:
            raise NotFoundError(f"Transaksi peminjaman dengan ID {loan_id} tidak ditemukan.")

        if loan_row["status"] == LOAN_STATUS_RETURNED:
            raise ConflictError(
                f"Transaksi peminjaman ID {loan_id} sudah dikembalikan sebelumnya pada {loan_row['returned_at']}.",
                {"returned_at": loan_row["returned_at"]},
            )

        item_id = int(loan_row["item_id"])
        quantity = int(loan_row["quantity"])
        item_row = conn.execute("SELECT * FROM items WHERE id = ?;", (item_id,)).fetchone()
        if item_row is None:
            raise NotFoundError(f"Alat terkait (ID {item_id}) tidak ditemukan.")

        now = utc_now_iso()
        restored_stock = min(
            int(item_row["total_stock"]), int(item_row["available_stock"]) + quantity
        )
        merged_notes = loan_row["notes"]
        if extra_notes:
            merged_notes = (
                f"{merged_notes} | Catatan Kembali: {extra_notes}"
                if merged_notes
                else f"Catatan Kembali: {extra_notes}"
            )

        conn.execute(
            """
            UPDATE loans
            SET status = ?, return_condition = ?, notes = ?, returned_at = ?
            WHERE id = ?;
            """,
            (LOAN_STATUS_RETURNED, return_condition, merged_notes, now, loan_id),
        )
        conn.execute(
            "UPDATE items SET available_stock = ?, updated_at = ? WHERE id = ?;",
            (restored_stock, now, item_id),
        )

        updated_loan = conn.execute(
            """
            SELECT
                l.*,
                i.code AS item_code,
                i.name AS item_name,
                i.category AS item_category
            FROM loans l
            JOIN items i ON i.id = l.item_id
            WHERE l.id = ?;
            """,
            (loan_id,),
        ).fetchone()
        updated_item = conn.execute("SELECT * FROM items WHERE id = ?;", (item_id,)).fetchone()
        active_count = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM loans WHERE item_id = ? AND status = ?;",
                (item_id, LOAN_STATUS_BORROWED),
            ).fetchone()["c"]
        )
        return {
            "loan": _serialize_loan(updated_loan),
            "item": _serialize_item(updated_item, active_count),
        }


def delete_loan(loan_id: int, db_path: str | None = None) -> dict[str, Any]:
    """Delete a completed (returned) loan log entry."""
    path = get_db_path(db_path)
    with _write_transaction(path) as conn:
        row = conn.execute(
            """
            SELECT
                l.*,
                i.code AS item_code,
                i.name AS item_name,
                i.category AS item_category
            FROM loans l
            JOIN items i ON i.id = l.item_id
            WHERE l.id = ?;
            """,
            (loan_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Transaksi peminjaman dengan ID {loan_id} tidak ditemukan.")

        if row["status"] == LOAN_STATUS_BORROWED:
            raise ConflictError(
                "Transaksi yang masih berstatus 'Dipinjam' tidak dapat dihapus langsung. Lakukan pengembalian alat terlebih dahulu agar stok pulih.",
                {"status": row["status"]},
            )

        deleted = _serialize_loan(row)
        conn.execute("DELETE FROM loans WHERE id = ?;", (loan_id,))
        return deleted
