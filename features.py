"""Дополнительные функции SAYRAM STYLE (каждая — отдельный блок, легко отключить):

  * Клиент: найти свою запись по коду + телефону, отменить, перенести, оставить отзыв
  * Отзывы и настоящий рейтинг мастеров
  * Портфолио мастера (галерея работ)
  * Выходные дни / отпуск мастера
  * Мастер сам редактирует профиль, услуги, цены, фото
  * Владелец: редактирует, архивирует и восстанавливает мастеров, сбрасывает PIN
  * Настройки салона: контакты (WhatsApp, Instagram, карта), скидки
  * Выгрузка отчёта в Excel
"""

import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from http import HTTPStatus

import notify
import scheduling
from scheduling import SLOT_RE, day_slots, load_settings, phone_digits, save_settings, to_minutes
from xlsx import build_xlsx

MAX_PORTFOLIO = 12
CLIENT_CANCEL_HOURS = 1  # клиент может отменить/перенести не позднее чем за 1 час
BOOK_AHEAD_DAYS = 60
WHATSAPP_RE = re.compile(r"^\d{10,15}$")
INSTAGRAM_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
CHAT_ID_RE = re.compile(r"^-?\d{3,20}$")
HOURS_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# ====================================================================
# Миграции базы (безопасно вызывать при каждом запуске)
# ====================================================================


def _add_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> bool:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column in cols:
        return False
    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
    return True


