import os

import requests
from flask import Flask, Response, jsonify, request

from services.common import problem, register_error_handlers


app = Flask(__name__)
register_error_handlers(app)

ROUTES = {
    "parcels": os.getenv("PARCEL_URL", "http://parcel-service:8080"),
    "scans": os.getenv("VISION_URL", "http://vision-service:8080"),
    "manipulator": os.getenv("FLIP_URL", "http://flip-service:8080"),
    "flips": os.getenv("FLIP_URL", "http://flip-service:8080"),
    "bins": os.getenv("SORTING_URL", "http://sorting-service:8080"),
    "events": os.getenv("BROKER_URL", "http://broker:8085"),
}
ALLOWED_HEADERS = ("Authorization", "Idempotency-Key", "X-Demo-Fail-Sort", "Content-Type")


@app.get("/")
def index():
    return jsonify({
        "service": "conveyor-gateway",
        "status": "ok",
        "health": "/health",
        "api": [
            "/api/v1/parcels",
            "/api/v1/parcels/<parcel_id>",
            "/api/v1/scans",
            "/api/v1/manipulator",
            "/api/v1/flips",
            "/api/v1/bins",
            "/api/v1/bins/<bin_id>",
            "/api/v1/events",
        ],
    })


@app.get("/health")
def health():
    return {"status": "ok"}


def forward(path, service, suffix=""):
    expected = os.getenv("DEMO_TOKEN", "demo-token")
    if request.headers.get("Authorization") != f"Bearer {expected}":
        return problem(401, "Нет или неверный токен", "Для демонстрации используйте Bearer demo-token")
    target = f"{ROUTES[service]}/{path}{suffix}"
    headers = {key: request.headers[key] for key in ALLOWED_HEADERS if key in request.headers}
    try:
        upstream = requests.request(
            request.method,
            target,
            params=request.args,
            data=request.get_data(),
            headers=headers,
            timeout=20,
        )
    except requests.RequestException:
        app.logger.exception("Gateway upstream unavailable: %s", target)
        return problem(503, "Сервис временно недоступен", "Внутренний сервис не отвечает")
    return Response(
        upstream.content,
        status=upstream.status_code,
        content_type=upstream.headers.get("Content-Type", "application/json"),
    )


@app.route("/api/v1/parcels", methods=["GET", "POST"])
def parcels():
    return forward("api/v1/parcels", "parcels")


@app.get("/api/v1/parcels/<parcel_id>")
def parcel(parcel_id):
    return forward("api/v1/parcels", "parcels", f"/{parcel_id}")


@app.get("/api/v1/scans")
def scans():
    return forward("api/v1/scans", "scans")


@app.get("/api/v1/manipulator")
def manipulator():
    return forward("api/v1/manipulator", "manipulator")


@app.get("/api/v1/flips")
def flips():
    return forward("api/v1/flips", "flips")


@app.route("/api/v1/bins", methods=["GET"])
def bins():
    return forward("api/v1/bins", "bins")


@app.patch("/api/v1/bins/<bin_id>")
def update_bin(bin_id):
    return forward("api/v1/bins", "bins", f"/{bin_id}")


@app.get("/api/v1/events")
def events():
    return forward("events", "events")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
