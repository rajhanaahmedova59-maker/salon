"""Расписание мастеров: слоты по 30 минут с учётом длительности услуги,
выходные дни, скидки (каждый N-й визит и «тихие часы»).

Общий модуль для app.py и features.py.
"""

import json
import re
import secrets
import sqlite3
import threading
from datetime import date, datetime

SLOT_STEP = 30  # шаг сетки записи, минут
DEFAULT_DAY = (9 * 60, 20 * 60)
TIME_RE = re.compile(r"(\d{1,2}):(\d{2})")
SLOT_RE = re.compile(r"^([01]\d|2[0-3]):(00|30)$")

# Одна блокировка на процесс: проверка «время свободно» и вставка записи
# выполняются атомарно, чтобы два клиента не заняли пересекающееся время.
booking_lock = threading.Lock()

DEFAULT_SETTINGS = {
    # Скидка постоянным клиентам: каждый N-й выполненный визит
    "loyalty_enabled": True,
    "loyalty_every": 5,
    "loyalty_percent": 10,
    # Скидка на «тихие часы»
    "promo_enabled": True,
    "promo_percent": 10,
    "promo_days": [0, 1, 2, 3],  # Пн–Чт
    "promo_from": "09:00",
    "promo_to": "12:00",
    # Контакты салона (кнопки на сайте появляются, когда поле заполнено)
    "phone": "",
    "whatsapp": "",
    "instagram": "",
    "address": "Сайрам, Туркестанская область",
}