def migrate(conn: sqlite3.Connection) -> None:
    if _add_column(conn, "bookings", "duration_min", "INTEGER NOT NULL DEFAULT 60"):
        conn.execute(
            """
            UPDATE bookings SET duration_min = COALESCE(
                (SELECT s.duration_min FROM services s WHERE s.id = bookings.service_id), 60)
            """
        )
    if _add_column(conn, "bookings", "base_price", "INTEGER"):
        conn.execute("UPDATE bookings SET base_price = price")
    _add_column(conn, "bookings", "discount_pct", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "bookings", "discount_reason", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "bookings", "cancelled_by", "TEXT NOT NULL DEFAULT ''")
    # когда клиент дал согласие на обработку имени и телефона
    _add_column(conn, "bookings", "consent_at", "TEXT NOT NULL DEFAULT ''")

    _add_column(conn, "stylists", "is_active", "INTEGER NOT NULL DEFAULT 1")
    _add_column(conn, "stylists", "whatsapp", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "stylists", "instagram", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "stylists", "telegram_chat_id", "TEXT NOT NULL DEFAULT ''")

    _add_column(conn, "services", "is_active", "INTEGER NOT NULL DEFAULT 1")

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS stylist_days_off (
            stylist_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            PRIMARY KEY (stylist_id, day),
            FOREIGN KEY (stylist_id) REFERENCES stylists(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_id INTEGER UNIQUE NOT NULL,
            stylist_id INTEGER NOT NULL,
            rating INTEGER NOT NULL,
            text TEXT NOT NULL DEFAULT '',
            client_name TEXT NOT NULL,
            service_name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE,
            FOREIGN KEY (stylist_id) REFERENCES stylists(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS stylist_portfolio (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            stylist_id INTEGER NOT NULL,
            mime TEXT NOT NULL,
            data BLOB NOT NULL,
            caption TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (stylist_id) REFERENCES stylists(id) ON DELETE CASCADE
        );
        """
    )


# ====================================================================
# Общие помощники
# ====================================================================


def short_name(full: str) -> str:
    """«Малика Каримова» → «Малика К.» — в публичных отзывах фамилию не показываем."""
    parts = [p for p in str(full).split() if p]
    if not parts:
        return "Клиент"
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[1][0]}."


def rating_summary(conn: sqlite3.Connection, stylist_id: int) -> tuple[float, int]:
    row = conn.execute("SELECT AVG(rating), COUNT(*) FROM reviews WHERE stylist_id = ?", (stylist_id,)).fetchone()
    count = int(row[1] or 0)
    return (round(float(row[0]), 1) if count else 0.0), count


def send_bytes(h, mime: str, data: bytes, cache: str = "no-store", filename: str | None = None) -> None:
    h.send_response(HTTPStatus.OK)
    h.send_header("Content-Type", mime)
    h.send_header("Content-Length", str(len(data)))
    h.send_header("Cache-Control", cache)
    h.send_header("X-Content-Type-Options", "nosniff")
    if filename:
        h.send_header("Content-Disposition", f'attachment; filename="{filename}"')
    h.end_headers()
    h.wfile.write(data)


def booking_start(b) -> datetime:
    return datetime.fromisoformat(f"{b['booking_date']}T{b['booking_time']}")


def client_view(conn: sqlite3.Connection, b: sqlite3.Row) -> dict:
    stylist = conn.execute("SELECT name, location, is_active FROM stylists WHERE id = ?", (b["stylist_id"],)).fetchone()
    review = conn.execute("SELECT rating, text, created_at FROM reviews WHERE booking_id = ?", (b["id"],)).fetchone()
    starts = booking_start(b)
    changeable = b["status"] == "confirmed" and starts - datetime.now() >= timedelta(hours=CLIENT_CANCEL_HOURS)
    return {
        "booking_code": b["booking_code"],
        "stylist_id": b["stylist_id"],
        "stylist_name": stylist["name"] if stylist else "",
        "stylist_location": stylist["location"] if stylist else "",
        "service_id": b["service_id"],
        "service_name": b["service_name"],
        "duration_min": b["duration_min"],
        "price": b["price"],
        "base_price": b["base_price"] if b["base_price"] is not None else b["price"],
        "discount_pct": b["discount_pct"],
        "discount_reason": b["discount_reason"],
        "booking_date": b["booking_date"],
        "booking_time": b["booking_time"],
        "client_name": b["client_name"],
        "status": b["status"],
        "cancelled_by": b["cancelled_by"],
        "can_cancel": bool(changeable),
        "can_reschedule": bool(changeable and stylist and stylist["is_active"]),
        "can_review": b["status"] == "completed" and review is None and starts <= datetime.now(),
        "review": dict(review) if review else None,
    }


def notify_booking(conn: sqlite3.Connection, kind: str, booking_id: int, old_when: str = "") -> None:
    if not notify.enabled():
        return
    b = conn.execute(
        """
        SELECT b.*, s.name AS stylist_name, s.telegram_chat_id
        FROM bookings b JOIN stylists s ON s.id = b.stylist_id WHERE b.id = ?
        """,
        (booking_id,),
    ).fetchone()
    if b:
        payload = dict(b)
        payload["old_when"] = old_when
        notify.send(notify.booking_text(kind, payload), b["telegram_chat_id"])


# ---------- Проверка полей профиля ----------


def _text(data: dict, key: str, label: str, min_len: int, max_len: int) -> str:
    value = " ".join(str(data.get(key, "") or "").split())
    if len(value) < min_len:
        raise ValueError(f"Заполните поле «{label}»")
    if len(value) > max_len:
        raise ValueError(f"Поле «{label}» слишком длинное (максимум {max_len} символов)")
    return value


def clean_profile(data: dict, *, owner: bool) -> dict:
    """Только переданные поля. Владелец может менять имя и рубрику, мастер — свой Telegram."""
    from app import STYLIST_CATEGORIES, experience_label, make_initials  # noqa: WPS433 (избегаем цикла)

    out: dict = {}
    if owner and "name" in data:
        out["name"] = _text(data, "name", "Имя мастера", 2, 60)
        out["initials"] = make_initials(out["name"])
    if owner and "category" in data:
        cat = str(data.get("category", "")).strip()
        if cat not in STYLIST_CATEGORIES:
            raise ValueError("Выберите рубрику мастера")
        out["category"] = cat
        out["category_label"] = STYLIST_CATEGORIES[cat]
    if "title" in data:
        out["title"] = _text(data, "title", "Должность", 2, 80)
    if "location" in data:
        out["location"] = _text(data, "location", "Адрес", 3, 120)
    if "bio" in data:
        out["bio"] = _text(data, "bio", "О мастере", 0, 400)
    if "experience_years" in data:
        try:
            years = int(data.get("experience_years") or 0)
        except (TypeError, ValueError):
            raise ValueError("Стаж укажите числом") from None
        if not 0 <= years <= 60:
            raise ValueError("Стаж должен быть от 0 до 60 лет")
        out["experience"] = experience_label(years)
    if "work_start" in data or "work_end" in data:
        start = str(data.get("work_start", "")).strip()
        end = str(data.get("work_end", "")).strip()
        if not HOURS_RE.match(start) or not HOURS_RE.match(end) or start >= end:
            raise ValueError("Проверьте часы работы: начало должно быть раньше конца")
        out["work_hours"] = f"{start} – {end}"
    if "whatsapp" in data:
        wa = "".join(ch for ch in str(data.get("whatsapp") or "") if ch.isdigit())
        if wa and not WHATSAPP_RE.match(wa):
            raise ValueError("WhatsApp: номер из 10–15 цифр, например 77011234567")
        out["whatsapp"] = wa
    if "instagram" in data:
        ig = str(data.get("instagram") or "").strip().lstrip("@")
        ig = re.sub(r"^https?://(www\.)?instagram\.com/", "", ig).strip("/")
        if ig and not INSTAGRAM_RE.match(ig):
            raise ValueError("Instagram: только латиница, цифры, точка и _")
        out["instagram"] = ig
    if not owner and "telegram_chat_id" in data:
        chat = str(data.get("telegram_chat_id") or "").strip()
        if chat and not CHAT_ID_RE.match(chat):
            raise ValueError("Telegram chat id — это число (его присылает бот @userinfobot)")
        out["telegram_chat_id"] = chat
    return out


def clean_services(raw) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("Добавьте хотя бы одну услугу")
    if len(raw) > 12:
        raise ValueError("Не больше 12 услуг")
    result = []
    for i, svc in enumerate(raw, start=1):
        if not isinstance(svc, dict):
            raise ValueError(f"Услуга №{i}: некорректные данные")
        name = " ".join(str(svc.get("name", "") or "").split())
        if not 2 <= len(name) <= 80:
            raise ValueError(f"Услуга №{i}: укажите название")
        try:
            price = int(svc.get("price", 0))
            duration = int(svc.get("duration_min", 0))
        except (TypeError, ValueError):
            raise ValueError(f"Услуга №{i}: цена и длительность — числа") from None
        if not 100 <= price <= 10_000_000:
            raise ValueError(f"Услуга №{i}: цена от 100 ₸")
        if not 10 <= duration <= 600:
            raise ValueError(f"Услуга №{i}: длительность от 10 до 600 минут")
        sid = svc.get("id")
        try:
            sid = int(sid) if sid not in (None, "") else None
        except (TypeError, ValueError):
            sid = None
        result.append({"id": sid, "name": name, "price": price, "duration_min": duration})
    return result


def apply_profile(conn: sqlite3.Connection, stylist_id: int, fields: dict) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE stylists SET {cols} WHERE id = ?", (*fields.values(), stylist_id))


def apply_services(conn: sqlite3.Connection, stylist_id: int, services: list[dict]) -> None:
    """Услуги не удаляются (на них ссылаются записи) — убранные из списка скрываются."""
    existing = {
        r["id"] for r in conn.execute("SELECT id FROM services WHERE stylist_id = ?", (stylist_id,)).fetchall()
    }
    keep = set()
    for svc in services:
        if svc["id"] in existing:
            conn.execute(
                "UPDATE services SET name = ?, price = ?, duration_min = ?, is_active = 1 WHERE id = ? AND stylist_id = ?",
                (svc["name"], svc["price"], svc["duration_min"], svc["id"], stylist_id),
            )
            keep.add(svc["id"])
        else:
            cur = conn.execute(
                "INSERT INTO services (stylist_id, name, price, duration_min, is_active) VALUES (?, ?, ?, ?, 1)",
                (stylist_id, svc["name"], svc["price"], svc["duration_min"]),
            )
            keep.add(cur.lastrowid)
    for sid in existing - keep:
        conn.execute("UPDATE services SET is_active = 0 WHERE id = ?", (sid,))


def save_photo(conn: sqlite3.Connection, stylist_id: int, raw_photo: str) -> None:
    from app import decode_photo

    mime, raw = decode_photo(str(raw_photo))
    conn.execute(
        "INSERT OR REPLACE INTO stylist_photos (stylist_id, mime, data, updated_at) VALUES (?, ?, ?, ?)",
        (stylist_id, mime, raw, datetime.now().isoformat(timespec="microseconds")),
    )


def random_pin() -> str:
    from app import weak_pin_reason

    while True:
        pin = f"{secrets.randbelow(10000):04d}"
        if not weak_pin_reason(pin):
            return pin


# ====================================================================
# Маршрутизатор
# ====================================================================

ROUTES: list[tuple[str, re.Pattern, str]] = []


def route(method: str, pattern: str):
    def wrap(fn):
        ROUTES.append((method, re.compile(f"^{pattern}$"), fn.__name__))
        return fn

    return wrap


def dispatch(h, method: str, path: str, query: dict) -> bool:
    for m, rx, name in ROUTES:
        if m != method:
            continue
        match = rx.match(path)
        if match:
            globals()[name](h, query, *match.groups())
            return True
    return False


def _require_stylist(h, conn):
    stylist = h.get_authenticated_stylist(conn)
    if not stylist:
        h.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Требуется вход в кабинет"})
    return stylist


def _require_owner(h, conn) -> bool:
    if h.get_owner_token(conn):
        return True
    h.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Доступно только владельцу салона"})
    return False


# ====================================================================
# Публичное: контакты салона, отзывы, портфолио
# ====================================================================


def public_settings(settings: dict) -> dict:
    return {
        "phone": settings["phone"],
        "whatsapp": settings["whatsapp"],
        "instagram": settings["instagram"],
        "address": settings["address"],
        "loyalty": {
            "enabled": bool(settings["loyalty_enabled"]),
            "every": settings["loyalty_every"],
            "percent": settings["loyalty_percent"],
        },
        "promo": {
            "enabled": bool(settings["promo_enabled"]),
            "percent": settings["promo_percent"],
            "days": settings["promo_days"],
            "from": settings["promo_from"],
            "to": settings["promo_to"],
        },
    }


@route("GET", r"/api/salon")
def get_salon(h, query):
    conn = h.connect()
    try:
        settings = load_settings(conn)
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, public_settings(settings))


@route("GET", r"/api/stylists/(\d+)/reviews")
def get_reviews(h, query, sid):
    conn = h.connect()
    try:
        rows = conn.execute(
            "SELECT rating, text, client_name, service_name, created_at FROM reviews WHERE stylist_id = ? ORDER BY id DESC LIMIT 50",
            (int(sid),),
        ).fetchall()
        rating, count = rating_summary(conn, int(sid))
    finally:
        conn.close()
    h.send_json(
        HTTPStatus.OK,
        {
            "rating": rating,
            "count": count,
            "reviews": [
                {
                    "rating": r["rating"],
                    "text": r["text"],
                    "client_name": short_name(r["client_name"]),
                    "service_name": r["service_name"],
                    "date": r["created_at"][:10],
                }
                for r in rows
            ],
        },
    )


def portfolio_list(conn, stylist_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id, caption FROM stylist_portfolio WHERE stylist_id = ? ORDER BY id DESC", (stylist_id,)
    ).fetchall()
    return [{"id": r["id"], "url": f"/api/portfolio/{r['id']}", "caption": r["caption"]} for r in rows]


@route("GET", r"/api/stylists/(\d+)/portfolio")
def get_portfolio(h, query, sid):
    conn = h.connect()
    try:
        items = portfolio_list(conn, int(sid))
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"items": items})


@route("GET", r"/api/portfolio/(\d+)")
def get_portfolio_image(h, query, pid):
    conn = h.connect()
    try:
        row = conn.execute("SELECT mime, data FROM stylist_portfolio WHERE id = ?", (int(pid),)).fetchone()
    finally:
        conn.close()
    if not row:
        h.send_json(HTTPStatus.NOT_FOUND, {"error": "Фото не найдено"})
        return
    # id картинки не меняется, а удалённая просто пропадает — кэшируем надолго
    send_bytes(h, row["mime"], bytes(row["data"]), "public, max-age=31536000, immutable")


# ====================================================================
# Клиент: моя запись (код + телефон)
# ====================================================================


def _find_client_booking(h, conn, data: dict):
    code = str(data.get("code", "")).strip().upper().replace(" ", "")
    if code and not code.startswith("SYR-"):
        code = "SYR-" + code.lstrip("SYR").lstrip("-")
    phone = phone_digits(data.get("phone", ""))
    ip_key = ("client-ip", h.client_address[0] if h.client_address else "")
    wait = max(h.client_guard.seconds_left(ip_key), h.client_guard.seconds_left(("client-code", code)))
    if wait:
        from app import lock_message

        h.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": lock_message(wait)})
        return None
    if not code or len(phone) < 10:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Введите код записи (SYR-…) и телефон полностью"})
        return None
    b = conn.execute("SELECT * FROM bookings WHERE booking_code = ?", (code,)).fetchone()
    if not b or phone_digits(b["client_phone"]) != phone:
        h.client_guard.failed(ip_key)
        h.client_guard.failed(("client-code", code))
        h.send_json(HTTPStatus.NOT_FOUND, {"error": "Запись не найдена. Проверьте код и номер телефона"})
        return None
    h.client_guard.succeeded(("client-code", code))
    return b


@route("POST", r"/api/my-booking")
def my_booking(h, query):
    data = h.read_json_body() or {}
    conn = h.connect()
    try:
        b = _find_client_booking(h, conn, data)
        if not b:
            return
        settings = load_settings(conn)
        info = client_view(conn, b)
        info["loyalty"] = scheduling.loyalty_info(settings, scheduling.completed_visits(conn, b["client_phone"]))
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"booking": info})


@route("POST", r"/api/my-booking/cancel")
def my_booking_cancel(h, query):
    data = h.read_json_body() or {}
    conn = h.connect()
    try:
        b = _find_client_booking(h, conn, data)
        if not b:
            return
        if not client_view(conn, b)["can_cancel"]:
            h.send_json(
                HTTPStatus.CONFLICT,
                {"error": f"Эту запись уже нельзя отменить онлайн (не позднее чем за {CLIENT_CANCEL_HOURS} ч). Позвоните мастеру."},
            )
            return
        conn.execute("UPDATE bookings SET status = 'cancelled', cancelled_by = 'client' WHERE id = ?", (b["id"],))
        conn.commit()
        notify_booking(conn, "cancel", b["id"])
        b = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
        info = client_view(conn, b)
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"booking": info, "message": "Запись отменена. Время освободилось для других клиентов."})


@route("POST", r"/api/my-booking/reschedule")
def my_booking_reschedule(h, query):
    data = h.read_json_body() or {}
    new_time = str(data.get("time", "")).strip()
    try:
        new_day = date.fromisoformat(str(data.get("date", "")).strip())
    except ValueError:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Выберите новую дату"})
        return
    if not SLOT_RE.match(new_time):
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Выберите новое время"})
        return
    if not date.today() <= new_day <= date.today() + timedelta(days=BOOK_AHEAD_DAYS):
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Записаться можно не дальше чем на 60 дней вперёд"})
        return

    conn = h.connect()
    try:
        b = _find_client_booking(h, conn, data)
        if not b:
            return
        if not client_view(conn, b)["can_reschedule"]:
            h.send_json(
                HTTPStatus.CONFLICT,
                {"error": f"Эту запись уже нельзя перенести онлайн (не позднее чем за {CLIENT_CANCEL_HOURS} ч). Позвоните мастеру."},
            )
            return
        stylist = conn.execute("SELECT * FROM stylists WHERE id = ?", (b["stylist_id"],)).fetchone()
        old_when = f"{b['booking_date']} {b['booking_time']}"
        settings = load_settings(conn)
        with scheduling.booking_lock:
            plan = day_slots(conn, stylist, new_day, b["duration_min"], exclude_booking_id=b["id"], settings=settings)
            slot = next((s for s in plan["slots"] if s["time"] == new_time), None)
            if not slot or not slot["is_free"]:
                h.send_json(HTTPStatus.CONFLICT, {"error": "Это время уже занято — выберите другое"})
                return
            base = b["base_price"] if b["base_price"] is not None else b["price"]
            pct, reason = scheduling.best_discount(conn, settings, b["client_phone"], new_day, to_minutes(new_time))
            try:
                conn.execute(
                    """
                    UPDATE bookings SET booking_date = ?, booking_time = ?, price = ?,
                           discount_pct = ?, discount_reason = ?
                    WHERE id = ?
                    """,
                    (new_day.isoformat(), new_time, scheduling.apply_discount(base, pct), pct, reason, b["id"]),
                )
                conn.commit()
            except sqlite3.IntegrityError:
                h.send_json(HTTPStatus.CONFLICT, {"error": "Это время только что заняли — выберите другое"})
                return
        notify_booking(conn, "move", b["id"], old_when)
        b = conn.execute("SELECT * FROM bookings WHERE id = ?", (b["id"],)).fetchone()
        info = client_view(conn, b)
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"booking": info, "message": "Запись перенесена"})


@route("POST", r"/api/my-booking/review")
def my_booking_review(h, query):
    data = h.read_json_body() or {}
    try:
        rating = int(data.get("rating", 0))
    except (TypeError, ValueError):
        rating = 0
    text = " ".join(str(data.get("text", "") or "").split())[:500]
    if not 1 <= rating <= 5:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Поставьте оценку от 1 до 5 звёзд"})
        return
    conn = h.connect()
    try:
        b = _find_client_booking(h, conn, data)
        if not b:
            return
        if b["status"] != "completed" or booking_start(b) > datetime.now():
            h.send_json(HTTPStatus.CONFLICT, {"error": "Отзыв можно оставить после визита, когда мастер отметит его выполненным"})
            return
        try:
            conn.execute(
                """
                INSERT INTO reviews (booking_id, stylist_id, rating, text, client_name, service_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    b["id"],
                    b["stylist_id"],
                    rating,
                    text,
                    b["client_name"],
                    b["service_name"],
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            h.send_json(HTTPStatus.CONFLICT, {"error": "Отзыв по этой записи уже оставлен"})
            return
        if notify.enabled():
            st = conn.execute("SELECT name, telegram_chat_id FROM stylists WHERE id = ?", (b["stylist_id"],)).fetchone()
            notify.send(
                notify.booking_text(
                    "review",
                    {"stylist_name": st["name"], "rating": rating, "client_name": short_name(b["client_name"]), "text": text},
                ),
                st["telegram_chat_id"],
            )
        info = client_view(conn, b)
    finally:
        conn.close()
    h.send_json(HTTPStatus.CREATED, {"booking": info, "message": "Спасибо за отзыв!"})


# ====================================================================
# Кабинет мастера: профиль, услуги, фото, портфолио, выходные, отзывы
# ====================================================================


def private_profile(conn, stylist) -> dict:
    hours = scheduling.parse_work_hours(stylist["work_hours"])
    years = re.match(r"\d+", stylist["experience"] or "")
    return {
        "name": stylist["name"],
        "title": stylist["title"],
        "category": stylist["category"],
        "location": stylist["location"],
        "bio": stylist["bio"],
        "experience_years": int(years.group(0)) if years else 0,
        "work_start": scheduling.fmt_minutes(hours[0]),
        "work_end": scheduling.fmt_minutes(hours[1]),
        "whatsapp": stylist["whatsapp"],
        "instagram": stylist["instagram"],
        "telegram_chat_id": stylist["telegram_chat_id"],
        "telegram_enabled": bool(notify.TOKEN),
        "services": [
            dict(r)
            for r in conn.execute(
                "SELECT id, name, price, duration_min FROM services WHERE stylist_id = ? AND is_active = 1 ORDER BY id",
                (stylist["id"],),
            ).fetchall()
        ],
    }


@route("GET", r"/api/stylist/profile")
def stylist_profile(h, query):
    conn = h.connect()
    try:
        stylist = _require_stylist(h, conn)
        if not stylist:
            return
        profile = private_profile(conn, stylist)
        profile["portfolio"] = portfolio_list(conn, stylist["id"])
        profile["days_off"] = scheduling.upcoming_days_off(conn, stylist["id"], 120)
        rating, count = rating_summary(conn, stylist["id"])
        profile["rating"], profile["reviews_count"] = rating, count
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"profile": profile})


@route("PATCH", r"/api/stylist/profile")
def stylist_update_profile(h, query):
    data = h.read_json_body(max_bytes=6_000_000)
    if data is None:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректные данные или слишком большое фото"})
        return
    conn = h.connect()
    try:
        stylist = _require_stylist(h, conn)
        if not stylist:
            return
        try:
            fields = clean_profile(data, owner=False)
            services = clean_services(data["services"]) if "services" in data else None
            if data.get("photo"):
                save_photo(conn, stylist["id"], data["photo"])
        except ValueError as exc:
            h.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        apply_profile(conn, stylist["id"], fields)
        if services is not None:
            apply_services(conn, stylist["id"], services)
        conn.commit()
        stylist = conn.execute("SELECT * FROM stylists WHERE id = ?", (stylist["id"],)).fetchone()
        profile = private_profile(conn, stylist)
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"profile": profile, "message": "Профиль сохранён"})


