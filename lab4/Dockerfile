FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY services ./services

ARG APP_MODULE=services.gateway
ENV APP_MODULE=${APP_MODULE}
CMD ["sh", "-c", "python -m ${APP_MODULE}"]
