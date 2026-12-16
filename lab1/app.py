from flask import Flask, redirect, render_template, url_for

from simulator import generate_parcel

app = Flask(__name__)
history = []  # хранится в памяти: после перезапуска контейнера очищается


@app.get("/")
def index():
    last = history[0] if history else None
    return render_template("index.html", parcel=last)


@app.post("/generate")
def generate():
    parcel = generate_parcel()
    parcel["id"] = len(history) + 1
    history.insert(0, parcel)
    return redirect(url_for("index"))


@app.get("/history")
def history_page():
    return render_template("history.html", parcels=history[:50])


@app.get("/stats")
def stats():
    total = len(history)
    counts = {}
    for p in history:
        counts[p["action"]] = counts.get(p["action"], 0) + 1
    return render_template("stats.html", total=total, counts=counts)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
