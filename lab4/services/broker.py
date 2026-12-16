from threading import Lock

from flask import Flask, jsonify, request

from services.common import ServiceFailure, json_body, register_error_handlers


app = Flask(__name__)
register_error_handlers(app)
events = []
event_ids = set()
lock = Lock()

COMMAND_CONSUMERS = {
    "flip.requested": "flip-service",
    "sort.requested": "sorting-service",
}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/events")
def publish():
    event = json_body()
    required = ("eventId", "eventType", "schemaVersion", "occurredAt", "correlationId", "payload")
    if any(field not in event for field in required):
        raise ServiceFailure(400, "Некорректное событие", "Не заполнены обязательные поля конверта")
    with lock:
        if event["eventId"] not in event_ids:
            events.append(event)
            event_ids.add(event["eventId"])
    return {"accepted": True, "eventId": event["eventId"]}, 202


@app.get("/events")
def list_events():
    correlation_id = request.args.get("correlationId")
    event_type = request.args.get("eventType")
    with lock:
        selected = [
            {key: value for key, value in event.items() if key != "_claimed"}
            for event in events
            if (not correlation_id or event["correlationId"] == correlation_id)
            and (not event_type or event["eventType"] == event_type)
        ]
    return jsonify({"items": selected})


@app.get("/events/next")
def next_command():
    consumer = request.args.get("consumer")
    accepted_types = [name for name, owner in COMMAND_CONSUMERS.items() if owner == consumer]
    with lock:
        for event in events:
            if event["eventType"] in accepted_types and not event.get("_claimed"):
                event["_claimed"] = True
                return jsonify({"event": {key: value for key, value in event.items() if key != "_claimed"}})
    return "", 204


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8085)
