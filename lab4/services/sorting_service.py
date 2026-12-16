import os
import time
import uuid

import requests
from flask import Flask, jsonify, request

from services.common import (
    ServiceFailure, as_dict, idempotency_key, init_database, json_body,
    open_database, page_args, page_result, publish_event, register_error_handlers,
)


SCHEMA = """
CREATE TABLE IF NOT EXISTS bins (
    id TEXT PRIMARY KEY, code TEXT UNIQUE NOT NULL, city TEXT NOT NULL,
    capacity INTEGER NOT NULL, occupied INTEGER NOT NULL, enabled INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS reservations (
    id TEXT PRIMARY KEY, parcelId TEXT NOT NULL, binCode TEXT NOT NULL,
    status TEXT NOT NULL, idemKey TEXT UNIQUE NOT NULL
);
"""


def create_app(database=None):
    db_path = database or os.getenv("SORTING_DB", "/data/sorting.sqlite")
    init_database(db_path, SCHEMA)
    connection = open_database(db_path)
    try:
        if connection.execute("SELECT COUNT(*) FROM bins").fetchone()[0] == 0:
            connection.executemany(
                "INSERT INTO bins VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (str(uuid.uuid4()), "ROSTOV-01", "Ростов-на-Дону", 50, 0, 1),
                    (str(uuid.uuid4()), "MOSCOW-01", "Москва", 50, 0, 1),
                ],
            )
            connection.commit()
    finally:
        connection.close()

    application = Flask(__name__)
    register_error_handlers(application)

    @application.get("/health")
    def health():
        return {"status": "ok"}

    @application.post("/internal/v1/reservations")
    def create_reservation():
        idem = idempotency_key(request.headers.get("Idempotency-Key"))
        body = json_body()
        parcel_id, qr_code = body.get("parcelId"), body.get("qrCode")
        if not parcel_id or not isinstance(qr_code, str) or not qr_code:
            raise ServiceFailure(400, "Некорректный запрос", "Требуются parcelId и qrCode")
        city = "Москва" if qr_code.endswith("0") else "Ростов-на-Дону"
        connection = open_database(db_path)
        try:
            existing = connection.execute("SELECT * FROM reservations WHERE idemKey = ?", (idem,)).fetchone()
            if existing:
                result = as_dict(existing)
                result.pop("idemKey")
                return jsonify(result), 201
            connection.execute("BEGIN IMMEDIATE")
            bin_row = connection.execute(
                "SELECT * FROM bins WHERE city = ? AND enabled = 1 AND occupied < capacity LIMIT 1",
                (city,),
            ).fetchone()
            if bin_row is None:
                connection.rollback()
                raise ServiceFailure(409, "Конфликт состояния", "Нет доступной ячейки для маршрута")
            reservation = {
                "id": str(uuid.uuid4()), "parcelId": parcel_id,
                "binCode": bin_row["code"], "status": "ACTIVE", "idemKey": idem,
            }
            connection.execute(
                "INSERT INTO reservations VALUES (?, ?, ?, ?, ?)",
                (reservation["id"], parcel_id, bin_row["code"], "ACTIVE", idem),
            )
            connection.execute("UPDATE bins SET occupied = occupied + 1 WHERE id = ?", (bin_row["id"],))
            connection.commit()
            return jsonify({key: value for key, value in reservation.items() if key != "idemKey"}), 201
        finally:
            connection.close()

    @application.delete("/internal/v1/reservations/<reservation_id>")
    def cancel_reservation(reservation_id):
        connection = open_database(db_path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            reservation = connection.execute(
                "SELECT * FROM reservations WHERE id = ?", (reservation_id,)
            ).fetchone()
            if reservation and reservation["status"] == "ACTIVE":
                connection.execute(
                    "UPDATE reservations SET status = 'CANCELLED' WHERE id = ?", (reservation_id,)
                )
                connection.execute(
                    "UPDATE bins SET occupied = occupied - 1 WHERE code = ? AND occupied > 0",
                    (reservation["binCode"],),
                )
            connection.commit()
            return "", 204
        finally:
            connection.close()

    @application.get("/api/v1/bins")
    def list_bins():
        page, size = page_args()
        connection = open_database(db_path)
        try:
            total = connection.execute("SELECT COUNT(*) FROM bins").fetchone()[0]
            rows = connection.execute(
                "SELECT id, code, city, capacity, occupied, enabled FROM bins "
                "ORDER BY code LIMIT ? OFFSET ?",
                (size, page * size),
            ).fetchall()
            items = [as_dict(row) for row in rows]
            for item in items:
                item["enabled"] = bool(item["enabled"])
            return jsonify(page_result(items, page, size, total))
        finally:
            connection.close()

    @application.patch("/api/v1/bins/<bin_id>")
    def update_bin(bin_id):
        body = json_body()
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise ServiceFailure(400, "Некорректный запрос", "Поле enabled должно быть логическим")
        connection = open_database(db_path)
        try:
            cursor = connection.execute("UPDATE bins SET enabled = ? WHERE id = ?", (int(enabled), bin_id))
            connection.commit()
            if cursor.rowcount == 0:
                raise ServiceFailure(404, "Объект не найден", "Ячейка не найдена")
            row = connection.execute(
                "SELECT id, code, city, capacity, occupied, enabled FROM bins WHERE id = ?", (bin_id,)
            ).fetchone()
            result = as_dict(row)
            result["enabled"] = bool(result["enabled"])
            return jsonify(result)
        finally:
            connection.close()

    return application


def process_command(event, db_path=None):
    payload = event["payload"]
    failed = payload.get("simulateFailure") is True
    db_path = db_path or os.getenv("SORTING_DB", "/data/sorting.sqlite")
    init_database(db_path, SCHEMA)
    connection = open_database(db_path)
    try:
        reservation = connection.execute(
            "SELECT * FROM reservations WHERE id = ?", (payload.get("reservationId"),)
        ).fetchone()
        if reservation is None:
            failed = True
            reason = "Резерв не найден"
        elif reservation["status"] == "CONFIRMED":
            failed = False
            reason = ""
        elif reservation["status"] != "ACTIVE":
            failed = True
            reason = "Резерв уже отменён"
        else:
            reason = "Имитация отказа сброса"
            if not failed:
                connection.execute(
                    "UPDATE reservations SET status = 'CONFIRMED' WHERE id = ?",
                    (reservation["id"],),
                )
                connection.commit()
    finally:
        connection.close()
    publish_event(
        "sort.failed" if failed else "sort.completed",
        event["correlationId"],
        {"parcelId": payload.get("parcelId"), "reservationId": payload.get("reservationId"),
         "binCode": payload.get("binCode"), "eventId": event["eventId"],
         **({"reason": reason} if failed else {})},
    )


def run_worker():
    broker = os.getenv("BROKER_URL", "http://localhost:8085")
    while True:
        try:
            response = requests.get(f"{broker}/events/next", params={"consumer": "sorting-service"}, timeout=3)
            if response.status_code == 200:
                process_command(response.json()["event"])
            else:
                time.sleep(0.2)
        except requests.RequestException:
            time.sleep(1)


if __name__ == "__main__":
    import threading

    threading.Thread(target=run_worker, daemon=True).start()
    create_app().run(host="0.0.0.0", port=8080)