@route("POST", r"/api/stylist/portfolio")
def stylist_add_portfolio(h, query):
    data = h.read_json_body(max_bytes=6_000_000)
    if not data or not data.get("photo"):
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Выберите фото работы"})
        return
    from app import decode_photo

    conn = h.connect()
    try:
        stylist = _require_stylist(h, conn)
        if not stylist:
            return
        count = conn.execute("SELECT COUNT(*) FROM stylist_portfolio WHERE stylist_id = ?", (stylist["id"],)).fetchone()[0]
        if count >= MAX_PORTFOLIO:
            h.send_json(HTTPStatus.CONFLICT, {"error": f"В портфолио не больше {MAX_PORTFOLIO} фото — удалите старое"})
            return
        try:
            mime, raw = decode_photo(str(data["photo"]))
        except ValueError as exc:
            h.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        caption = " ".join(str(data.get("caption", "") or "").split())[:80]
        conn.execute(
            "INSERT INTO stylist_portfolio (stylist_id, mime, data, caption, created_at) VALUES (?, ?, ?, ?, ?)",
            (stylist["id"], mime, raw, caption, datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
        items = portfolio_list(conn, stylist["id"])
    finally:
        conn.close()
    h.send_json(HTTPStatus.CREATED, {"items": items, "message": "Фото добавлено в портфолио"})


@route("DELETE", r"/api/stylist/portfolio/(\d+)")
def stylist_delete_portfolio(h, query, pid):
    conn = h.connect()
    try:
        stylist = _require_stylist(h, conn)
        if not stylist:
            return
        deleted = conn.execute(
            "DELETE FROM stylist_portfolio WHERE id = ? AND stylist_id = ?", (int(pid), stylist["id"])
        ).rowcount
        conn.commit()
        items = portfolio_list(conn, stylist["id"])
    finally:
        conn.close()
    if not deleted:
        h.send_json(HTTPStatus.NOT_FOUND, {"error": "Фото не найдено"})
        return
    h.send_json(HTTPStatus.OK, {"items": items})


@route("POST", r"/api/stylist/days-off")
def stylist_add_days_off(h, query):
    data = h.read_json_body() or {}
    try:
        d_from = date.fromisoformat(str(data.get("from", "")).strip())
        d_to = date.fromisoformat(str(data.get("to", "") or data.get("from", "")).strip())
    except ValueError:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Укажите даты выходных"})
        return
    if d_to < d_from:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Дата «по» раньше даты «с»"})
        return
    if d_from < date.today():
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Нельзя поставить выходной на прошедший день"})
        return
    if (d_to - d_from).days > 61:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Не больше 62 дней за раз"})
        return
    conn = h.connect()
    try:
        stylist = _require_stylist(h, conn)
        if not stylist:
            return
        day = d_from
        while day <= d_to:
            conn.execute("INSERT OR IGNORE INTO stylist_days_off (stylist_id, day) VALUES (?, ?)", (stylist["id"], day.isoformat()))
            day += timedelta(days=1)
        conn.commit()
        # записи, которые уже есть на эти дни, не отменяем молча — показываем мастеру
        conflicts = [
            dict(r)
            for r in conn.execute(
                """
                SELECT booking_code, booking_date, booking_time, client_name, client_phone, service_name
                FROM bookings WHERE stylist_id = ? AND status = 'confirmed' AND booking_date BETWEEN ? AND ?
                ORDER BY booking_date, booking_time
                """,
                (stylist["id"], d_from.isoformat(), d_to.isoformat()),
            ).fetchall()
        ]
        days = scheduling.upcoming_days_off(conn, stylist["id"], 120)
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"days_off": days, "conflicts": conflicts})


