import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

from services import broker, flip_service, gateway, parcel_service, sorting_service, vision_service
from services.common import init_database, open_database
from services.parcel_service import SCHEMA as PARCEL_SCHEMA


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_parcel_registration_is_idempotent_and_requires_key(self):
        app = parcel_service.create_app(self.root / "parcel.sqlite")
        client = app.test_client()
        body = {"weightKg": 2.4, "sizeCm": {"length": 40, "width": 30, "height": 20}}
        key = str(uuid.uuid4())
        with patch("services.parcel_service.run_saga"):
            first = client.post("/api/v1/parcels", json=body, headers={"Idempotency-Key": key})
            retry = client.post("/api/v1/parcels", json=body, headers={"Idempotency-Key": key})
        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.json["id"], retry.json["id"])
        self.assertEqual(client.get("/api/v1/parcels").json["total"], 1)

        invalid = client.post("/api/v1/parcels", json=body)
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.content_type, "application/problem+json")

    def test_vision_scan_reuses_result_for_same_idempotency_key(self):
        app = vision_service.create_app(self.root / "vision.sqlite")
        client = app.test_client()
        key = str(uuid.uuid4())
        headers = {"Idempotency-Key": key}
        body = {"parcelId": str(uuid.uuid4()), "attempt": 1}
        first = client.post("/internal/v1/scans", json=body, headers=headers)
        retry = client.post("/internal/v1/scans", json=body, headers=headers)
        self.assertEqual(first.status_code, 201)
        self.assertNotIn("attempt", first.json)
        self.assertEqual(first.json["id"], retry.json["id"])
        self.assertEqual(client.get("/api/v1/scans").json["total"], 1)

    def test_reservation_compensation_is_repeatable(self):
        app = sorting_service.create_app(self.root / "sorting.sqlite")
        client = app.test_client()
        key = str(uuid.uuid4())
        response = client.post(
            "/internal/v1/reservations",
            json={"parcelId": str(uuid.uuid4()), "qrCode": "PKG-482913"},
            headers={"Idempotency-Key": key},
        )
        retry = client.post(
            "/internal/v1/reservations",
            json={"parcelId": response.json["parcelId"], "qrCode": "PKG-482913"},
            headers={"Idempotency-Key": key},
        )
        self.assertEqual(response.json["id"], retry.json["id"])
        self.assertEqual(response.json["status"], "ACTIVE")
        bins = client.get("/api/v1/bins").json["items"]
        bin_id = next(row["id"] for row in bins if row["code"] == response.json["binCode"])
        self.assertEqual(next(row["occupied"] for row in bins if row["id"] == bin_id), 1)
        self.assertEqual(client.delete(f"/internal/v1/reservations/{response.json['id']}").status_code, 204)
        self.assertEqual(client.delete(f"/internal/v1/reservations/{response.json['id']}").status_code, 204)
        bins = client.get("/api/v1/bins").json["items"]
        self.assertEqual(next(row for row in bins if row["id"] == bin_id)["occupied"], 0)

    def test_completed_sort_command_replay_is_idempotent(self):
        path = self.root / "sorting-replay.sqlite"
        app = sorting_service.create_app(path)
        client = app.test_client()
        reservation = client.post(
            "/internal/v1/reservations",
            json={"parcelId": str(uuid.uuid4()), "qrCode": "PKG-482913"},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        ).json
        event = {
            "eventId": str(uuid.uuid4()),
            "eventType": "sort.requested",
            "correlationId": reservation["parcelId"],
            "payload": {
                "parcelId": reservation["parcelId"],
                "reservationId": reservation["id"],
                "binCode": reservation["binCode"],
            },
        }
        with patch("services.sorting_service.publish_event") as publish:
            sorting_service.process_command(event, path)
            sorting_service.process_command(event, path)
        self.assertEqual([call.args[0] for call in publish.call_args_list], [
            "sort.completed", "sort.completed",
        ])
        bins = client.get("/api/v1/bins").json["items"]
        self.assertEqual(
            next(row["occupied"] for row in bins if row["code"] == reservation["binCode"]),
            1,
        )

    def test_failed_sort_compensates_reservation_and_marks_parcel_manual(self):
        path = self.root / "parcel-saga.sqlite"
        init_database(path, PARCEL_SCHEMA)
        parcel_id, idem = str(uuid.uuid4()), str(uuid.uuid4())
        connection = open_database(path)
        try:
            connection.execute(
                "INSERT INTO parcels VALUES (?, ?, 'REGISTERED', 2.4, '{}', NULL, 0, NULL, '2026-01-01T00:00:00Z')",
                (parcel_id, idem),
            )
            connection.commit()
        finally:
            connection.close()

        vision = Mock()
        vision.json.return_value = {
            "found": True, "qrCode": "PKG-482913", "id": str(uuid.uuid4()),
        }
        reservation = Mock()
        reservation.json.return_value = {"id": str(uuid.uuid4()), "binCode": "ROSTOV-01"}
        with (
            patch("services.parcel_service.service_request", side_effect=[vision, reservation, Mock()]) as call,
            patch("services.parcel_service.publish_event", return_value={"eventId": "sort-command"}),
            patch(
                "services.parcel_service.wait_for_event",
                return_value={"eventType": "sort.failed"},
            ),
        ):
            parcel_service.run_saga(path, parcel_id)

        self.assertEqual(call.call_args_list[2].args[0], "DELETE")
        self.assertEqual(parcel_service.get_parcel(path, parcel_id)["status"], "MANUAL")

    def test_flip_command_is_persisted_and_emits_completion(self):
        path = self.root / "flip.sqlite"
        event = {
            "eventId": str(uuid.uuid4()),
            "eventType": "flip.requested",
            "correlationId": str(uuid.uuid4()),
            "payload": {"parcelId": str(uuid.uuid4()), "angle": 180},
        }
        with patch("services.flip_service.publish_event") as publish:
            flip_service.process_command(event, path)
        self.assertEqual(publish.call_args.args[0], "flip.completed")
        response = flip_service.create_app(path).test_client().get("/api/v1/flips")
        self.assertEqual(response.json["total"], 1)
        self.assertEqual(response.json["items"][0]["angle"], 180)

    def test_broker_deduplicates_and_delivers_command_once(self):
        with broker.lock:
            broker.events.clear()
            broker.event_ids.clear()
        event = {
            "eventId": str(uuid.uuid4()), "eventType": "flip.requested",
            "schemaVersion": 1, "occurredAt": "2026-01-01T00:00:00Z",
            "correlationId": str(uuid.uuid4()), "payload": {"parcelId": str(uuid.uuid4()), "angle": 180},
        }
        client = broker.app.test_client()
        client.post("/events", json=event)
        client.post("/events", json=event)
        claimed = client.get("/events/next?consumer=flip-service")
        empty = client.get("/events/next?consumer=flip-service")
        listed = client.get("/events").json["items"]
        self.assertEqual(claimed.status_code, 200)
        self.assertEqual(empty.status_code, 204)
        self.assertEqual(len(listed), 1)
        self.assertNotIn("_claimed", listed[0])

    def test_gateway_rejects_clients_without_demo_bearer_token(self):
        response = gateway.app.test_client().get("/api/v1/parcels")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.content_type, "application/problem+json")


if __name__ == "__main__":
    unittest.main()
