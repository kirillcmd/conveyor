import os
import uuid

from flask import Flask, jsonify, request

from services.common import (
    ServiceFailure, as_dict, idempotency_key, init_database, iso_now,
    json_body, open_database, page_args, page_result, register_error_handlers,
)


SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
    id TEXT PRIMARY KEY, parcelId TEXT NOT NULL, attempt INTEGER NOT NULL,
    found INTEGER NOT NULL, qrCode TEXT, camera TEXT NOT NULL,
    confidence REAL NOT NULL, createdAt TEXT NOT NULL, idemKey TEXT UNIQUE NOT NULL
);
"""


def create_app(database=None):
    db_path = database or os.getenv("VISION_DB", "/data/vision.sqlite")
    init_database(db_path, SCHEMA)
    application = Flask(__name__)
    register_error_handlers(application)

    @application.get("/health")
    def health():
        return {"status": "ok"}

    @application.post("/internal/v1/scans")
    def create_scan():
        idem = idempotency_key(request.headers.get("Idempotency-Key"))
        body = json_body()
        parcel_id, attempt = body.get("parcelId"), body.get("attempt")
        if not parcel_id or not isinstance(attempt, int) or attempt < 1:
            raise ServiceFailure(400, "Некорректный запрос", "Требуются parcelId и положительный attempt")
        connection = open_database(db_path)
        try:
            existing = connection.execute("SELECT * FROM scans WHERE idemKey = ?", (idem,)).fetchone()
            if existing:
                result = as_dict(existing)
                result.pop("attempt")
                result.pop("idemKey")
                return jsonify(result), 201
            force_miss = os.getenv("VISION_ALWAYS_MISS", "false").lower() == "true"
            found = attempt > 1 and not force_miss
            scan = {
                "id": str(uuid.uuid4()), "parcelId": parcel_id, "attempt": attempt,
                "found": found, "qrCode": "PKG-482913" if found else None,
                "camera": "top" if found else "bottom", "confidence": 0.96 if found else 0.0,
                "createdAt": iso_now(), "idemKey": idem,
            }
            connection.execute(
                "INSERT INTO scans VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (scan["id"], parcel_id, attempt, int(found), scan["qrCode"], scan["camera"],
                 scan["confidence"], scan["createdAt"], idem),
            )
            connection.commit()
            scan.pop("idemKey")
            scan.pop("attempt")
            return jsonify(scan), 201
        finally:
            connection.close()

    @application.get("/api/v1/scans")
    def list_scans():
        page, size = page_args()
        parcel_id = request.args.get("parcelId")
        connection = open_database(db_path)
        try:
            where, params = (" WHERE parcelId = ?", (parcel_id,)) if parcel_id else ("", ())
            total = connection.execute(f"SELECT COUNT(*) FROM scans{where}", params).fetchone()[0]
            rows = connection.execute(
                f"SELECT id, parcelId, found, qrCode, camera, confidence, createdAt "
                f"FROM scans{where} ORDER BY createdAt DESC LIMIT ? OFFSET ?",
                (*params, size, page * size),
            ).fetchall()
            items = [as_dict(row) for row in rows]
            for item in items:
                item["found"] = bool(item["found"])
            return jsonify(page_result(items, page, size, total))
        finally:
            connection.close()

    return application


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=8080)