@route("DELETE", r"/api/stylist/days-off/(\d{4}-\d{2}-\d{2})")
def stylist_delete_day_off(h, query, day):
    conn = h.connect()
    try:
        stylist = _require_stylist(h, conn)
        if not stylist:
            return
        conn.execute("DELETE FROM stylist_days_off WHERE stylist_id = ? AND day = ?", (stylist["id"], day))
        conn.commit()
        days = scheduling.upcoming_days_off(conn, stylist["id"], 120)
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"days_off": days})


@route("GET", r"/api/stylist/reviews")
def stylist_reviews(h, query):
    conn = h.connect()
    try:
        stylist = _require_stylist(h, conn)
        if not stylist:
            return
        rows = conn.execute(
            "SELECT rating, text, client_name, service_name, created_at FROM reviews WHERE stylist_id = ? ORDER BY id DESC",
            (stylist["id"],),
        ).fetchall()
        rating, count = rating_summary(conn, stylist["id"])
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"rating": rating, "count": count, "reviews": [dict(r) for r in rows]})


# ====================================================================
# Владелец: мастера, PIN, настройки, Excel
# ====================================================================


@route("GET", r"/api/owner/stylists/(\d+)")
def owner_get_stylist(h, query, sid):
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        stylist = conn.execute("SELECT * FROM stylists WHERE id = ?", (int(sid),)).fetchone()
        if not stylist:
            h.send_json(HTTPStatus.NOT_FOUND, {"error": "Мастер не найден"})
            return
        profile = private_profile(conn, stylist)
        profile.pop("telegram_chat_id", None)
        profile["username"] = stylist["username"]
        profile["is_active"] = bool(stylist["is_active"])
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"profile": profile})


