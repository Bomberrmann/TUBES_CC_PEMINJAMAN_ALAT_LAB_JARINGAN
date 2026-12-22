"""Flask REST API for Topik 8: Peminjaman Alat Praktikum Jaringan.

Endpoints (available both directly and under `/api/...` for Nginx flexibility):
- GET    /health            Health check & Container ID (Nginx / Jenkins Stage 4 / k6)
- GET    /info              Dashboard summary stats & Container ID
- GET    /items             List lab hardware items (filters: search, category, availability)
- GET    /items/<id>        Get item detail + recent loan history
- POST   /items             Create new lab hardware item
- PUT    /items/<id>        Update lab hardware item & stock
- PATCH  /items/<id>        Partial update of lab hardware item
- DELETE /items/<id>        Delete lab hardware item (if no active loans)
- GET    /loans             List borrowing transactions (filters: status, search, item_id)
- GET    /loans/<id>        Get single loan transaction
- POST   /borrow            Borrow lab hardware (decrements available_stock)
- PUT    /return/<id>       Return borrowed hardware (restores available_stock)
- PATCH  /return/<id>       Return borrowed hardware (alias)
- DELETE /loans/<id>        Delete a returned loan history record
"""

from __future__ import annotations

import os
import socket
from typing import Any

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import BadRequest, HTTPException

import database as db

CONTAINER_ID = socket.gethostname()
SERVICE_NAME = "netlab-hardware-lending-api"
TEAM_MEMBERS = [
    {"name": "Muhammad Nabil Nafis Savero", "nim": "101012300147"},
    {"name": "Muhammad Fizhuka Ihza", "nim": "101012330399"},
    {"name": "Muhamad Risho Aulia Alghifari", "nim": "101012300085"},
]


def _envelope(payload: dict[str, Any], status_code: int = 200):
    body = {
        **payload,
        "container_id": CONTAINER_ID,
        "timestamp": db.utc_now_iso(),
    }
    return jsonify(body), status_code


def _read_json_body(required: bool = True) -> dict[str, Any]:
    if not request.data and not required:
        return {}
    try:
        data = request.get_json(force=False, silent=False)
    except BadRequest as exc:
        raise db.ValidationError("Format body request bukan JSON yang valid.") from exc
    if data is None:
        if required:
            raise db.ValidationError("Body JSON wajib dikirim dengan header Content-Type: application/json.")
        return {}
    if not isinstance(data, dict):
        raise db.ValidationError("Body JSON harus berupa object ({...}).")
    return data


