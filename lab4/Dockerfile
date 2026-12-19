FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
COPY requirements.txt ./
RUN pip install --prefix=/install -r requirements.txt

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data \
    && chown appuser:appuser /data
COPY --from=builder /install /usr/local
COPY --chown=appuser:appuser services ./services

ARG APP_MODULE=services.gateway
ENV APP_MODULE=${APP_MODULE}
USER appuser
EXPOSE 8080 8085
CMD ["sh", "-c", "python -m ${APP_MODULE}"]