@route("PATCH", r"/api/owner/stylists/(\d+)")
def owner_update_stylist(h, query, sid):
    data = h.read_json_body(max_bytes=6_000_000)
    if data is None:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректные данные или слишком большое фото"})
        return
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        current = conn.execute("SELECT category FROM stylists WHERE id = ?", (int(sid),)).fetchone()
        if not current:
            h.send_json(HTTPStatus.NOT_FOUND, {"error": "Мастер не найден"})
            return
        try:
            fields = clean_profile(data, owner=True)
            # рубрика не менялась — оставляем её собственное название (например «Макияж и причёски»)
            if fields.get("category") == current["category"]:
                fields.pop("category")
                fields.pop("category_label")
            services = clean_services(data["services"]) if "services" in data else None
            if data.get("photo"):
                save_photo(conn, int(sid), data["photo"])
        except ValueError as exc:
            h.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        apply_profile(conn, int(sid), fields)
        if services is not None:
            apply_services(conn, int(sid), services)
        conn.commit()
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"ok": True, "message": "Данные мастера сохранены"})


@route("DELETE", r"/api/owner/stylists/(\d+)")
def owner_archive_stylist(h, query, sid):
    """Мастер уходит в архив: пропадает с сайта и не может войти; история и отчёты сохраняются."""
    force = (query.get("force", [""])[0] or "") == "1"
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        stylist = conn.execute("SELECT id, name FROM stylists WHERE id = ?", (int(sid),)).fetchone()
        if not stylist:
            h.send_json(HTTPStatus.NOT_FOUND, {"error": "Мастер не найден"})
            return
        upcoming = conn.execute(
            "SELECT COUNT(*) FROM bookings WHERE stylist_id = ? AND status = 'confirmed' AND booking_date >= ?",
            (stylist["id"], date.today().isoformat()),
        ).fetchone()[0]
        if upcoming and not force:
            h.send_json(
                HTTPStatus.CONFLICT,
                {"error": f"У мастера {upcoming} предстоящих записей. Удалить и отменить их?", "upcoming": upcoming},
            )
            return
        if upcoming:
            conn.execute(
                """
                UPDATE bookings SET status = 'cancelled', cancelled_by = 'salon'
                WHERE stylist_id = ? AND status = 'confirmed' AND booking_date >= ?
                """,
                (stylist["id"], date.today().isoformat()),
            )
        conn.execute("UPDATE stylists SET is_active = 0 WHERE id = ?", (stylist["id"],))
        conn.execute("DELETE FROM sessions WHERE stylist_id = ?", (stylist["id"],))
        conn.commit()
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"ok": True, "cancelled": upcoming, "message": f"{stylist['name']} убран(а) с сайта"})


