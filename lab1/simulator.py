"""Имитация датчиков и камер конвейера: все значения генерируются случайно."""
import random
from datetime import datetime

FACES = {"top": "сверху", "bottom": "снизу", "side": "сбоку", "damaged": "повреждён"}
FACE_WEIGHTS = [45, 30, 20, 5]          # вероятности положения QR-кода, %
CITIES = ["Ростов-на-Дону", "Москва", "Казань", "Самара"]

# что делает манипулятор в зависимости от того, где оказался QR-код
ACTIONS = {
    "top": "Переворот не нужен",
    "bottom": "Переворот на 180°",
    "side": "Поворот на 90°",
    "damaged": "На ручную проверку",
}


def generate_parcel():
    """Одна посылка: «показания» весов, дальномера и камеры."""
    face = random.choices(list(FACES), weights=FACE_WEIGHTS)[0]
    readable = face != "damaged"
    number = random.randint(100000, 999999)
    return {
        "time": datetime.now().strftime("%H:%M:%S"),
        "weight": round(random.uniform(0.2, 15.0), 2),
        "size": "x".join(str(random.randint(10, 60)) for _ in range(3)),
        "face": FACES[face],
        "action": ACTIONS[face],
        "qr": f"PKG-{number}" if readable else None,
        "city": random.choice(CITIES) if readable else None,
        "confidence": round(random.uniform(0.85, 0.99), 2) if readable else 0.0,
    }
