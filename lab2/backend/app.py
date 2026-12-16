import os

import psycopg
from psycopg.rows import dict_row
from flask import Flask, redirect, render_template, url_for

from simulator import generate_parcel

app = Flask(__name__)


def db():
    """Новое подключение к БД. Параметры приходят из docker-compose.yml."""
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        row_factory=dict_row,
    )


def select(sql):
    with db() as conn:
        return conn.execute(sql).fetchall()


# числа приводим к float, время форматируем, чтобы шаблоны остались прежними
COLUMNS = """id, to_char(created_at, 'HH24:MI:SS') AS time, weight::float AS weight,
             size, face, action, qr, city, confidence::float AS confidence"""


@app.get("/")
def index():
    rows = select(f"SELECT {COLUMNS} FROM parcels ORDER BY id DESC LIMIT 1")
    return render_template("index.html", parcel=rows[0] if rows else None)


@app.post("/generate")
def generate():
    p = generate_parcel()
    with db() as conn:  # при выходе из блока транзакция фиксируется
        conn.execute(
            """INSERT INTO parcels (weight, size, face, action, qr, city, confidence)
               VALUES (%(weight)s, %(size)s, %(face)s, %(action)s, %(qr)s, %(city)s, %(confidence)s)""",
            p,
        )
    return redirect(url_for("index"))


@app.get("/history")
def history_page():
    rows = select(f"SELECT {COLUMNS} FROM parcels ORDER BY id DESC LIMIT 50")
    return render_template("history.html", parcels=rows)


@app.get("/stats")
def stats():
    rows = select("SELECT action, count(*) AS n FROM parcels GROUP BY action ORDER BY n DESC")
    counts = {r["action"]: r["n"] for r in rows}
    return render_template("stats.html", total=sum(counts.values()), counts=counts)