@route("POST", r"/api/owner/stylists/(\d+)/restore")
def owner_restore_stylist(h, query, sid):
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        changed = conn.execute("UPDATE stylists SET is_active = 1 WHERE id = ?", (int(sid),)).rowcount
        conn.commit()
    finally:
        conn.close()
    if not changed:
        h.send_json(HTTPStatus.NOT_FOUND, {"error": "Мастер не найден"})
        return
    h.send_json(HTTPStatus.OK, {"ok": True, "message": "Мастер снова на сайте"})


@route("POST", r"/api/owner/stylists/(\d+)/pin")
def owner_reset_pin(h, query, sid):
    from app import hash_pin, weak_pin_reason

    data = h.read_json_body() or {}
    pin = str(data.get("pin", "") or "").strip()
    if pin:
        if not re.fullmatch(r"\d{4}", pin):
            h.send_json(HTTPStatus.BAD_REQUEST, {"error": "PIN должен состоять из 4 цифр"})
            return
        weak = weak_pin_reason(pin)
        if weak:
            h.send_json(HTTPStatus.BAD_REQUEST, {"error": weak})
            return
    else:
        pin = random_pin()
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        stylist = conn.execute("SELECT id, username, name FROM stylists WHERE id = ?", (int(sid),)).fetchone()
        if not stylist:
            h.send_json(HTTPStatus.NOT_FOUND, {"error": "Мастер не найден"})
            return
        conn.execute("UPDATE stylists SET pin_hash = ? WHERE id = ?", (hash_pin(pin), stylist["id"]))
        conn.execute("DELETE FROM sessions WHERE stylist_id = ?", (stylist["id"],))
        conn.commit()
    finally:
        conn.close()
    h.account_guard.succeeded(("stylist", stylist["username"]))  # снимаем общую блокировку аккаунта
    h.send_json(
        HTTPStatus.OK,
        {"ok": True, "username": stylist["username"], "pin": pin, "message": f"Новый PIN для {stylist['name']}: {pin}"},
    )


