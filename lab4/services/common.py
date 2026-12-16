import json
import logging
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from flask import jsonify, request
from werkzeug.exceptions import HTTPException


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("conveyor")


class ServiceFailure(Exception):
    def __init__(self, status, title, detail):
        super().__init__(detail)
        self.status = status
        self.title = title
        self.detail = detail


def problem(status, title, detail):
    response = jsonify({
        "type": f"https://conveyor.local/errors/{status}",
        "title": title,
        "status": status,
        "detail": detail,
    })
    response.status_code = status
    response.content_type = "application/problem+json"
    return response


def register_error_handlers(app):
    @app.errorhandler(ServiceFailure)
    def handle_service_failure(error):
        logger.warning("%s: %s", error.title, error.detail)
        return problem(error.status, error.title, error.detail)

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        return problem(error.code or 500, error.name, error.description)

    @app.errorhandler(Exception)
    def handle_unexpected_error(error):
        logger.exception("Unhandled service error")
        return problem(500, "Внутренняя ошибка сервиса", "Не удалось обработать запрос")


def open_database(path):
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def init_database(path, schema):
    connection = open_database(path)
    try:
        connection.executescript(schema)
        connection.commit()
    finally:
        connection.close()


def json_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ServiceFailure(400, "Некорректный запрос", "Ожидается JSON-объект")
    return body


def page_args():
    try:
        page = int(request.args.get("page", "0"))
        size = int(request.args.get("size", "20"))
    except ValueError as error:
        raise ServiceFailure(400, "Некорректный запрос", "page и size должны быть целыми числами") from error
    if page < 0 or not 1 <= size <= 100:
        raise ServiceFailure(400, "Некорректный запрос", "page должен быть >= 0, size — от 1 до 100")
    return page, size


def iso_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def event_envelope(event_type, correlation_id, payload):
    return {
        "eventId": str(uuid.uuid4()),
        "eventType": event_type,
        "schemaVersion": 1,
        "occurredAt": iso_now(),
        "correlationId": correlation_id,
        "payload": payload,
    }


def broker_url():
    return os.getenv("BROKER_URL", "http://localhost:8085")


def publish_event(event_type, correlation_id, payload):
    event = event_envelope(event_type, correlation_id, payload)
    try:
        response = requests.post(f"{broker_url()}/events", json=event, timeout=2)
        response.raise_for_status()
    except requests.RequestException as error:
        logger.exception("Could not publish %s", event_type)
        raise ServiceFailure(503, "Сервис временно недоступен", "Брокер сообщений не отвечает") from error
    return event


def wait_for_event(event_types, correlation_id, command_event_id, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = requests.get(
                f"{broker_url()}/events",
                params={"correlationId": correlation_id},
                timeout=2,
            )
            response.raise_for_status()
        except requests.RequestException as error:
            logger.exception("Could not read events for %s", correlation_id)
            raise ServiceFailure(503, "Сервис временно недоступен", "Брокер сообщений не отвечает") from error
        for event in response.json().get("items", []):
            if (
                event.get("eventType") in event_types
                and event.get("payload", {}).get("eventId") == command_event_id
            ):
                return event
        time.sleep(0.1)
    raise ServiceFailure(503, "Истекло время ожидания", "Не получен ответ от сервиса-исполнителя")


def service_request(method, url, *, json_data=None, headers=None, timeout=3):
    try:
        response = requests.request(method, url, json=json_data, headers=headers, timeout=timeout)
    except requests.RequestException as error:
        logger.exception("Service call failed: %s %s", method, url)
        raise ServiceFailure(503, "Сервис временно недоступен", "Внутренний сервис не отвечает") from error
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", "Внутренний сервис отклонил запрос")
        except (ValueError, AttributeError):
            detail = "Внутренний сервис отклонил запрос"
        raise ServiceFailure(response.status_code, "Ошибка внутреннего сервиса", detail)
    return response


def idempotency_key(value):
    if not value:
        raise ServiceFailure(400, "Некорректный запрос", "Требуется заголовок Idempotency-Key")
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError) as error:
        raise ServiceFailure(400, "Некорректный запрос", "Idempotency-Key должен быть UUID") from error


def page_result(rows, page, size, total):
    return {"items": rows, "page": page, "size": size, "total": total}


def as_dict(row):
    return dict(row) if row is not None else None


def json_value(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