def to_minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def fmt_minutes(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def parse_work_hours(text: str) -> tuple[int, int]:
    """«09:30 – 19:30» → (570, 1170). Если не разобрать — 09:00–20:00."""
    found = TIME_RE.findall(text or "")
    if len(found) >= 2:
        start = int(found[0][0]) * 60 + int(found[0][1])
        end = int(found[1][0]) * 60 + int(found[1][1])
        if 0 <= start < end <= 24 * 60:
            return start, end
    return DEFAULT_DAY


MAX_ACTIVE_PER_PHONE = 3


def is_kz_mobile(phone: str) -> bool:
    """+7 7XX XXX XX XX или 8 7XX XXX XX XX."""
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(digits) == 11 and digits[0] in "78":
        digits = digits[1:]
    return len(digits) == 10 and digits[0] == "7"


def active_bookings_for_phone(conn: sqlite3.Connection, phone: str) -> int:
    key = phone_digits(phone)
    rows = conn.execute(
        "SELECT client_phone FROM bookings WHERE status = 'confirmed' AND booking_date >= ?",
        (date.today().isoformat(),),
    ).fetchall()
    return sum(1 for r in rows if phone_digits(r["client_phone"]) == key)


def phone_digits(phone: str) -> str:
    """Последние 10 цифр телефона: +7 701 ... и 8 701 ... считаются одним номером."""
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    return digits[-10:]


# ---------- Настройки салона (app_meta.salon_settings) ----------


def load_settings(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT value FROM app_meta WHERE key = 'salon_settings'").fetchone()
    settings = dict(DEFAULT_SETTINGS)
    if row:
        try:
            stored = json.loads(row["value"])
            if isinstance(stored, dict):
                settings.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
        except (TypeError, ValueError):
            pass
    return settings


def save_settings(conn: sqlite3.Connection, settings: dict) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('salon_settings', ?)",
        (json.dumps(settings, ensure_ascii=False),),
    )


# ---------- Скидки ----------


def promo_percent_for(settings: dict, day: date, start_min: int) -> int:
    if not settings.get("promo_enabled"):
        return 0
    if day.weekday() not in settings.get("promo_days", []):
        return 0
    try:
        p_from = to_minutes(settings["promo_from"])
        p_to = to_minutes(settings["promo_to"])
    except (KeyError, ValueError):
        return 0
    if p_from <= start_min < p_to:
        return int(settings.get("promo_percent", 0) or 0)
    return 0


def completed_visits(conn: sqlite3.Connection, phone: str) -> int:
    key = phone_digits(phone)
    if not key:
        return 0
    rows = conn.execute("SELECT client_phone FROM bookings WHERE status = 'completed'").fetchall()
    return sum(1 for r in rows if phone_digits(r["client_phone"]) == key)


def loyalty_info(settings: dict, visits_done: int) -> dict:
    """Сколько визитов до скидки. Скидка — на каждый N-й визит (5-й, 10-й, ...)."""
    every = max(2, int(settings.get("loyalty_every", 5) or 5))
    enabled = bool(settings.get("loyalty_enabled"))
    next_number = visits_done + 1
    is_reward = enabled and next_number % every == 0
    left = 0 if is_reward else every - (next_number % every)
    return {
        "enabled": enabled,
        "every": every,
        "percent": int(settings.get("loyalty_percent", 0) or 0),
        "visits_done": visits_done,
        "next_is_reward": is_reward,
        "visits_left": left,
    }


def best_discount(conn: sqlite3.Connection, settings: dict, phone: str, day: date, start_min: int) -> tuple[int, str]:
    """Скидки не суммируются — берём наибольшую."""
    options = []
    loyal = loyalty_info(settings, completed_visits(conn, phone))
    if loyal["next_is_reward"] and loyal["percent"] > 0:
        options.append((loyal["percent"], f"Каждый {loyal['every']}-й визит"))
    promo = promo_percent_for(settings, day, start_min)
    if promo > 0:
        options.append((promo, "Тихие часы"))
    if not options:
        return 0, ""
    return max(options, key=lambda o: o[0])


def apply_discount(price: int, percent: int) -> int:
    if percent <= 0:
        return price
    # округляем до 100 ₸ в пользу клиента
    return int(price * (100 - percent) / 100) // 100 * 100


# ---------- Свободное время ----------


def is_day_off(conn: sqlite3.Connection, stylist_id: int, day: date) -> bool:
    row = conn.execute(
        "SELECT 1 FROM stylist_days_off WHERE stylist_id = ? AND day = ?", (stylist_id, day.isoformat())
    ).fetchone()
    return row is not None


def upcoming_days_off(conn: sqlite3.Connection, stylist_id: int, days: int = 60) -> list[str]:
    today = date.today().isoformat()
    rows = conn.execute(
        "SELECT day FROM stylist_days_off WHERE stylist_id = ? AND day >= ? ORDER BY day LIMIT ?",
        (stylist_id, today, days),
    ).fetchall()
    return [r["day"] for r in rows]


def busy_intervals(conn: sqlite3.Connection, stylist_id: int, day: date, exclude_booking_id: int | None = None):
    rows = conn.execute(
        """
        SELECT id, booking_time, duration_min FROM bookings
        WHERE stylist_id = ? AND booking_date = ? AND status IN ('confirmed', 'completed')
        """,
        (stylist_id, day.isoformat()),
    ).fetchall()
    result = []
    for r in rows:
        if exclude_booking_id is not None and r["id"] == exclude_booking_id:
            continue
        start = to_minutes(r["booking_time"])
        result.append((start, start + max(SLOT_STEP, int(r["duration_min"] or 60))))
    return result


def shortest_duration(conn: sqlite3.Connection, stylist_id: int) -> int:
    row = conn.execute(
        "SELECT MIN(duration_min) FROM services WHERE stylist_id = ? AND is_active = 1", (stylist_id,)
    ).fetchone()
    return int(row[0]) if row and row[0] else 60


def day_slots(
    conn: sqlite3.Connection,
    stylist: sqlite3.Row,
    day: date,
    duration: int,
    exclude_booking_id: int | None = None,
    settings: dict | None = None,
) -> dict:
    """Все возможные начала записи на день для услуги длительностью duration минут.

    Слот свободен, если [начало, начало+длительность) целиком в рабочих часах
    и не пересекается ни с одной активной записью мастера.
    """
    settings = settings if settings is not None else load_settings(conn)
    work_start, work_end = parse_work_hours(stylist["work_hours"])
    duration = max(SLOT_STEP, int(duration or 60))
    today = date.today()
    now_min = datetime.now().hour * 60 + datetime.now().minute

    day_off = is_day_off(conn, stylist["id"], day)
    paused = not stylist["is_available"] and day == today
    busy = busy_intervals(conn, stylist["id"], day, exclude_booking_id)

    # первый слот — ближайшая получасовая отметка от начала смены
    first = -(-work_start // SLOT_STEP) * SLOT_STEP
    slots = []
    t = first
    while t + duration <= work_end:
        is_past = day < today or (day == today and t <= now_min)
        is_booked = any(t < b_end and b_start < t + duration for b_start, b_end in busy)
        if day_off:
            label = "Выходной"
        elif paused:
            label = "Мастер занят"
        elif is_past:
            label = "Прошло"
        elif is_booked:
            label = "Занято"
        else:
            label = "Свободно"
        slots.append(
            {
                "time": fmt_minutes(t),
                "end": fmt_minutes(t + duration),
                "is_free": label == "Свободно",
                "is_booked": is_booked,
                "is_past": is_past,
                "status_label": label,
                "promo_percent": promo_percent_for(settings, day, t),
            }
        )
        t += SLOT_STEP
    return {"slots": slots, "day_off": day_off, "paused": paused, "duration": duration}


def new_booking_code(conn: sqlite3.Connection) -> str:
    for _ in range(50):
        code = f"SYR-{secrets.randbelow(9000) + 1000}"
        if not conn.execute("SELECT 1 FROM bookings WHERE booking_code = ?", (code,)).fetchone():
            return code
    # 4-значные почти кончились — переходим на 6 цифр
    while True:
        code = f"SYR-{secrets.randbelow(900000) + 100000}"
        if not conn.execute("SELECT 1 FROM bookings WHERE booking_code = ?", (code,)).fetchone():
            return code