def _int_in(data: dict, key: str, lo: int, hi: int, label: str) -> int:
    try:
        value = int(data.get(key))
    except (TypeError, ValueError):
        raise ValueError(f"{label}: укажите число") from None
    if not lo <= value <= hi:
        raise ValueError(f"{label}: от {lo} до {hi}")
    return value


def clean_settings(data: dict, current: dict) -> dict:
    s = dict(current)
    if "loyalty_enabled" in data:
        s["loyalty_enabled"] = bool(data["loyalty_enabled"])
    if "loyalty_every" in data:
        s["loyalty_every"] = _int_in(data, "loyalty_every", 2, 20, "Каждый N-й визит")
    if "loyalty_percent" in data:
        s["loyalty_percent"] = _int_in(data, "loyalty_percent", 1, 50, "Скидка постоянным")
    if "promo_enabled" in data:
        s["promo_enabled"] = bool(data["promo_enabled"])
    if "promo_percent" in data:
        s["promo_percent"] = _int_in(data, "promo_percent", 1, 50, "Скидка в тихие часы")
    if "promo_days" in data:
        days = data["promo_days"]
        if not isinstance(days, list) or not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
            raise ValueError("Дни недели для скидки указаны неверно")
        s["promo_days"] = sorted(set(days))
    if "promo_from" in data or "promo_to" in data:
        p_from = str(data.get("promo_from", s["promo_from"])).strip()
        p_to = str(data.get("promo_to", s["promo_to"])).strip()
        if not HOURS_RE.match(p_from) or not HOURS_RE.match(p_to) or p_from >= p_to:
            raise ValueError("Тихие часы: начало должно быть раньше конца")
        s["promo_from"], s["promo_to"] = p_from, p_to
    if "phone" in data:
        phone = " ".join(str(data.get("phone") or "").split())[:30]
        if phone and len(phone_digits(phone)) < 10:
            raise ValueError("Телефон салона укажите полностью")
        s["phone"] = phone
    contacts = clean_profile(
        {k: data[k] for k in ("whatsapp", "instagram") if k in data}, owner=True
    )
    s.update(contacts)
    if "address" in data:
        s["address"] = " ".join(str(data.get("address") or "").split())[:160]
    return s


@route("GET", r"/api/owner/settings")
def owner_get_settings(h, query):
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        settings = load_settings(conn)
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"settings": settings, "telegram_enabled": bool(notify.TOKEN)})


@route("PUT", r"/api/owner/settings")
def owner_save_settings(h, query):
    data = h.read_json_body() or {}
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        try:
            settings = clean_settings(data, load_settings(conn))
        except ValueError as exc:
            h.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        save_settings(conn, settings)
        conn.commit()
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"settings": settings, "message": "Настройки сохранены"})


# ---------- Модерация вопросов FAQ ----------


def faq_dict(r) -> dict:
    return {
        "id": r["id"],
        "question": r["question"],
        "answer": r["answer"],
        "topic": r["topic"],
        "asked_by": r["asked_by"],
        "is_answered": bool(r["is_answered"]),
        "created_at": r["created_at"],
    }


@route("GET", r"/api/owner/faqs")
def owner_list_faqs(h, query):
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        rows = conn.execute("SELECT * FROM faqs ORDER BY is_answered ASC, id DESC").fetchall()
    finally:
        conn.close()
    h.send_json(HTTPStatus.OK, {"faqs": [faq_dict(r) for r in rows]})


@route("PATCH", r"/api/owner/faqs/(\d+)")
def owner_answer_faq(h, query, fid):
    """Ответ салона; publish=true — вопрос с ответом появляется на сайте, false — скрывается."""
    data = h.read_json_body(max_bytes=20_000) or {}
    answer = " ".join(str(data.get("answer", "") or "").split())
    publish = bool(data.get("publish", True))
    if publish and len(answer) < 2:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Напишите ответ, прежде чем публиковать"})
        return
    if len(answer) > 2000:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Ответ слишком длинный (максимум 2000 символов)"})
        return
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        changed = conn.execute(
            "UPDATE faqs SET answer = ?, is_answered = ? WHERE id = ?", (answer, 1 if publish else 0, int(fid))
        ).rowcount
        conn.commit()
    finally:
        conn.close()
    if not changed:
        h.send_json(HTTPStatus.NOT_FOUND, {"error": "Вопрос не найден"})
        return
    h.send_json(HTTPStatus.OK, {"ok": True, "message": "Опубликовано на сайте" if publish else "Скрыто с сайта"})


@route("DELETE", r"/api/owner/faqs/(\d+)")
def owner_delete_faq(h, query, fid):
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        deleted = conn.execute("DELETE FROM faqs WHERE id = ?", (int(fid),)).rowcount
        conn.commit()
    finally:
        conn.close()
    if not deleted:
        h.send_json(HTTPStatus.NOT_FOUND, {"error": "Вопрос не найден"})
        return
    h.send_json(HTTPStatus.OK, {"ok": True})


