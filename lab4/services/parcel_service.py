import os
import uuid

from flask import Flask, jsonify, request

from services.common import (
    ServiceFailure, as_dict, idempotency_key, init_database, iso_now,
    json_body, json_value, open_database, page_args, page_result,
    publish_event, register_error_handlers, service_request, wait_for_event,
)


SCHEMA = """
CREATE TABLE IF NOT EXISTS parcels (
    id TEXT PRIMARY KEY, idemKey TEXT UNIQUE NOT NULL, status TEXT NOT NULL,
    weightKg REAL NOT NULL, sizeCm TEXT NOT NULL, qrCode TEXT, flips INTEGER NOT NULL,
    binCode TEXT, createdAt TEXT NOT NULL
);
"""


def set_parcel(db_path, parcel_id, *, status=None, qr_code=None, flips=None, bin_code=None):
    updates, values = [], []
    for column, value in (
        ("status", status), ("qrCode", qr_code), ("flips", flips), ("binCode", bin_code)
    ):
        if value is not None:
            updates.append(f"{column} = ?")
            values.append(value)
    if updates:
        connection = open_database(db_path)
        try:
            connection.execute(
                f"UPDATE parcels SET {', '.join(updates)} WHERE id = ?",
                (*values, parcel_id),
            )
            connection.commit()
        finally:
            connection.close()


def get_parcel(db_path, parcel_id):
    connection = open_database(db_path)
    try:
        row = connection.execute(
            "SELECT id, status, weightKg, qrCode, flips, binCode, createdAt "
            "FROM parcels WHERE id = ?",
            (parcel_id,),
        ).fetchone()
        return as_dict(row)
    finally:
        connection.close()


def run_saga(db_path, parcel_id, simulate_sort_failure=False):
    vision_url = os.getenv("VISION_URL", "http://vision-service:8080")
    flip_url = os.getenv("FLIP_URL", "http://flip-service:8080")
    sorting_url = os.getenv("SORTING_URL", "http://sorting-service:8080")
    base_headers = {"Content-Type": "application/json"}
    try:
        scan = None
        for attempt in range(1, 4):
            set_parcel(db_path, parcel_id, status="SCANNING")
            scan_key = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{parcel_id}:scan:{attempt}"))
            response = service_request(
                "POST", f"{vision_url}/internal/v1/scans",
                json_data={"parcelId": parcel_id, "attempt": attempt},
                headers={**base_headers, "Idempotency-Key": scan_key},
            )
            scan = response.json()
            if scan["found"]:
                break
            if attempt == 3:
                set_parcel(db_path, parcel_id, status="MANUAL")
                return

            set_parcel(db_path, parcel_id, status="FLIPPING")
            status_response = service_request(
                "GET", f"{flip_url}/internal/v1/manipulator/status", headers=base_headers,
            )
            if status_response.json().get("state") == "FAULT":
                set_parcel(db_path, parcel_id, status="MANUAL")
                return
            command = publish_event(
                "flip.requested", parcel_id,
                {"parcelId": parcel_id, "angle": 180 if attempt == 1 else 90},
            )
            outcome = wait_for_event(
                ("flip.completed", "flip.failed"), parcel_id,
                command_event_id=command["eventId"],
            )
            if outcome["eventType"] == "flip.failed":
                set_parcel(db_path, parcel_id, status="MANUAL")
                return
            current = get_parcel(db_path, parcel_id)
            set_parcel(db_path, parcel_id, flips=current["flips"] + 1)

        set_parcel(db_path, parcel_id, status="ROUTING", qr_code=scan["qrCode"])
        reserve_key = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{parcel_id}:reservation"))
        reservation_response = service_request(
            "POST", f"{sorting_url}/internal/v1/reservations",
            json_data={"parcelId": parcel_id, "qrCode": scan["qrCode"]},
            headers={**base_headers, "Idempotency-Key": reserve_key},
        )
        reservation = reservation_response.json()
        set_parcel(db_path, parcel_id, status="SORTING", bin_code=reservation["binCode"])
        command = publish_event(
            "sort.requested", parcel_id,
            {
                "parcelId": parcel_id,
                "reservationId": reservation["id"],
                "binCode": reservation["binCode"],
                "simulateFailure": simulate_sort_failure,
            },
        )
        outcome = wait_for_event(
            ("sort.completed", "sort.failed"), parcel_id,
            command_event_id=command["eventId"],
        )
        if outcome["eventType"] == "sort.failed":
            service_request(
                "DELETE",
                f"{sorting_url}/internal/v1/reservations/{reservation['id']}",
                headers=base_headers,
            )
            set_parcel(db_path, parcel_id, status="MANUAL")
            return
        set_parcel(db_path, parcel_id, status="SORTED")
    except ServiceFailure as error:
        set_parcel(db_path, parcel_id, status="MANUAL")
        if error.status >= 500:
            from services.common import logger
            logger.error("Saga for parcel %s stopped: %s", parcel_id, error.detail)


def create_app(database=None):
    db_path = database or os.getenv("PARCEL_DB", "/data/parcel.sqlite")
    init_database(db_path, SCHEMA)
    application = Flask(__name__)
    register_error_handlers(application)

    @application.get("/health")
    def health():
        return {"status": "ok"}

    @application.post("/api/v1/parcels")
    def register_parcel():
        idem = idempotency_key(request.headers.get("Idempotency-Key"))
        body = json_body()
        weight = body.get("weightKg")
        size = body.get("sizeCm")
        if not isinstance(weight, (int, float)) or isinstance(weight, bool) or weight <= 0:
            raise ServiceFailure(400, "Некорректный запрос", "weightKg должен быть положительным числом")
        if not isinstance(size, dict) or any(
            not isinstance(size.get(key), int) or size[key] <= 0
            for key in ("length", "width", "height")
        ):
            raise ServiceFailure(400, "Некорректный запрос", "sizeCm должен содержать положительные length, width и height")

        connection = open_database(db_path)
        try:
            existing = connection.execute("SELECT id FROM parcels WHERE idemKey = ?", (idem,)).fetchone()
            if existing:
                return jsonify(get_parcel(db_path, existing["id"])), 202
            parcel_id = str(uuid.uuid4())
            connection.execute(
                "INSERT INTO parcels VALUES (?, ?, 'REGISTERED', ?, ?, NULL, 0, NULL, ?)",
                (parcel_id, idem, weight, json_value(size), iso_now()),
            )
            connection.commit()
        finally:
            connection.close()

        run_saga(db_path, parcel_id, request.headers.get("X-Demo-Fail-Sort") == "true")
        return jsonify(get_parcel(db_path, parcel_id)), 202

    @application.get("/api/v1/parcels")
    def list_parcels():
        page, size = page_args()
        status = request.args.get("status")
        connection = open_database(db_path)
        try:
            where, params = (" WHERE status = ?", (status,)) if status else ("", ())
            total = connection.execute(f"SELECT COUNT(*) FROM parcels{where}", params).fetchone()[0]
            rows = connection.execute(
                f"SELECT id, status, weightKg, qrCode, flips, binCode, createdAt "
                f"FROM parcels{where} ORDER BY createdAt DESC LIMIT ? OFFSET ?",
                (*params, size, page * size),
            ).fetchall()
            return jsonify(page_result([as_dict(row) for row in rows], page, size, total))
        finally:
            connection.close()

    @application.get("/api/v1/parcels/<parcel_id>")
    def parcel_details(parcel_id):
        parcel = get_parcel(db_path, parcel_id)
        if parcel is None:
            raise ServiceFailure(404, "Объект не найден", "Посылка не найдена")
        return jsonify(parcel)

    return application


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=8080)
