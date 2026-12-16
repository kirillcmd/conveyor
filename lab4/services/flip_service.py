import os
import time
import uuid

import requests
from flask import Flask, jsonify, request

from services.common import (
    ServiceFailure, as_dict, init_database, iso_now, json_body, open_database,
    page_args, page_result, publish_event, register_error_handlers,
)


SCHEMA = """
CREATE TABLE IF NOT EXISTS flips (
    id TEXT PRIMARY KEY, parcelId TEXT NOT NULL, angle INTEGER NOT NULL,
    status TEXT NOT NULL, durationMs INTEGER NOT NULL, createdAt TEXT NOT NULL,
    eventId TEXT UNIQUE NOT NULL
);
"""


def create_app(database=None):
    db_path = database or os.getenv("FLIP_DB", "/data/flip.sqlite")
    init_database(db_path, SCHEMA)
    application = Flask(__name__)
    register_error_handlers(application)

    @application.get("/health")
    def health():
        return {"status": "ok"}

    @application.get("/internal/v1/manipulator/status")
    @application.get("/api/v1/manipulator")
    def manipulator_status():
        return {"state": "IDLE", "queueLength": 0}

    @application.get("/api/v1/flips")
    def list_flips():
        page, size = page_args()
        connection = open_database(db_path)
        try:
            total = connection.execute("SELECT COUNT(*) FROM flips").fetchone()[0]
            rows = connection.execute(
                "SELECT id, parcelId, angle, status, durationMs, createdAt "
                "FROM flips ORDER BY createdAt DESC LIMIT ? OFFSET ?",
                (size, page * size),
            ).fetchall()
            return jsonify(page_result([as_dict(row) for row in rows], page, size, total))
        finally:
            connection.close()

    return application


def process_command(event, db_path=None):
    db_path = db_path or os.getenv("FLIP_DB", "/data/flip.sqlite")
    init_database(db_path, SCHEMA)
    payload = event["payload"]
    parcel_id, angle = payload.get("parcelId"), payload.get("angle")
    if not parcel_id or angle not in (90, 180):
        publish_event("flip.failed", event["correlationId"], {
            "parcelId": parcel_id, "reason": "Некорректная команда", "eventId": event["eventId"],
        })
        return
    failed = os.getenv("FLIP_FAIL", "false").lower() == "true"
    record = {
        "id": str(uuid.uuid4()), "parcelId": parcel_id, "angle": angle,
        "status": "FAILED" if failed else "COMPLETED",
        "durationMs": 1800, "createdAt": iso_now(), "eventId": event["eventId"],
    }
    connection = open_database(db_path)
    try:
        connection.execute(
            "INSERT OR IGNORE INTO flips VALUES (?, ?, ?, ?, ?, ?, ?)",
            (record["id"], parcel_id, angle, record["status"], record["durationMs"],
             record["createdAt"], record["eventId"]),
        )
        connection.commit()
    finally:
        connection.close()
    publish_event(
        "flip.failed" if failed else "flip.completed",
        event["correlationId"],
        {"parcelId": parcel_id, "angle": angle, "durationMs": 1800,
         "eventId": event["eventId"], **({"reason": "Манипулятор в состоянии FAULT"} if failed else {})},
    )


def run_worker():
    broker = os.getenv("BROKER_URL", "http://localhost:8085")
    while True:
        try:
            response = requests.get(f"{broker}/events/next", params={"consumer": "flip-service"}, timeout=3)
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