@route("POST", r"/api/owner/clients/forget")
def owner_forget_client(h, query):
    """Удаление данных клиента по его просьбе: имя и телефон стираются из всех записей и отзывов.

    Суммы и даты визитов остаются (нужны для отчётов), но больше не связаны с человеком.
    Предстоящие записи клиента отменяются.
    """
    data = h.read_json_body(max_bytes=2_000) or {}
    key = scheduling.phone_digits(data.get("phone", ""))
    if len(key) != 10:
        h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Укажите телефон клиента полностью"})
        return
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        rows = conn.execute("SELECT id, client_phone, status, booking_date FROM bookings").fetchall()
        ids = [r["id"] for r in rows if scheduling.phone_digits(r["client_phone"]) == key]
        if not ids:
            h.send_json(HTTPStatus.NOT_FOUND, {"error": "Записей с этим номером нет"})
            return
        marks = ",".join("?" * len(ids))
        today = date.today().isoformat()
        cancelled = conn.execute(
            f"""UPDATE bookings SET status = 'cancelled', cancelled_by = 'salon'
                WHERE id IN ({marks}) AND status = 'confirmed' AND booking_date >= ?""",
            (*ids, today),
        ).rowcount
        conn.execute(
            f"UPDATE bookings SET client_name = 'Клиент удалён', client_phone = '', note = '' WHERE id IN ({marks})",
            ids,
        )
        conn.execute(f"UPDATE reviews SET client_name = 'Гость' WHERE booking_id IN ({marks})", ids)
        conn.commit()
    finally:
        conn.close()
    h.send_json(
        HTTPStatus.OK,
        {
            "ok": True,
            "bookings": len(ids),
            "cancelled": cancelled,
            "message": f"Данные клиента удалены из {len(ids)} записей" + (f", отменено предстоящих: {cancelled}" if cancelled else ""),
        },
    )


STATUS_RU = {"confirmed": "Принято", "completed": "Выполнено", "cancelled": "Отменено"}


@route("GET", r"/api/owner/export\.xlsx")
def owner_export(h, query):
    d_from = (query.get("from", [""])[0] or "").strip() or "0000-01-01"
    d_to = (query.get("to", [""])[0] or "").strip() or "9999-12-31"
    for value in (d_from, d_to):
        if value not in ("0000-01-01", "9999-12-31"):
            try:
                date.fromisoformat(value)
            except ValueError:
                h.send_json(HTTPStatus.BAD_REQUEST, {"error": "Неверный формат даты (YYYY-MM-DD)"})
                return
    conn = h.connect()
    try:
        if not _require_owner(h, conn):
            return
        stylists = conn.execute("SELECT id, name, title, is_active FROM stylists ORDER BY id").fetchall()
        names = {s["id"]: s["name"] for s in stylists}
        bookings = conn.execute(
            """
            SELECT * FROM bookings WHERE booking_date BETWEEN ? AND ?
            ORDER BY booking_date, booking_time
            """,
            (d_from, d_to),
        ).fetchall()
        expenses = conn.execute(
            "SELECT * FROM expenses WHERE expense_date BETWEEN ? AND ? ORDER BY expense_date",
            (d_from, d_to),
        ).fetchall()
        ratings = {s["id"]: rating_summary(conn, s["id"]) for s in stylists}
    finally:
        conn.close()

    rows_b = [["Дата", "Время", "Код", "Мастер", "Услуга", "Мин", "Цена", "Скидка %", "Итого ₸", "Клиент", "Телефон", "Статус"]]
    for b in bookings:
        status = STATUS_RU.get(b["status"], b["status"])
        if b["status"] == "cancelled" and b["cancelled_by"] == "client":
            status += " (клиент)"
        rows_b.append(
            [
                b["booking_date"],
                b["booking_time"],
                b["booking_code"],
                names.get(b["stylist_id"], ""),
                b["service_name"],
                b["duration_min"],
                b["base_price"] if b["base_price"] is not None else b["price"],
                b["discount_pct"],
                b["price"],
                b["client_name"],
                b["client_phone"],
                status,
            ]
        )

    per = {s["id"]: {"visits": 0, "revenue": 0, "upcoming": 0, "cancelled": 0, "expenses": 0} for s in stylists}
    for b in bookings:
        row = per.get(b["stylist_id"])
        if row is None:
            continue
        if b["status"] == "completed":
            row["visits"] += 1
            row["revenue"] += b["price"]
        elif b["status"] == "confirmed":
            row["upcoming"] += 1
        else:
            row["cancelled"] += 1
    for e in expenses:
        if e["stylist_id"] in per:
            per[e["stylist_id"]]["expenses"] += e["amount"]
    rows_s = [["Мастер", "Должность", "Визиты", "Доход ₸", "Расходы ₸", "Прибыль ₸", "Ожидается записей", "Отмены", "Рейтинг", "Отзывов", "На сайте"]]
    for s in stylists:
        r = per[s["id"]]
        rating, count = ratings[s["id"]]
        rows_s.append(
            [
                s["name"],
                s["title"],
                r["visits"],
                r["revenue"],
                r["expenses"],
                r["revenue"] - r["expenses"],
                r["upcoming"],
                r["cancelled"],
                rating if count else "",
                count,
                bool(s["is_active"]),
            ]
        )
    total = ["ИТОГО", "", sum(r[2] for r in rows_s[1:]), sum(r[3] for r in rows_s[1:]), sum(r[4] for r in rows_s[1:]),
             sum(r[5] for r in rows_s[1:]), sum(r[6] for r in rows_s[1:]), sum(r[7] for r in rows_s[1:]), "", "", ""]
    rows_s.append(total)

    rows_e = [["Дата", "Мастер", "Название", "Категория", "Сумма ₸", "Комментарий"]]
    for e in expenses:
        rows_e.append([e["expense_date"], names.get(e["stylist_id"], ""), e["title"], e["category"], e["amount"], e["note"]])

    data = build_xlsx(
        [
            ("Мастера", rows_s, [24, 30, 9, 12, 12, 12, 10, 9, 9, 9, 9]),
            ("Записи", rows_b, [12, 8, 11, 22, 34, 6, 10, 9, 10, 20, 18, 16]),
            ("Расходы", rows_e, [12, 22, 30, 14, 12, 30]),
        ]
    )
    label = "all" if d_from == "0000-01-01" and d_to == "9999-12-31" else f"{d_from}_{d_to}".replace("0000-01-01", "start").replace("9999-12-31", "now")
    send_bytes(
        h,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        data,
        filename=f"sayram-report-{label}.xlsx",
    )