def create_app(db_path: str | None = None, seed: bool = True, serve_frontend: bool | None = None) -> Flask:
    """Create and configure the Flask application."""
    flask_app = Flask(__name__)
    resolved_db = db.init_db(db_path=db_path, seed=seed)
    flask_app.config["DB_PATH"] = resolved_db

    if serve_frontend is None:
        serve_frontend = os.getenv("SERVE_FRONTEND", "false").lower() in ("1", "true", "yes")
    frontend_dir = os.path.abspath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend")
    )

    @flask_app.after_request
    def attach_headers(response):
        response.headers["X-Handled-By"] = CONTAINER_ID
        response.headers["X-Container-Id"] = CONTAINER_ID
        response.headers["X-Backend-Container"] = CONTAINER_ID
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        response.headers["Access-Control-Expose-Headers"] = (
            "X-Handled-By, X-Container-Id, X-Backend-Container"
        )
        return response

    @flask_app.errorhandler(db.AppError)
    def handle_app_error(err: db.AppError):
        return _envelope(
            {
                "status": "error",
                "error_code": err.error_code,
                "message": err.message,
                "details": err.details,
            },
            err.status_code,
        )

    @flask_app.errorhandler(HTTPException)
    def handle_http_error(err: HTTPException):
        code = err.code or 500
        return _envelope(
            {
                "status": "error",
                "error_code": err.name.upper().replace(" ", "_"),
                "message": err.description,
            },
            code,
        )

    @flask_app.errorhandler(Exception)
    def handle_unexpected_error(err: Exception):
        flask_app.logger.exception("Unhandled backend error: %s", err)
        return _envelope(
            {
                "status": "error",
                "error_code": "INTERNAL_SERVER_ERROR",
                "message": "Terjadi kesalahan internal pada server.",
            },
            500,
        )

    def current_db() -> str:
        return flask_app.config["DB_PATH"]

    # ------------------------------------------------------------------
    # Root & Health Endpoints
    # ------------------------------------------------------------------
    @flask_app.get("/")
    def root():
        if serve_frontend and os.path.isfile(os.path.join(frontend_dir, "index.html")):
            return send_from_directory(frontend_dir, "index.html")
        return _envelope(
            {
                "status": "online",
                "service": SERVICE_NAME,
                "topic": "8 - Peminjaman Alat Praktikum Jaringan",
                "team": TEAM_MEMBERS,
                "endpoints": [
                    "GET /health",
                    "GET /info",
                    "GET /items",
                    "POST /items",
                    "PUT /items/<id>",
                    "DELETE /items/<id>",
                    "GET /loans",
                    "POST /borrow",
                    "PUT /return/<id>",
                    "DELETE /loans/<id>",
                ],
            },
            200,
        )

    if serve_frontend:
        @flask_app.get("/styles.css")
        def serve_css():
            return send_from_directory(frontend_dir, "styles.css")

        @flask_app.get("/app.js")
        def serve_js():
            return send_from_directory(frontend_dir, "app.js")

        @flask_app.get("/assets/<path:filename>")
        def serve_assets(filename: str):
            return send_from_directory(os.path.join(frontend_dir, "assets"), filename)

    @flask_app.route("/health", methods=["GET"])
    @flask_app.route("/api/health", methods=["GET"])
    def health():
        try:
            db_info = db.check_db_health(current_db())
            return _envelope(
                {
                    "status": "healthy",
                    "service": SERVICE_NAME,
                    "hostname": CONTAINER_ID,
                    **db_info,
                },
                200,
            )
        except Exception as exc:
            return _envelope(
                {
                    "status": "unhealthy",
                    "service": SERVICE_NAME,
                    "hostname": CONTAINER_ID,
                    "error": str(exc),
                },
                503,
            )

    @flask_app.route("/info", methods=["GET"])
    @flask_app.route("/api/info", methods=["GET"])
    def info():
        summary = db.get_summary(current_db())
        return _envelope(
            {
                "status": "ok",
                "service": SERVICE_NAME,
                "topic": "8 - Peminjaman Alat Praktikum Jaringan",
                "allowed_categories": list(db.ALLOWED_CATEGORIES),
                "allowed_conditions": list(db.ALLOWED_CONDITIONS),
                "team": TEAM_MEMBERS,
                "summary": summary,
            },
            200,
        )

    # ------------------------------------------------------------------
    # Entity 1: Items (Alat Praktikum Jaringan) CRUD
    # ------------------------------------------------------------------
    @flask_app.route("/items", methods=["GET"])
    @flask_app.route("/api/items", methods=["GET"])
    def get_items():
        search = request.args.get("search")
        category = request.args.get("category")
        availability = request.args.get("availability")
        items = db.list_items(
            db_path=current_db(),
            search=search,
            category=category,
            availability=availability,
        )
        return _envelope(
            {
                "status": "ok",
                "count": len(items),
                "data": items,
            },
            200,
        )

    @flask_app.route("/items/<int:item_id>", methods=["GET"])
    @flask_app.route("/api/items/<int:item_id>", methods=["GET"])
    def get_item_detail(item_id: int):
        item = db.get_item(item_id, db_path=current_db())
        return _envelope({"status": "ok", "data": item}, 200)

    @flask_app.route("/items", methods=["POST"])
    @flask_app.route("/api/items", methods=["POST"])
    def post_item():
        payload = _read_json_body(required=True)
        created = db.create_item(payload, db_path=current_db())
        return _envelope(
            {
                "status": "created",
                "message": f"Alat '{created['name']}' berhasil ditambahkan ke inventaris.",
                "data": created,
            },
            201,
        )

    @flask_app.route("/items/<int:item_id>", methods=["PUT", "PATCH"])
    @flask_app.route("/api/items/<int:item_id>", methods=["PUT", "PATCH"])
    def put_item(item_id: int):
        payload = _read_json_body(required=True)
        updated = db.update_item(item_id, payload, db_path=current_db())
        return _envelope(
            {
                "status": "ok",
                "message": f"Data alat '{updated['name']}' berhasil diperbarui.",
                "data": updated,
            },
            200,
        )

    @flask_app.route("/items/<int:item_id>", methods=["DELETE"])
    @flask_app.route("/api/items/<int:item_id>", methods=["DELETE"])
    def remove_item(item_id: int):
        deleted = db.delete_item(item_id, db_path=current_db())
        return _envelope(
            {
                "status": "ok",
                "message": f"Alat '{deleted['name']}' berhasil dihapus dari inventaris.",
                "data": deleted,
            },
            200,
        )

    # ------------------------------------------------------------------
    # Entity 2: Loans & Core Borrow/Return Workflow
    # ------------------------------------------------------------------
    @flask_app.route("/loans", methods=["GET"])
    @flask_app.route("/api/loans", methods=["GET"])
    def get_loans():
        status_filter = request.args.get("status")
        search = request.args.get("search")
        item_id_raw = request.args.get("item_id")
        item_id = None
        if item_id_raw is not None and item_id_raw.strip() != "":
            try:
                item_id = int(item_id_raw)
            except ValueError as exc:
                raise db.ValidationError("Parameter 'item_id' harus berupa bilangan bulat.") from exc
        loans = db.list_loans(
            db_path=current_db(),
            status=status_filter,
            search=search,
            item_id=item_id,
        )
        return _envelope(
            {
                "status": "ok",
                "count": len(loans),
                "data": loans,
            },
            200,
        )

    @flask_app.route("/loans/<int:loan_id>", methods=["GET"])
    @flask_app.route("/api/loans/<int:loan_id>", methods=["GET"])
    def get_loan_detail(loan_id: int):
        loan = db.get_loan(loan_id, db_path=current_db())
        return _envelope({"status": "ok", "data": loan}, 200)

    @flask_app.route("/borrow", methods=["POST"])
    @flask_app.route("/api/borrow", methods=["POST"])
    def post_borrow():
        payload = _read_json_body(required=True)
        result = db.borrow_item(payload, db_path=current_db())
        loan = result["loan"]
        return _envelope(
            {
                "status": "created",
                "message": (
                    f"Peminjaman {loan['quantity']}x {loan['item_name']} oleh "
                    f"{loan['borrower_name']} ({loan['borrower_nim']}) berhasil dicatat."
                ),
                "data": loan,
                "updated_item": result["item"],
            },
            201,
        )

    @flask_app.route("/return/<int:loan_id>", methods=["PUT", "PATCH"])
    @flask_app.route("/api/return/<int:loan_id>", methods=["PUT", "PATCH"])
    def put_return(loan_id: int):
        payload = _read_json_body(required=False)
        result = db.return_item(loan_id, payload, db_path=current_db())
        loan = result["loan"]
        return _envelope(
            {
                "status": "ok",
                "message": (
                    f"Pengembalian {loan['quantity']}x {loan['item_name']} berhasil diproses. "
                    f"Stok tersedia sekarang: {result['item']['available_stock']}."
                ),
                "data": loan,
                "updated_item": result["item"],
            },
            200,
        )

    @flask_app.route("/loans/<int:loan_id>", methods=["DELETE"])
    @flask_app.route("/api/loans/<int:loan_id>", methods=["DELETE"])
    def remove_loan(loan_id: int):
        deleted = db.delete_loan(loan_id, db_path=current_db())
        return _envelope(
            {
                "status": "ok",
                "message": f"Riwayat peminjaman ID #{loan_id} berhasil dihapus.",
                "data": deleted,
            },
            200,
        )

    return flask_app


app = create_app()

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    dev_app = create_app(serve_frontend=True)
    dev_app.run(host="0.0.0.0", port=port, debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
