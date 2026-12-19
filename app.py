import base64
import binascii
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# при запуске «python app.py» модуль называется __main__ — даём ему имя app,
# чтобы features.py использовал этот же модуль, а не загружал копию
sys.modules.setdefault("app", sys.modules[__name__])

import features  # noqa: E402
import notify  # noqa: E402
import scheduling  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
# встроенные фото мастеров лежат вне static/ — по прямой ссылке их не открыть,
# а значит, имя файла (логин мастера) не светится на сайте
PHOTOS_DIR = BASE_DIR / "photos"
DEFAULT_DB_PATH = BASE_DIR / "sayram_stylists.db"
BACKUP_DIR = BASE_DIR / "backups"
KEEP_BACKUPS = 20


def load_env_file(path: Path) -> None:
    """Читает KEY=VALUE из .env (файл не попадает в git). Переменные окружения важнее."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file(BASE_DIR / ".env")
notify.reload_config()  # токен Telegram мог прийти из .env

# PIN салона (владелец) — только из окружения или .env, в коде его нет.
# Без него сервер не запускается (см. main).
OWNER_PIN = os.environ.get("SALON_OWNER_PIN", "").strip()
MIN_OWNER_PIN_LEN = 6

# Срок жизни входа
STYLIST_SESSION_DAYS = 30
OWNER_SESSION_DAYS = 7

# Рубрики, в которые владелец может добавить нового мастера
STYLIST_CATEGORIES = {
    "women": "Женский стилист",
    "makeup": "Макияж и брови",
    "color": "Окрашивание и кератин",
    "bridal": "Свадебный образ",
}
USERNAME_RE = re.compile(r"^[a-z0-9_]{3,20}$")
HOURS_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_PHOTO_BYTES = 3 * 1024 * 1024

# Часы для аналитики («популярные часы»). Сама запись идёт по сетке 30 минут
# с учётом длительности услуги и рабочих часов мастера — см. scheduling.py.
TIME_SLOTS = [f"{h:02d}:00" for h in range(9, 20)]
WORK_DAY_MINUTES = 11 * 60

SEED_STYLISTS = [
    {
        "username": "iroda",
        "name": "Ирода стилист",
        "title": "Визажист и стилист по причёскам",
        "category": "makeup",
        "category_label": "Макияж и причёски",
        "location": "Центр Сайрама, ул. Ибрагим Ата 18",
        "experience": "7 лет опыта",
        "rating": 4.9,
        "reviews_count": 148,
        "work_hours": "09:00 – 20:00",
        "bio": "Красота, косметика и уход. Создам красоту: профессиональный макияж, причёски и полировка волос.",
        "accent": "#db2777",
        "initials": "ИС",
        "is_available": 1,
        "services": [
            ("Профессиональный макияж", 12000, 60),
            ("Вечерняя и праздничная причёска", 10000, 60),
            ("Полировка волос (уход и гладкость)", 6000, 45),
            ("Полный образ (макияж + причёска)", 20000, 110),
        ],
    },
    {
        "username": "shabnam",
        "name": "Shabnam Beauty House",
        "title": "Салон красоты • Услуги для женщин",
        "category": "women",
        "category_label": "Салон красоты",
        "location": "Сайрам",
        "experience": "9 лет опыта",
        "rating": 5.0,
        "reviews_count": 214,
        "work_hours": "09:00 – 19:00",
        "bio": "Красота, косметика и уход за собой. Лучшие мастера Сайрама — услуги для женщин: причёска, макияж, полировка, кератин, окрашивание, маникюр, наращивание ресниц и шугаринг.",
        "accent": "#d97757",
        "initials": "SB",
        "is_available": 1,
        "services": [
            ("Причёска и макияж", 15000, 90),
            ("Полировка волос / Кератин", 12000, 90),
            ("Окрашивание волос", 18000, 120),
            ("Маникюр", 5000, 60),
            ("Наращивание ресниц", 10000, 90),
            ("Шугаринг", 4500, 45),
        ],
    },
    {
        "username": "manzura",
        "name": "Манзура Рахманбердиевна",
        "title": "Визажист и преподаватель визажа",
        "category": "makeup",
        "category_label": "Макияж и обучение",
        "location": "Сайрам",
        "experience": "6 лет опыта",
        "rating": 4.9,
        "reviews_count": 119,
        "work_hours": "09:00 – 20:00",
        "bio": "Создаю самые красивые образы. Профессиональный макияж и обучение визажу — множество довольных клиентов и учениц.",
        "accent": "#e11d48",
        "initials": "МР",
        "is_available": 1,
        "services": [
            ("Вечерний и праздничный макияж", 12000, 60),
            ("Свадебный образ", 18000, 90),
            ("Дневной / Nude макияж", 9000, 50),
            ("Индивидуальное обучение визажу", 35000, 180),
        ],
    },
    {
        "username": "dilnoza",
        "name": "Дилноза Каримова",
        "title": "Колорист и женский стилист",
        "category": "color",
        "category_label": "Окрашивание и кератин",
        "location": "Карамуртская дорога 14, студия «Айнур»",
        "experience": "8 лет опыта",
        "rating": 4.9,
        "reviews_count": 176,
        "work_hours": "09:30 – 19:30",
        "bio": "Эксперт по техникам AirTouch, балаяж, сложным переходам цвета и женским модельным стрижкам.",
        "accent": "#9333ea",
        "initials": "ДК",
        "is_available": 1,
        "services": [
            ("Окрашивание AirTouch / Балаяж", 25000, 180),
            ("Однотонное окрашивание волос", 12000, 90),
            ("Женская модельная стрижка", 6000, 45),
            ("Укладка и придание блеска", 5500, 40),
        ],
    },
    {
        "username": "shahzoda",
        "name": "Шахзода Рахимова",
        "title": "Мастер кератина и восстановления",
        "category": "color",
        "category_label": "Окрашивание и кератин",
        "location": "Центр Сайрама, аллея Молодёжи 5",
        "experience": "5 лет опыта",
        "rating": 4.9,
        "reviews_count": 98,
        "work_hours": "10:00 – 19:00",
        "bio": "Восстановление повреждённых волос, бразильское кератиновое выпрямление, ботокс и нанопластика.",
        "accent": "#059669",
        "initials": "ШР",
        "is_available": 1,
        "services": [
            ("Бразильское кератиновое выпрямление", 22000, 150),
            ("Ботокс для волос (глубокое питание)", 16000, 110),
            ("Нанопластика волос", 24000, 160),
            ("Ровный срез кончиков + SPA-маска", 5000, 40),
        ],
    },
    {
        "username": "nilufar",
        "name": "Нилуфар Содикова",
        "title": "Профессиональный визажист",
        "category": "makeup",
        "category_label": "Макияж и брови",
        "location": "ул. Ибрагим Ата 64, дом красоты «Нур»",
        "experience": "7 лет опыта",
        "rating": 4.9,
        "reviews_count": 165,
        "work_hours": "09:00 – 19:00",
        "bio": "Стойкий вечерний, свадебный и естественный Nude-макияж. Используется только оригинальная косметика.",
        "accent": "#db2777",
        "initials": "НС",
        "is_available": 1,
        "services": [
            ("Вечерний и свадебный макияж", 14000, 75),
            ("Дневной естественный (Nude) макияж", 9000, 50),
            ("Экспресс-образ (макияж + локоны)", 18000, 90),
            ("Макияж на проводы невесты", 16000, 80),
        ],
    },
    {
        "username": "gulbahor",
        "name": "Гулбахор Эргашева",
        "title": "Архитектор бровей и лэшмейкер",
        "category": "makeup",
        "category_label": "Макияж и брови",
        "location": "ул. Амира Темура 11, 2-й этаж",
        "experience": "5 лет опыта",
        "rating": 4.9,
        "reviews_count": 112,
        "work_hours": "09:00 – 18:30",
        "bio": "Подбор формы бровей по чертам лица, долговременная укладка, окрашивание хной/краской и Velvet-ресницы.",
        "accent": "#e11d48",
        "initials": "ГЭ",
        "is_available": 1,
        "services": [
            ("Ламинирование бровей + окрашивание", 7000, 50),
            ("Коррекция бровей (нить / пинцет)", 3000, 25),
            ("Ламинирование ресниц (Velvet)", 8500, 60),
            ("Наращивание ресниц (2D / 3D)", 11000, 90),
        ],
    },
    {
        "username": "zuhra",
        "name": "Зухра Юлдашева",
        "title": "Стилист по длинным волосам и косам",
        "category": "women",
        "category_label": "Женский стилист",
        "location": "Центр Сайрама, напротив Дома культуры",
        "experience": "6 лет опыта",
        "rating": 4.9,
        "reviews_count": 127,
        "work_hours": "09:00 – 19:00",
        "bio": "Объёмные локоны, современные и национальные плетения, а также стрижки каскад и каре.",
        "accent": "#7c3aed",
        "initials": "ЗЮ",
        "is_available": 1,
        "services": [
            ("Голливудские локоны и волны", 8000, 55),
            ("Афро-косы и сложные плетения", 11000, 80),
            ("Причёска на выпускной вечер", 10000, 60),
            ("Женская стрижка (каскад / каре)", 5500, 45),
        ],
    },
]

SEED_FAQS = [
    (
        "Как работает онлайн-запись? Подтверждается ли она сразу, если мастер свободен?",
        "Да! Вы выбираете стилиста, услугу, дату и свободное время. Если мастер свободен и открыт для приёма, система автоматически подтверждает запись со статусом «Принято» и выдаёт вам талон с кодом.",
        "Все стилисты",
    ),
    (
        "Может ли один стилист увидеть клиентов другого стилиста?",
        "Нет, это полностью исключено. Каждый стилист входит в свой личный кабинет по индивидуальному логину и PIN-коду. На уровне сервера каждый мастер получает список только своих клиентов — имена, телефоны и записи других мастеров полностью скрыты.",
        "Конфиденциальность",
    ),
    (
        "Что делать, если нужное мне время уже занято?",
        "Занятые часы отмечены статусом «Занято» и недоступны для выбора. Вы можете выбрать другое свободное окно у этого мастера или включить фильтр «Сейчас свободны», чтобы найти свободного стилиста прямо сейчас.",
        "Порядок записи",
    ),
    (
        "Цены указаны окончательные? Не будет ли скрытых доплат?",
        "Основные цены на все услуги указаны точно в тенге (₸). Если у вас очень длинные или густые волосы (например, при кератине или сложном окрашивании), мастер заранее согласует стоимость перед процедурой.",
        "Цены и оплата",
    ),
    (
        "Как можно оплатить услугу?",
        "Оплата производится после оказания услуги непосредственно в салоне — наличными или через Kaspi Gold / QR. На сайте предоплата не списывается.",
        "Цены и оплата",
    ),
    (
        "Как контролируется чистота и стерилизация инструментов?",
        "Все стилисты платформы SAYRAM STYLE обрабатывают ножницы, расчёски и насадки дезинфицирующими средствами и сухожаровым стерилизатором после каждого клиента.",
        "Качество и гигиена",
    ),
    (
        "Есть ли выезд на дом или на свадьбу по Сайраму?",
        "Да! Например, Ирода стилист выезжает по Сайраму и ближайшим махаллям по предварительной договорённости.",
        "Спец-услуги",
    ),
]

FAQ_TOPICS = {"Общий вопрос", "Порядок записи", "Цены и оплата", "Выезд на дом", "Конфиденциальность"}

OLD_FAQ_TRIP_ANSWER = 'Да! Например, Ирода стилист и Бекзод (мужской барбер) выезжают по Сайраму и ближайшим махаллям по предварительной договорённости.'
FAQ_TRIP_ANSWER = 'Да! Например, Ирода стилист выезжает по Сайраму и ближайшим махаллям по предварительной договорённости.'


def hash_pin(pin: str, salt: str | None = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"{salt}${digest}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        salt, expected = stored.split("$", 1)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return hmac.compare_digest(candidate, expected)


def get_connection(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS app_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS stylists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                pin_hash TEXT NOT NULL,
                name TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                category_label TEXT NOT NULL,
                location TEXT NOT NULL,
                experience TEXT NOT NULL,
                rating REAL NOT NULL,
                reviews_count INTEGER NOT NULL,
                work_hours TEXT NOT NULL,
                bio TEXT NOT NULL,
                accent TEXT NOT NULL,
                initials TEXT NOT NULL,
                is_available INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS services (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stylist_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                price INTEGER NOT NULL,
                duration_min INTEGER NOT NULL,
                FOREIGN KEY (stylist_id) REFERENCES stylists(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_code TEXT UNIQUE NOT NULL,
                stylist_id INTEGER NOT NULL,
                service_id INTEGER NOT NULL,
                service_name TEXT NOT NULL,
                price INTEGER NOT NULL,
                client_name TEXT NOT NULL,
                client_phone TEXT NOT NULL,
                booking_date TEXT NOT NULL,
                booking_time TEXT NOT NULL,
                note TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'confirmed',
                created_at TEXT NOT NULL,
                FOREIGN KEY (stylist_id) REFERENCES stylists(id) ON DELETE CASCADE,
                FOREIGN KEY (service_id) REFERENCES services(id) ON DELETE CASCADE
            );

            CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_active_slot
            ON bookings(stylist_id, booking_date, booking_time)
            WHERE status IN ('confirmed', 'completed');

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                stylist_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (stylist_id) REFERENCES stylists(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS faqs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                topic TEXT NOT NULL DEFAULT 'Общий вопрос',
                asked_by TEXT DEFAULT 'Админ',
                is_answered INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS owner_sessions (
                token TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stylist_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Материалы',
                amount INTEGER NOT NULL,
                expense_date TEXT NOT NULL,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (stylist_id) REFERENCES stylists(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS stylist_photos (
                stylist_id INTEGER PRIMARY KEY,
                mime TEXT NOT NULL,
                data BLOB NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (stylist_id) REFERENCES stylists(id) ON DELETE CASCADE
            );
            """
        )
        current = schema_version(conn)
        has_data = conn.execute("SELECT (SELECT COUNT(*) FROM stylists) + (SELECT COUNT(*) FROM bookings)").fetchone()[0]
        if current < SCHEMA_VERSION and has_data:
            # перед любым изменением структуры — копия базы
            backup_db(db_path, f"before-v{SCHEMA_VERSION}")

        if current < 1:
            # Рубрика «Мужской барбер» убрана (однократно): удаляем барберов вместе с их записями
            # (ON DELETE CASCADE) и правим тексты FAQ.
            conn.execute("DELETE FROM stylists WHERE category = 'barber'")
            conn.execute("UPDATE faqs SET answer = ? WHERE answer = ?", (FAQ_TRIP_ANSWER, OLD_FAQ_TRIP_ANSWER))
            conn.execute(
                "UPDATE faqs SET answer = REPLACE(answer, 'Все барберы и стилисты', 'Все стилисты') "
                "WHERE answer LIKE 'Все барберы и стилисты%'"
            )
        # добавление колонок и таблиц — безопасно повторять, данные не удаляются
        features.migrate(conn)

        conn.execute(
            "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
        )
        # старый механизм «seed_version» стирал всю базу — больше не используется
        conn.execute("DELETE FROM app_meta WHERE key = 'seed_version'")

        # FAQ — это содержимое сайта, а не демо: добавляем, только если список пуст
        faq_count = conn.execute("SELECT COUNT(*) FROM faqs").fetchone()[0]
        if faq_count == 0:
            now_iso = datetime.now().isoformat(timespec="seconds")
            for q, a, topic in SEED_FAQS:
                conn.execute(
                    "INSERT INTO faqs (question, answer, topic, asked_by, is_answered, created_at) VALUES (?, ?, ?, 'SAYRAM STYLE', 1, ?)",
                    (q, a, topic, now_iso),
                )

        # просроченные входы больше не нужны
        conn.execute(
            "DELETE FROM sessions WHERE created_at < ?",
            ((datetime.now() - timedelta(days=STYLIST_SESSION_DAYS)).isoformat(timespec="seconds"),),
        )
        conn.execute(
            "DELETE FROM owner_sessions WHERE created_at < ?",
            ((datetime.now() - timedelta(days=OWNER_SESSION_DAYS)).isoformat(timespec="seconds"),),
        )
        conn.commit()
    finally:
        conn.close()


SCHEMA_VERSION = 3


def schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM app_meta WHERE key = 'schema_version'").fetchone()
    try:
        return int(row["value"]) if row else 0
    except ValueError:
        return 0


def backup_db(db_path: Path, reason: str = "manual") -> Path | None:
    """Копия базы в backups/ (средствами SQLite — корректно даже при работающем сервере)."""
    db_path = Path(db_path)
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return None
    folder = db_path.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"{db_path.stem}-{datetime.now():%Y%m%d-%H%M%S}-{reason}.db"
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    old = sorted(folder.glob(f"{db_path.stem}-*.db"))
    for extra in old[:-KEEP_BACKUPS]:
        extra.unlink(missing_ok=True)
    return target


def random_pin() -> str:
    while True:
        pin = f"{secrets.randbelow(10000):04d}"
        if not weak_pin_reason(pin):
            return pin


def seed_demo(db_path: Path = DEFAULT_DB_PATH, pins: dict | None = None) -> dict:
    """Демо-мастера и 3 демо-записи. Только отдельной командой и только в пустую базу.

    Возвращает {логин: PIN}. PIN случайные, если не переданы явно (тесты).
    """
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        if conn.execute("SELECT COUNT(*) FROM stylists").fetchone()[0]:
            raise RuntimeError("В базе уже есть мастера — демо-данные добавляются только в пустую базу")
        created = {}
        stylist_ids = {}
        for item in SEED_STYLISTS:
            pin = (pins or {}).get(item["username"]) or random_pin()
            created[item["username"]] = pin
            cur = conn.execute(
                """
                INSERT INTO stylists (
                    username, pin_hash, name, title, category, category_label,
                    location, experience, rating, reviews_count, work_hours,
                    bio, accent, initials, is_available
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?)
                """,
                (
                    item["username"],
                    hash_pin(pin),
                    item["name"],
                    item["title"],
                    item["category"],
                    item["category_label"],
                    item["location"],
                    item["experience"],
                    item["work_hours"],
                    item["bio"],
                    item["accent"],
                    item["initials"],
                    item["is_available"],
                ),
            )
            sid = cur.lastrowid
            stylist_ids[item["username"]] = sid
            for svc_name, price, duration in item["services"]:
                conn.execute(
                    "INSERT INTO services (stylist_id, name, price, duration_min) VALUES (?, ?, ?, ?)",
                    (sid, svc_name, price, duration),
                )

        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        now_iso = datetime.now().isoformat(timespec="seconds")

        def add_seed_booking(uname: str, time_slot: str, client_name: str, phone: str, note: str, code: str):
            sid = stylist_ids[uname]
            svc = conn.execute(
                "SELECT id, name, price, duration_min FROM services WHERE stylist_id = ? ORDER BY id LIMIT 1",
                (sid,),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO bookings (
                    booking_code, stylist_id, service_id, service_name, price, base_price, duration_min,
                    client_name, client_phone, booking_date, booking_time, note, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?)
                """,
                (
                    code, sid, svc["id"], svc["name"], svc["price"], svc["price"], svc["duration_min"],
                    client_name, phone, tomorrow, time_slot, note, now_iso,
                ),
            )

        # демо-клиенты вымышленные
        add_seed_booking("iroda", "11:00", "Малика Каримова", "+7 701 000 00 01", "Макияж и причёска на вечер", "SYR-1041")
        add_seed_booking("shabnam", "14:00", "Малика Рустамова", "+7 701 000 00 02", "Маникюр и укладка", "SYR-1042")
        add_seed_booking("dilnoza", "12:00", "Севара Норматова", "+7 701 000 00 03", "Натуральный шоколадный оттенок", "SYR-1043")
        conn.commit()
    finally:
        conn.close()
    return created


def reset_all_pins(db_path: Path = DEFAULT_DB_PATH) -> dict:
    """Новые случайные PIN всем мастерам; все входы в кабинеты закрываются."""
    conn = get_connection(db_path)
    try:
        result = {}
        for row in conn.execute("SELECT id, username FROM stylists ORDER BY id").fetchall():
            pin = random_pin()
            conn.execute("UPDATE stylists SET pin_hash = ? WHERE id = ?", (hash_pin(pin), row["id"]))
            result[row["username"]] = pin
        conn.execute("DELETE FROM sessions")
        conn.commit()
    finally:
        conn.close()
    return result


def stylist_row_to_public_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    services = conn.execute(
        "SELECT id, name, price, duration_min FROM services WHERE stylist_id = ? AND is_active = 1 ORDER BY id",
        (row["id"],),
    ).fetchall()
    # свободные окна сегодня — для самой короткой услуги мастера
    shortest = min((s["duration_min"] for s in services), default=60)
    today_plan = scheduling.day_slots(conn, row, date.today(), shortest)
    free_today_slots = [s["time"] for s in today_plan["slots"] if s["is_free"]]
    min_price = min((s["price"] for s in services), default=0)
    rating, reviews_count = features.rating_summary(conn, row["id"])
    photo_row = conn.execute("SELECT updated_at FROM stylist_photos WHERE stylist_id = ?", (row["id"],)).fetchone()
    photo_url = ""
    if photo_row:
        version = "".join(ch for ch in photo_row["updated_at"] if ch.isdigit())
        photo_url = f"/api/stylists/{row['id']}/photo?v={version}"
    elif builtin_photo_path(row["username"]):
        # встроенное фото отдаём по id, чтобы логин мастера не светился в адресе
        photo_url = f"/api/stylists/{row['id']}/photo?v=builtin"

    return {
        "id": row["id"],
        "username": row["username"],
        "photo": photo_url,
        "name": row["name"],
        "title": row["title"],
        "category": row["category"],
        "category_label": row["category_label"],
        "location": row["location"],
        "experience": row["experience"],
        # рейтинг — только из настоящих отзывов клиентов после визита
        "rating": rating,
        "reviews_count": reviews_count,
        "work_hours": row["work_hours"],
        "bio": row["bio"],
        "accent": row["accent"],
        "initials": row["initials"],
        "whatsapp": row["whatsapp"],
        "instagram": row["instagram"],
        "is_active": bool(row["is_active"]),
        "is_available": bool(row["is_available"]),
        "day_off_today": today_plan["day_off"],
        "days_off": scheduling.upcoming_days_off(conn, row["id"], 60),
        "free_today_count": len(free_today_slots),
        "next_free_slot": free_today_slots[0] if free_today_slots else None,
        "min_price": min_price,
        "services": [
            {
                "id": s["id"],
                "name": s["name"],
                "price": s["price"],
                "duration_min": s["duration_min"],
            }
            for s in services
        ],
    }


def builtin_photo_path(username: str) -> Path | None:
    """Встроенное фото мастера: photos/<логин>.jpg|png|webp|svg (папка не раздаётся напрямую)."""
    for ext in (".jpg", ".png", ".webp", ".svg"):
        path = PHOTOS_DIR / f"{username}{ext}"
        if path.is_file():
            return path
    return None


def decode_photo(data_url: str) -> tuple[str, bytes]:
    """data:image/...;base64,... → (mime, bytes). Тип проверяется по содержимому, а не по заголовку."""
    match = re.match(r"^data:image/[a-z+.-]+;base64,(.+)$", data_url.strip(), re.S)
    if not match:
        raise ValueError("Фото должно быть картинкой JPG, PNG или WEBP")
    try:
        raw = base64.b64decode(match.group(1), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Не удалось прочитать фото") from None
    if len(raw) > MAX_PHOTO_BYTES:
        raise ValueError("Фото слишком большое (максимум 3 МБ)")
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", raw
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", raw
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp", raw
    raise ValueError("Фото должно быть картинкой JPG, PNG или WEBP")


def experience_label(years: int) -> str:
    if years <= 0:
        return "Новый мастер"
    n10, n100 = years % 10, years % 100
    if n10 == 1 and n100 != 11:
        word = "год"
    elif 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        word = "года"
    else:
        word = "лет"
    return f"{years} {word} опыта"


def weak_pin_reason(pin: str) -> str | None:
    """Слишком простой PIN: 1111, 1234, 9876 и т.п."""
    if len(set(pin)) == 1:
        return "PIN из одинаковых цифр слишком простой"
    steps = {int(b) - int(a) for a, b in zip(pin, pin[1:])}
    if steps in ({1}, {-1}):
        return "PIN из цифр подряд (1234, 4321) слишком простой"
    return None


def make_initials(name: str) -> str:
    parts = [p for p in name.split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "SY"


def clean_new_stylist(data: dict) -> dict:
    """Проверка формы «Добавить мастера». Ошибки — ValueError с понятным текстом."""

    def text(key: str, label: str, min_len: int, max_len: int, required: bool = True) -> str:
        value = " ".join(str(data.get(key, "") or "").split())
        if not value and not required:
            return ""
        if len(value) < min_len:
            raise ValueError(f"Заполните поле «{label}»")
        if len(value) > max_len:
            raise ValueError(f"Поле «{label}» слишком длинное (максимум {max_len} символов)")
        return value

    name = text("name", "Имя мастера", 2, 60)
    title = text("title", "Должность", 2, 80)
    location = text("location", "Адрес", 3, 120)
    bio = text("bio", "О мастере", 0, 400, required=False)

    username = str(data.get("username", "")).strip().lower()
    if not USERNAME_RE.match(username):
        raise ValueError("Логин: 3–20 символов, только латинские буквы, цифры и _")
    pin = str(data.get("pin", "")).strip()
    if not re.fullmatch(r"\d{4}", pin):
        raise ValueError("PIN должен состоять из 4 цифр")
    weak = weak_pin_reason(pin)
    if weak:
        raise ValueError(weak)

    category = str(data.get("category", "")).strip()
    if category not in STYLIST_CATEGORIES:
        raise ValueError("Выберите рубрику мастера")

    try:
        years = int(data.get("experience_years", 0) or 0)
    except (TypeError, ValueError):
        raise ValueError("Стаж укажите числом") from None
    if not 0 <= years <= 60:
        raise ValueError("Стаж должен быть от 0 до 60 лет")

    start = str(data.get("work_start", "09:00")).strip() or "09:00"
    end = str(data.get("work_end", "19:00")).strip() or "19:00"
    if not HOURS_RE.match(start) or not HOURS_RE.match(end) or start >= end:
        raise ValueError("Проверьте часы работы: начало должно быть раньше конца")

    raw_services = data.get("services")
    if not isinstance(raw_services, list) or not raw_services:
        raise ValueError("Добавьте хотя бы одну услугу")
    if len(raw_services) > 12:
        raise ValueError("Не больше 12 услуг")
    services = []
    for i, svc in enumerate(raw_services, start=1):
        if not isinstance(svc, dict):
            raise ValueError(f"Услуга №{i}: некорректные данные")
        svc_name = " ".join(str(svc.get("name", "") or "").split())
        if not 2 <= len(svc_name) <= 80:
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
        services.append((svc_name, price, duration))

    photo = None
    raw_photo = data.get("photo")
    if raw_photo:
        photo = decode_photo(str(raw_photo))

    return {
        "username": username,
        "pin": pin,
        "name": name,
        "title": title,
        "category": category,
        "category_label": STYLIST_CATEGORIES[category],
        "location": location,
        "experience": experience_label(years),
        "work_hours": f"{start} – {end}",
        "bio": bio,
        "initials": make_initials(name),
        "services": services,
        "photo": photo,
    }


def build_analytics(stylists, all_bookings, all_expenses, d_from, d_to, personal: bool = False) -> dict:
    """Аналитика за период + сравнение с предыдущим периодом той же длины.

    personal=True — кабинет одного мастера (подсказки на «вы»), иначе — весь салон.
    """
    # Период «за всё время»: от первой до последней записи/расхода
    known_dates = [date.fromisoformat(b["booking_date"]) for b in all_bookings] + [
        date.fromisoformat(e["expense_date"]) for e in all_expenses
    ]
    if d_from is None:
        d_from = min(known_dates) if known_dates else date.today()
    if d_to is None:
        d_to = max(known_dates + [date.today()]) if known_dates else date.today()
    if d_from > d_to:
        raise ValueError("Дата «с» позже даты «по»")

    days_count = (d_to - d_from).days + 1
    prev_to = d_from - timedelta(days=1)
    prev_from = prev_to - timedelta(days=days_count - 1)

    def digits(phone: str) -> str:
        return "".join(ch for ch in phone if ch.isdigit())

    def in_range(iso: str, start: date, end: date) -> bool:
        return start.isoformat() <= iso <= end.isoformat()

    def summarize(start: date, end: date) -> dict:
        visits = revenue = bookings = cancelled = 0
        for b in all_bookings:
            if not in_range(b["booking_date"], start, end):
                continue
            if b["status"] == "cancelled":
                cancelled += 1
                continue
            bookings += 1
            if b["status"] == "completed":
                visits += 1
                revenue += b["price"]
        spent = sum(e["amount"] for e in all_expenses if in_range(e["expense_date"], start, end))
        total = bookings + cancelled
        return {
            "visits": visits,
            "revenue": revenue,
            "expenses": spent,
            "profit": revenue - spent,
            "avg_check": round(revenue / visits) if visits else 0,
            "bookings": bookings,
            "cancelled": cancelled,
            "cancel_rate": round(cancelled * 100 / total, 1) if total else 0.0,
        }

    current = summarize(d_from, d_to)
    previous = summarize(prev_from, prev_to)

    period = [b for b in all_bookings if in_range(b["booking_date"], d_from, d_to)]
    active = [b for b in period if b["status"] != "cancelled"]
    completed = [b for b in period if b["status"] == "completed"]

    # Загрузка мастеров: занятые минуты (с учётом длительности услуг) / рабочие минуты за период
    def minutes_of(b) -> int:
        return int(b["duration_min"]) if "duration_min" in b.keys() and b["duration_min"] else 60

    minutes_total = days_count * WORK_DAY_MINUTES
    slots_total = days_count * len(TIME_SLOTS)
    occupancy = []
    for st in stylists:
        mine = [b for b in active if b["stylist_id"] == st["id"]]
        busy_minutes = sum(minutes_of(b) for b in mine)
        occupancy.append(
            {
                "stylist_id": st["id"],
                "name": st["name"],
                "booked": len(mine),
                "busy_minutes": busy_minutes,
                "slots": slots_total,
                "percent": min(100.0, round(busy_minutes * 100 / minutes_total, 1)) if minutes_total else 0.0,
            }
        )
    occupancy.sort(key=lambda r: (r["busy_minutes"], r["booked"]), reverse=True)
    total_minutes = sum(r["busy_minutes"] for r in occupancy)
    salon_occupancy = (
        min(100.0, round(total_minutes * 100 / (minutes_total * len(stylists)), 1)) if stylists else 0.0
    )

    # Спрос по дням недели и часам (все неотменённые записи)
    weekday_names = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    weekdays = [{"day": name, "bookings": 0, "revenue": 0} for name in weekday_names]
    hours = {t: 0 for t in TIME_SLOTS}
    for b in active:
        wd = date.fromisoformat(b["booking_date"]).weekday()
        weekdays[wd]["bookings"] += 1
        if b["status"] == "completed":
            weekdays[wd]["revenue"] += b["price"]
        hour_key = f"{b['booking_time'][:2]}:00"  # 10:30 считается в часе 10:00
        if hour_key in hours:
            hours[hour_key] += 1

    # Новые и постоянные клиенты
    earlier_phones = {
        digits(b["client_phone"])
        for b in all_bookings
        if b["status"] == "completed" and b["booking_date"] < d_from.isoformat()
    }
    clients: dict[str, dict] = {}
    for b in completed:
        key = digits(b["client_phone"])
        c = clients.setdefault(
            key, {"name": b["client_name"], "phone": b["client_phone"], "visits": 0, "spent": 0}
        )
        c["name"] = b["client_name"]
        c["visits"] += 1
        c["spent"] += b["price"]
    returning = sum(1 for k, c in clients.items() if k in earlier_phones or c["visits"] > 1)
    top_clients = sorted(clients.values(), key=lambda c: (c["spent"], c["visits"]), reverse=True)[:5]

    # Направления (категории мастеров)
    cat_of = {st["id"]: st["category_label"] for st in stylists}
    categories: dict[str, dict] = {}
    for b in active:
        cat = cat_of.get(b["stylist_id"], "Другое")
        row = categories.setdefault(cat, {"category": cat, "bookings": 0, "revenue": 0})
        row["bookings"] += 1
        if b["status"] == "completed":
            row["revenue"] += b["price"]

    # Популярные услуги (выполненные визиты)
    services: dict[str, dict] = {}
    for b in completed:
        svc = services.setdefault(b["service_name"], {"name": b["service_name"], "count": 0, "revenue": 0})
        svc["count"] += 1
        svc["revenue"] += b["price"]
    top_services = sorted(services.values(), key=lambda s: (s["revenue"], s["count"]), reverse=True)[:6]

    # Подсказки: владельцу — про салон, мастеру — лично ему («вы»)
    insights = []
    if previous["revenue"] and current["revenue"] != previous["revenue"]:
        diff = round((current["revenue"] - previous["revenue"]) * 100 / previous["revenue"])
        who = "Ваш доход" if personal else "Доход"
        insights.append(
            f"{who} {'вырос' if diff > 0 else 'снизился'} на {abs(diff)}% по сравнению с прошлым периодом."
        )
    if active:
        best_wd = max(weekdays, key=lambda w: w["bookings"])
        insights.append(f"Самый загруженный день недели — {best_wd['day']} (записей: {best_wd['bookings']}).")
        busy_hour = max(hours.items(), key=lambda kv: kv[1])
        quiet_hours = [t for t, n in hours.items() if n == 0]
        insights.append(f"Пик записей — в {busy_hour[0]}.")
        if quiet_hours:
            insights.append(
                "Свободные часы без записей: " + ", ".join(quiet_hours[:4])
                + (" и др." if len(quiet_hours) > 4 else "")
                + " — можно предложить скидку на это время."
            )
        if personal:
            insights.append(f"Ваша загрузка за период — {salon_occupancy}% рабочих окон.")
            if top_services:
                insights.append(
                    f"Больше всего зарабатываете на услуге «{top_services[0]['name']}» "
                    f"({top_services[0]['count']} раз)."
                )
        else:
            top = occupancy[0]
            idle = [r["name"] for r in occupancy if r["booked"] == 0]
            insights.append(f"Больше всего записей у мастера {top['name']} (записей: {top['booked']}).")
            if idle:
                insights.append(f"Без записей за период: {', '.join(idle[:3])}" + (" и др." if len(idle) > 3 else "") + ".")
    if current["cancel_rate"] >= 15:
        insights.append(
            f"Высокая доля отмен — {current['cancel_rate']}%. Стоит напоминать клиентам о записи накануне."
        )
    if current["expenses"] and current["revenue"] and current["expenses"] > current["revenue"] * 0.5:
        insights.append("Расходы превышают половину дохода — проверьте закупки и аренду.")
    if not completed:
        insights.append(
            "Нет выполненных записей за период: доход появится, когда вы отметите визиты как «Выполнено»."
            if personal
            else "Нет выполненных записей за период: доход появится, когда мастера отметят визиты как «Выполнено»."
        )

    return {
        "from": d_from.isoformat(),
        "to": d_to.isoformat(),
        "previous": {"from": prev_from.isoformat(), "to": prev_to.isoformat(), **previous},
        "current": current,
        "occupancy": occupancy,
        "salon_occupancy": salon_occupancy,
        "weekdays": weekdays,
        "hours": [{"time": t, "bookings": n} for t, n in hours.items()],
        "clients": {
            "total": len(clients),
            "new": len(clients) - returning,
            "returning": returning,
        },
        "top_clients": top_clients,
        "categories": sorted(categories.values(), key=lambda c: (c["revenue"], c["bookings"]), reverse=True),
        "top_services": top_services,
        "insights": insights,
    }


class LoginGuard:
    """Защита PIN от подбора: после MAX_FAILS неверных попыток подряд — блокировка на LOCK_SECONDS."""

    MAX_FAILS = 5
    LOCK_SECONDS = 15 * 60

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fails: dict[tuple, int] = {}
        self._locked_until: dict[tuple, float] = {}

    def seconds_left(self, key: tuple) -> int:
        with self._lock:
            until = self._locked_until.get(key, 0.0)
            left = until - time.monotonic()
            if left <= 0:
                self._locked_until.pop(key, None)
                return 0
            return int(left) + 1

    def failed(self, key: tuple) -> None:
        with self._lock:
            n = self._fails.get(key, 0) + 1
            if n >= self.MAX_FAILS:
                self._locked_until[key] = time.monotonic() + self.LOCK_SECONDS
                n = 0
            self._fails[key] = n

    def succeeded(self, key: tuple) -> None:
        with self._lock:
            self._fails.pop(key, None)
            self._locked_until.pop(key, None)


class ClientGuard(LoginGuard):
    MAX_FAILS = 10
    LOCK_SECONDS = 10 * 60


class AccountGuard(LoginGuard):
    MAX_FAILS = 30
    LOCK_SECONDS = 15 * 60


class RateLimiter:
    """Скользящее окно: не больше limit событий за window секунд для ключа."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[tuple, list[float]] = {}

    def hit(self, key: tuple, limit: int, window: int) -> bool:
        """True — можно (событие засчитано), False — предел исчерпан."""
        now = time.monotonic()
        with self._lock:
            events = [t for t in self._events.get(key, []) if now - t < window]
            if len(events) >= limit:
                self._events[key] = events
                return False
            events.append(now)
            self._events[key] = events
            return True


# Адреса своих прокси (Nginx, Caddy), через запятую. Только им верим в X-Forwarded-For.
TRUSTED_PROXIES = {
    p.strip() for p in os.environ.get("SALON_TRUSTED_PROXIES", "127.0.0.1,::1").split(",") if p.strip()
}


def owner_pin_matches(pin: str) -> bool:
    """PIN салона не задан — вход владельца закрыт полностью."""
    current = OWNER_PIN
    # байты, а не str: compare_digest падает на не-ASCII (например, PIN кириллицей)
    return bool(current) and bool(pin) and hmac.compare_digest(str(pin).encode("utf-8"), current.encode("utf-8"))


def lock_message(seconds: int) -> str:
    minutes = max(1, (seconds + 59) // 60)
    return f"Слишком много неверных попыток. Попробуйте снова через {minutes} мин."


def make_handler(db_path: Path):
    # Блокировка после неверных PIN — по IP: чужие ошибки не запирают владельца и мастеров.
    guard = LoginGuard()
    # Общий предел на аккаунт мастера (PIN всего 4 цифры) — от подбора с множества адресов
    account_guard = AccountGuard()
    # поиск записи клиентом (код + телефон): отдельный, более мягкий лимит
    client_guard = ClientGuard()
    rate = RateLimiter()

    class SayramHandler(BaseHTTPRequestHandler):
        server_version = "SayramStyle/2.0"

        def log_message(self, format: str, *args) -> None:
            pass

        @staticmethod
        def connect() -> sqlite3.Connection:
            return get_connection(db_path)

        def route_features(self, method: str) -> bool:
            parsed = urlparse(self.path)
            return features.dispatch(self, method, parsed.path, parse_qs(parsed.query))

        def do_PUT(self) -> None:
            if not self.route_features("PUT"):
                self.send_json(HTTPStatus.NOT_FOUND, {"error": "API-маршрут не найден"})

        def send_json(self, status: int, payload: dict | list) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def read_json_body(self, max_bytes: int = 1_000_000) -> dict | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if length <= 0 or length > max_bytes:
                return None
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None

        def ip(self) -> str:
            """Адрес клиента. X-Forwarded-For учитывается, только если запрос пришёл от своего прокси."""
            peer = self.client_address[0] if self.client_address else ""
            if peer not in TRUSTED_PROXIES:
                return peer
            chain = [p.strip() for p in (self.headers.get("X-Forwarded-For") or "").split(",") if p.strip()]
            # справа налево: первый адрес, который не наш прокси, и есть клиент
            for addr in reversed(chain):
                if addr not in TRUSTED_PROXIES:
                    return addr
            return peer

        def owner_key(self) -> tuple:
            return ("owner", self.ip())

        def stylist_lock_wait(self, username: str) -> int:
            return max(
                guard.seconds_left(("stylist", username, self.ip())),
                account_guard.seconds_left(("stylist", username)),
            )

        def stylist_pin_failed(self, username: str) -> None:
            guard.failed(("stylist", username, self.ip()))
            account_guard.failed(("stylist", username))

        def stylist_pin_ok(self, username: str) -> None:
            guard.succeeded(("stylist", username, self.ip()))
            account_guard.succeeded(("stylist", username))

        def get_authenticated_stylist(self, conn: sqlite3.Connection) -> sqlite3.Row | None:
            auth = self.headers.get("Authorization", "")
            token = ""
            if auth.startswith("Bearer "):
                token = auth[7:].strip()
            if not token:
                return None
            # вход действует STYLIST_SESSION_DAYS дней, архивный мастер не входит
            since = (datetime.now() - timedelta(days=STYLIST_SESSION_DAYS)).isoformat(timespec="seconds")
            row = conn.execute(
                """
                SELECT st.* FROM sessions s
                JOIN stylists st ON st.id = s.stylist_id
                WHERE s.token = ? AND s.created_at >= ? AND st.is_active = 1
                """,
                (token, since),
            ).fetchone()
            return row

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if features.dispatch(self, "GET", path, query):
                return

            if path == "/api/health":
                self.send_json(HTTPStatus.OK, {"ok": True, "service": "Sayram Style"})
                return

            if path == "/api/stylists":
                self.handle_list_stylists(query)
                return

            if path.startswith("/api/stylists/") and path.endswith("/availability"):
                parts = [p for p in path.split("/") if p]
                if len(parts) == 4 and parts[2].isdigit():
                    self.handle_stylist_availability(int(parts[2]), query)
                    return

            if path.startswith("/api/stylists/") and path.endswith("/photo"):
                parts = [p for p in path.split("/") if p]
                if len(parts) == 4 and parts[2].isdigit():
                    self.handle_stylist_photo(int(parts[2]))
                    return

            if path == "/api/owner/stylists":
                self.handle_owner_list_stylists()
                return

            if path == "/api/categories":
                self.send_json(
                    HTTPStatus.OK,
                    {"categories": [{"value": k, "label": v} for k, v in STYLIST_CATEGORIES.items()]},
                )
                return

            if path == "/api/faqs":
                self.handle_list_faqs()
                return

            if path == "/api/stylist/me":
                self.handle_stylist_me()
                return

            if path == "/api/stylist/bookings":
                self.handle_stylist_bookings(query)
                return

            if path == "/api/stylist/expenses":
                self.handle_stylist_expenses()
                return

            if path == "/api/stylist/analytics":
                self.handle_stylist_analytics(query)
                return

            if path == "/api/owner/report":
                self.handle_owner_report(query)
                return

            if path == "/api/owner/analytics":
                self.handle_owner_analytics(query)
                return

            if path.startswith("/api/"):
                self.send_json(HTTPStatus.NOT_FOUND, {"error": "API-маршрут не найден"})
                return

            self.serve_static(path)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/bookings":
                self.handle_create_booking()
                return
            if path == "/api/faqs":
                self.handle_create_faq()
                return
            if path == "/api/stylist/login":
                self.handle_stylist_login()
                return
            if path == "/api/stylist/logout":
                self.handle_stylist_logout()
                return
            if path == "/api/stylist/expenses":
                self.handle_create_expense()
                return
            if path == "/api/stylist/pin":
                self.handle_change_pin()
                return
            if path == "/api/owner/login":
                self.handle_owner_login()
                return
            if path == "/api/owner/logout":
                self.handle_owner_logout()
                return
            if path == "/api/owner/stylists":
                self.handle_owner_create_stylist()
                return
            if self.route_features("POST"):
                return

            self.send_json(HTTPStatus.NOT_FOUND, {"error": "API-маршрут не найден"})

        def do_PATCH(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/stylist/status":
                self.handle_toggle_status()
                return

            if path.startswith("/api/stylist/bookings/"):
                parts = [p for p in path.split("/") if p]
                if len(parts) == 4 and parts[3].isdigit():
                    self.handle_update_booking(int(parts[3]))
                    return
            if self.route_features("PATCH"):
                return

            self.send_json(HTTPStatus.NOT_FOUND, {"error": "API-маршрут не найден"})

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path.startswith("/api/stylist/expenses/"):
                parts = [p for p in path.split("/") if p]
                if len(parts) == 4 and parts[3].isdigit():
                    self.handle_delete_expense(int(parts[3]))
                    return
            if self.route_features("DELETE"):
                return

            self.send_json(HTTPStatus.NOT_FOUND, {"error": "API-маршрут не найден"})

        def handle_list_stylists(self, query: dict) -> None:
            category = (query.get("category", [""])[0] or "").strip().lower()
            q = (query.get("q", [""])[0] or "").strip().lower()
            available_only = (query.get("available_only", [""])[0] or "").strip() == "1"

            conn = get_connection(db_path)
            try:
                rows = conn.execute("SELECT * FROM stylists WHERE is_active = 1 ORDER BY id").fetchall()
                stylists = [stylist_row_to_public_dict(conn, r) for r in rows]
            finally:
                conn.close()

            if category and category != "all":
                stylists = [s for s in stylists if s["category"] == category]
            if available_only:
                stylists = [s for s in stylists if s["is_available"]]
            if q:
                stylists = [
                    s
                    for s in stylists
                    if q in s["name"].lower()
                    or q in s["title"].lower()
                    or q in s["location"].lower()
                    or q in s["bio"].lower()
                    or any(q in svc["name"].lower() for svc in s["services"])
                ]

            # логин мастера — часть входа в кабинет, публично его не показываем
            for s in stylists:
                s.pop("username", None)
            self.send_json(HTTPStatus.OK, {"stylists": stylists, "total": len(stylists)})

        def handle_stylist_availability(self, stylist_id: int, query: dict) -> None:
            req_date = (query.get("date", [date.today().isoformat()])[0] or "").strip()
            try:
                parsed_date = date.fromisoformat(req_date)
            except ValueError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Неверный формат даты (YYYY-MM-DD)"})
                return
            raw_service = (query.get("service_id", [""])[0] or "").strip()

            conn = get_connection(db_path)
            try:
                stylist = conn.execute(
                    "SELECT * FROM stylists WHERE id = ? AND is_active = 1", (stylist_id,)
                ).fetchone()
                if not stylist:
                    self.send_json(HTTPStatus.NOT_FOUND, {"error": "Стилист не найден"})
                    return
                # длительность выбранной услуги; если услуга ещё не выбрана — самая короткая
                duration = scheduling.shortest_duration(conn, stylist_id)
                if raw_service.isdigit():
                    svc = conn.execute(
                        "SELECT duration_min FROM services WHERE id = ? AND stylist_id = ? AND is_active = 1",
                        (int(raw_service), stylist_id),
                    ).fetchone()
                    if svc:
                        duration = svc["duration_min"]
                plan = scheduling.day_slots(conn, stylist, parsed_date, duration)
            finally:
                conn.close()

            self.send_json(
                HTTPStatus.OK,
                {
                    "stylist_id": stylist_id,
                    "date": req_date,
                    "duration_min": plan["duration"],
                    "stylist_is_available": bool(stylist["is_available"]),
                    "paused_this_day": plan["paused"],
                    "day_off": plan["day_off"],
                    "slots": plan["slots"],
                },
            )

        def handle_create_booking(self) -> None:
            data = self.read_json_body()
            if not data:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Данные заполнены не полностью"})
                return

            try:
                stylist_id = int(data.get("stylist_id", 0))
                service_id = int(data.get("service_id", 0))
            except (TypeError, ValueError):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректно выбран стилист или услуга"})
                return

            client_name = " ".join(str(data.get("client_name", "")).split())[:60]
            client_phone = str(data.get("client_phone", "")).strip()[:30]
            booking_date = str(data.get("booking_date", "")).strip()
            booking_time = str(data.get("booking_time", "")).strip()
            note = str(data.get("note", "")).strip()[:300]

            if len(client_name) < 2:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Пожалуйста, укажите ваше имя"})
                return
            if not scheduling.is_kz_mobile(client_phone):
                self.send_json(
                    HTTPStatus.BAD_REQUEST, {"error": "Введите мобильный номер Казахстана: +7 7XX XXX XX XX"}
                )
                return
            if data.get("consent") is not True:
                self.send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Подтвердите согласие на обработку имени и телефона для записи"},
                )
                return
            # защита от спама: не больше 5 записей за 10 минут и 20 в сутки с одного адреса
            if not rate.hit(("book-ip", self.ip()), 5, 600) or not rate.hit(("book-ip-day", self.ip()), 20, 86400):
                self.send_json(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    {"error": "Слишком много записей с вашего устройства. Попробуйте позже или позвоните в салон."},
                )
                return
            if not scheduling.SLOT_RE.match(booking_time):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Пожалуйста, выберите доступное время работы"})
                return
            try:
                parsed_date = date.fromisoformat(booking_date)
            except ValueError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректная дата"})
                return

            today = date.today()
            now_time = datetime.now().strftime("%H:%M")
            if parsed_date < today or (parsed_date == today and booking_time <= now_time):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Нельзя записаться на прошедшее время"})
                return
            if parsed_date > today + timedelta(days=features.BOOK_AHEAD_DAYS):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Записаться можно не дальше чем на 60 дней вперёд"})
                return

            conn = get_connection(db_path)
            try:
                stylist = conn.execute("SELECT * FROM stylists WHERE id = ? AND is_active = 1", (stylist_id,)).fetchone()
                if not stylist:
                    self.send_json(HTTPStatus.NOT_FOUND, {"error": "Стилист не найден"})
                    return

                if not stylist["is_available"] and parsed_date == today:
                    self.send_json(
                        HTTPStatus.CONFLICT,
                        {
                            "error": f"{stylist['name']} сегодня занят (перерыв). Выберите другой день или другого мастера."
                        },
                    )
                    return

                service = conn.execute(
                    "SELECT * FROM services WHERE id = ? AND stylist_id = ? AND is_active = 1",
                    (service_id, stylist_id),
                ).fetchone()
                if not service:
                    self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Выбранная услуга не принадлежит этому стилисту"})
                    return

                # не больше MAX_ACTIVE_PER_PHONE предстоящих записей на один номер
                if scheduling.active_bookings_for_phone(conn, client_phone) >= scheduling.MAX_ACTIVE_PER_PHONE:
                    self.send_json(
                        HTTPStatus.TOO_MANY_REQUESTS,
                        {
                            "error": f"На этот номер уже есть {scheduling.MAX_ACTIVE_PER_PHONE} предстоящие записи. "
                            "Отмените лишнюю в разделе «Моя запись» или позвоните в салон."
                        },
                    )
                    return

                settings = scheduling.load_settings(conn)
                # проверка свободного времени и вставка — под одной блокировкой,
                # чтобы два клиента не заняли пересекающееся время одновременно
                with scheduling.booking_lock:
                    plan = scheduling.day_slots(conn, stylist, parsed_date, service["duration_min"], settings=settings)
                    slot = next((s for s in plan["slots"] if s["time"] == booking_time), None)
                    if plan["day_off"]:
                        self.send_json(
                            HTTPStatus.CONFLICT,
                            {"error": f"У мастера {stylist['name']} в этот день выходной. Выберите другой день."},
                        )
                        return
                    if not slot:
                        self.send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Мастер не успеет выполнить услугу в это время — выберите время пораньше"},
                        )
                        return
                    if not slot["is_free"]:
                        self.send_json(
                            HTTPStatus.CONFLICT,
                            {"error": "Извините, это время уже занято. Выберите другой свободный слот."},
                        )
                        return

                    pct, reason = scheduling.best_discount(
                        conn, settings, client_phone, parsed_date, scheduling.to_minutes(booking_time)
                    )
                    final_price = scheduling.apply_discount(service["price"], pct)
                    booking_code = scheduling.new_booking_code(conn)
                    now_iso = datetime.now().isoformat(timespec="seconds")
                    try:
                        cur = conn.execute(
                            """
                            INSERT INTO bookings (
                                booking_code, stylist_id, service_id, service_name, price, base_price,
                                discount_pct, discount_reason, duration_min,
                                client_name, client_phone, booking_date, booking_time, note, status, created_at,
                                consent_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?, ?)
                            """,
                            (
                                booking_code,
                                stylist_id,
                                service_id,
                                service["name"],
                                final_price,
                                service["price"],
                                pct,
                                reason,
                                service["duration_min"],
                                client_name,
                                client_phone,
                                booking_date,
                                booking_time,
                                note,
                                now_iso,
                                now_iso,
                            ),
                        )
                        conn.commit()
                    except sqlite3.IntegrityError:
                        self.send_json(
                            HTTPStatus.CONFLICT,
                            {"error": "Извините, это время только что заняли. Выберите другое свободное время."},
                        )
                        return

                features.notify_booking(conn, "new", cur.lastrowid)
                self.send_json(
                    HTTPStatus.CREATED,
                    {
                        "message": f"{stylist['name']} свободен — ваша запись сразу принята!",
                        "booking": {
                            "id": cur.lastrowid,
                            "booking_code": booking_code,
                            "stylist_name": stylist["name"],
                            "stylist_location": stylist["location"],
                            "service_name": service["name"],
                            "price": final_price,
                            "base_price": service["price"],
                            "discount_pct": pct,
                            "discount_reason": reason,
                            "duration_min": service["duration_min"],
                            "booking_date": booking_date,
                            "booking_time": booking_time,
                            "end_time": slot["end"],
                            "status": "confirmed",
                            "status_label": "Принято",
                        },
                    },
                )
            finally:
                conn.close()

        def handle_list_faqs(self) -> None:
            conn = get_connection(db_path)
            try:
                # на сайте только вопросы, на которые салон ответил (модерация)
                rows = conn.execute("SELECT * FROM faqs WHERE is_answered = 1 ORDER BY id ASC").fetchall()
                faqs = [
                    {
                        "id": r["id"],
                        "question": r["question"],
                        "answer": r["answer"],
                        "topic": r["topic"],
                        "asked_by": r["asked_by"],
                        "is_answered": bool(r["is_answered"]),
                        "created_at": r["created_at"],
                    }
                    for r in rows
                ]
            finally:
                conn.close()
            self.send_json(HTTPStatus.OK, {"faqs": faqs})

        def handle_create_faq(self) -> None:
            data = self.read_json_body(max_bytes=8_000)
            if not data:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Введите текст вопроса (не длиннее 500 символов)"})
                return
            question = " ".join(str(data.get("question", "")).split())
            topic = str(data.get("topic", "Общий вопрос")).strip()
            if topic not in FAQ_TOPICS:
                topic = "Общий вопрос"
            asked_by = " ".join(str(data.get("asked_by", "Гость")).split())[:40] or "Гость"

            if len(question) < 5:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Вопрос должен содержать минимум 5 символов"})
                return
            if len(question) > 500:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Вопрос слишком длинный (максимум 500 символов)"})
                return
            if not rate.hit(("faq-ip", self.ip()), 3, 3600):
                self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Не больше 3 вопросов в час. Попробуйте позже."})
                return

            now_iso = datetime.now().isoformat(timespec="seconds")
            conn = get_connection(db_path)
            try:
                # вопрос ждёт ответа салона и до этого не публикуется
                cur = conn.execute(
                    "INSERT INTO faqs (question, answer, topic, asked_by, is_answered, created_at) VALUES (?, '', ?, ?, 0, ?)",
                    (question, topic, asked_by, now_iso),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM faqs WHERE id = ?", (cur.lastrowid,)).fetchone()
            finally:
                conn.close()

            self.send_json(
                HTTPStatus.CREATED,
                {
                    "message": "Спасибо! Вопрос отправлен салону — он появится на сайте вместе с ответом.",
                    "faq": {
                        "id": row["id"],
                        "question": row["question"],
                        "answer": row["answer"],
                        "topic": row["topic"],
                        "asked_by": row["asked_by"],
                        "is_answered": bool(row["is_answered"]),
                        "created_at": row["created_at"],
                    },
                },
            )

        def handle_stylist_login(self) -> None:
            data = self.read_json_body()
            if not data:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Введите логин и PIN-код"})
                return

            username = str(data.get("username", "")).strip().lower()
            pin = str(data.get("pin", "")).strip()

            wait = self.stylist_lock_wait(username)
            if wait:
                self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": lock_message(wait)})
                return

            conn = get_connection(db_path)
            try:
                stylist = conn.execute(
                    "SELECT * FROM stylists WHERE username = ? AND is_active = 1", (username,)
                ).fetchone()
                if not stylist or not verify_pin(pin, stylist["pin_hash"]):
                    self.stylist_pin_failed(username)
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Неверный логин или PIN-код"})
                    return
                self.stylist_pin_ok(username)

                token = secrets.token_urlsafe(32)
                conn.execute(
                    "INSERT INTO sessions (token, stylist_id, created_at) VALUES (?, ?, ?)",
                    (token, stylist["id"], datetime.now().isoformat(timespec="seconds")),
                )
                conn.commit()
                profile = stylist_row_to_public_dict(conn, stylist)
            finally:
                conn.close()

            self.send_json(HTTPStatus.OK, {"token": token, "stylist": profile})

        def handle_change_pin(self) -> None:
            data = self.read_json_body() or {}
            current_pin = str(data.get("current_pin", "")).strip()
            new_pin = str(data.get("new_pin", "")).strip()

            conn = get_connection(db_path)
            try:
                stylist = self.get_authenticated_stylist(conn)
                if not stylist:
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Требуется вход в кабинет"})
                    return

                # подбор старого PIN через эту форму тоже ограничен
                wait = self.stylist_lock_wait(stylist["username"])
                if wait:
                    self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": lock_message(wait)})
                    return
                if not verify_pin(current_pin, stylist["pin_hash"]):
                    self.stylist_pin_failed(stylist["username"])
                    self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Текущий PIN введён неверно"})
                    return
                self.stylist_pin_ok(stylist["username"])

                if not re.fullmatch(r"\d{4}", new_pin):
                    self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Новый PIN должен состоять из 4 цифр"})
                    return
                if new_pin == current_pin:
                    self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Новый PIN совпадает со старым"})
                    return
                reason = weak_pin_reason(new_pin)
                if reason:
                    self.send_json(HTTPStatus.BAD_REQUEST, {"error": reason})
                    return

                current_token = self.headers.get("Authorization", "")[7:].strip()
                conn.execute("UPDATE stylists SET pin_hash = ? WHERE id = ?", (hash_pin(new_pin), stylist["id"]))
                # все остальные входы со старым PIN закрываем, текущий оставляем
                closed = conn.execute(
                    "DELETE FROM sessions WHERE stylist_id = ? AND token != ?", (stylist["id"], current_token)
                ).rowcount
                conn.commit()
            finally:
                conn.close()

            self.send_json(
                HTTPStatus.OK,
                {"ok": True, "closed_sessions": closed, "message": "PIN изменён. Другие входы в ваш кабинет закрыты."},
            )

        def handle_stylist_logout(self) -> None:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                token = auth[7:].strip()
                if token:
                    conn = get_connection(db_path)
                    try:
                        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                        conn.commit()
                    finally:
                        conn.close()
            self.send_json(HTTPStatus.OK, {"ok": True})

        def handle_stylist_me(self) -> None:
            conn = get_connection(db_path)
            try:
                stylist = self.get_authenticated_stylist(conn)
                if not stylist:
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Требуется вход в кабинет"})
                    return
                profile = stylist_row_to_public_dict(conn, stylist)
            finally:
                conn.close()
            self.send_json(HTTPStatus.OK, {"stylist": profile})

        def handle_stylist_bookings(self, query: dict) -> None:
            conn = get_connection(db_path)
            try:
                stylist = self.get_authenticated_stylist(conn)
                if not stylist:
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Просмотр доступен только из личного кабинета стилиста"})
                    return

                requested_sid = (query.get("stylist_id", [""])[0] or "").strip()
                if requested_sid and requested_sid != str(stylist["id"]):
                    self.send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": "Доступ запрещён: вы не можете просматривать клиентов другого стилиста!"},
                    )
                    return

                rows = conn.execute(
                    """
                    SELECT id, booking_code, stylist_id, service_name, price,
                           client_name, client_phone, booking_date, booking_time,
                           note, status, created_at, duration_min, base_price,
                           discount_pct, discount_reason, cancelled_by
                    FROM bookings
                    WHERE stylist_id = ?
                    ORDER BY booking_date ASC, booking_time ASC
                    """,
                    (stylist["id"],),
                ).fetchall()

                bookings = [
                    {
                        "id": r["id"],
                        "booking_code": r["booking_code"],
                        "stylist_id": r["stylist_id"],
                        "service_name": r["service_name"],
                        "price": r["price"],
                        "client_name": r["client_name"],
                        "client_phone": r["client_phone"],
                        "booking_date": r["booking_date"],
                        "booking_time": r["booking_time"],
                        "note": r["note"],
                        "status": r["status"],
                        "created_at": r["created_at"],
                        "duration_min": r["duration_min"],
                        "base_price": r["base_price"] if r["base_price"] is not None else r["price"],
                        "discount_pct": r["discount_pct"],
                        "discount_reason": r["discount_reason"],
                        "cancelled_by": r["cancelled_by"],
                    }
                    for r in rows
                ]
            finally:
                conn.close()

            self.send_json(
                HTTPStatus.OK,
                {
                    "stylist_id": stylist["id"],
                    "stylist_name": stylist["name"],
                    "is_available": bool(stylist["is_available"]),
                    "bookings": bookings,
                },
            )

        def handle_toggle_status(self) -> None:
            data = self.read_json_body()
            if data is None or "is_available" not in data:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Не указан статус доступности"})
                return

            new_status = 1 if bool(data["is_available"]) else 0
            conn = get_connection(db_path)
            try:
                stylist = self.get_authenticated_stylist(conn)
                if not stylist:
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Требуется вход в кабинет"})
                    return
                conn.execute("UPDATE stylists SET is_available = ? WHERE id = ?", (new_status, stylist["id"]))
                conn.commit()
            finally:
                conn.close()

            self.send_json(
                HTTPStatus.OK,
                {
                    "is_available": bool(new_status),
                    "message": "Вы теперь СВОБОДНЫ (принимаете записи)" if new_status else "Вы перешли в режим ЗАНЯТ (перерыв)",
                },
            )

        def handle_update_booking(self, booking_id: int) -> None:
            data = self.read_json_body()
            if not data:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Не передан новый статус"})
                return

            new_status = str(data.get("status", "")).strip()
            if new_status not in ("confirmed", "completed", "cancelled"):
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректный тип статуса"})
                return

            conn = get_connection(db_path)
            try:
                stylist = self.get_authenticated_stylist(conn)
                if not stylist:
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Требуется вход в кабинет"})
                    return

                booking = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
                if not booking:
                    self.send_json(HTTPStatus.NOT_FOUND, {"error": "Запись не найдена"})
                    return

                if booking["stylist_id"] != stylist["id"]:
                    self.send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": "Доступ запрещён: этот клиент записан к другому стилисту!"},
                    )
                    return

                old_status = booking["status"]
                if new_status == old_status:
                    self.send_json(HTTPStatus.OK, {"ok": True, "booking_id": booking_id, "status": new_status})
                    return
                starts = datetime.fromisoformat(f"{booking['booking_date']}T{booking['booking_time']}")
                if conn.execute("SELECT 1 FROM reviews WHERE booking_id = ?", (booking_id,)).fetchone():
                    self.send_json(HTTPStatus.CONFLICT, {"error": "По этой записи уже есть отзыв клиента — статус менять нельзя"})
                    return
                # «Выполнено» — только когда визит уже начался: иначе можно накрутить отзывы
                if new_status == "completed" and starts > datetime.now():
                    self.send_json(
                        HTTPStatus.CONFLICT,
                        {"error": "Визит ещё не наступил — отметить «Выполнено» можно после его начала"},
                    )
                    return
                if new_status == "confirmed" and old_status == "cancelled" and starts <= datetime.now():
                    self.send_json(HTTPStatus.CONFLICT, {"error": "Время записи уже прошло — восстановить её нельзя"})
                    return

                with scheduling.booking_lock:
                    # возвращаем отменённую запись — время могли уже занять
                    if old_status == "cancelled":
                        start = scheduling.to_minutes(booking["booking_time"])
                        end = start + int(booking["duration_min"] or 60)
                        busy = scheduling.busy_intervals(
                            conn, stylist["id"], date.fromisoformat(booking["booking_date"]), exclude_booking_id=booking_id
                        )
                        if any(start < b_end and b_start < end for b_start, b_end in busy):
                            self.send_json(
                                HTTPStatus.CONFLICT,
                                {"error": "Это время уже занято другим клиентом — восстановить запись нельзя"},
                            )
                            return
                    cancelled_by = "master" if new_status == "cancelled" else ""
                    try:
                        conn.execute(
                            "UPDATE bookings SET status = ?, cancelled_by = ? WHERE id = ? AND stylist_id = ?",
                            (new_status, cancelled_by, booking_id, stylist["id"]),
                        )
                        conn.commit()
                    except sqlite3.IntegrityError:
                        self.send_json(
                            HTTPStatus.CONFLICT,
                            {"error": "Это время уже занято другим клиентом — восстановить запись нельзя"},
                        )
                        return
            finally:
                conn.close()

            self.send_json(HTTPStatus.OK, {"ok": True, "booking_id": booking_id, "status": new_status})

        def handle_stylist_expenses(self) -> None:
            conn = get_connection(db_path)
            try:
                stylist = self.get_authenticated_stylist(conn)
                if not stylist:
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Просмотр доступен только из личного кабинета стилиста"})
                    return

                rows = conn.execute(
                    """
                    SELECT id, stylist_id, title, category, amount, expense_date, note, created_at
                    FROM expenses
                    WHERE stylist_id = ?
                    ORDER BY expense_date DESC, id DESC
                    """,
                    (stylist["id"],),
                ).fetchall()

                expenses = [
                    {
                        "id": r["id"],
                        "stylist_id": r["stylist_id"],
                        "title": r["title"],
                        "category": r["category"],
                        "amount": r["amount"],
                        "expense_date": r["expense_date"],
                        "note": r["note"],
                        "created_at": r["created_at"],
                    }
                    for r in rows
                ]
                total_expenses = sum(e["amount"] for e in expenses)
            finally:
                conn.close()

            self.send_json(
                HTTPStatus.OK,
                {
                    "stylist_id": stylist["id"],
                    "total_expenses": total_expenses,
                    "expenses": expenses,
                },
            )

        def handle_create_expense(self) -> None:
            data = self.read_json_body()
            if not data:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректные данные"})
                return

            title = str(data.get("title", "")).strip()
            category = str(data.get("category", "Материалы")).strip() or "Материалы"
            expense_date = str(data.get("expense_date", "")).strip() or date.today().isoformat()
            note = str(data.get("note", "")).strip()
            try:
                amount = int(data.get("amount", 0))
            except (TypeError, ValueError):
                amount = 0

            if len(title) < 2:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Укажите название расхода"})
                return
            if amount <= 0:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Сумма расхода должна быть больше 0"})
                return

            try:
                date.fromisoformat(expense_date)
            except ValueError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректный формат даты"})
                return

            now_iso = datetime.now().isoformat(timespec="seconds")
            conn = get_connection(db_path)
            try:
                stylist = self.get_authenticated_stylist(conn)
                if not stylist:
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Требуется вход в кабинет"})
                    return

                cur = conn.execute(
                    """
                    INSERT INTO expenses (stylist_id, title, category, amount, expense_date, note, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (stylist["id"], title, category, amount, expense_date, note, now_iso),
                )
                expense_id = cur.lastrowid
                conn.commit()
            finally:
                conn.close()

            self.send_json(
                HTTPStatus.CREATED,
                {
                    "expense": {
                        "id": expense_id,
                        "stylist_id": stylist["id"],
                        "title": title,
                        "category": category,
                        "amount": amount,
                        "expense_date": expense_date,
                        "note": note,
                        "created_at": now_iso,
                    }
                },
            )

        def handle_delete_expense(self, expense_id: int) -> None:
            conn = get_connection(db_path)
            try:
                stylist = self.get_authenticated_stylist(conn)
                if not stylist:
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Требуется вход в кабинет"})
                    return

                row = conn.execute("SELECT id, stylist_id FROM expenses WHERE id = ?", (expense_id,)).fetchone()
                if not row:
                    self.send_json(HTTPStatus.NOT_FOUND, {"error": "Расход не найден"})
                    return

                if row["stylist_id"] != stylist["id"]:
                    self.send_json(HTTPStatus.FORBIDDEN, {"error": "Доступ запрещён: это расход другого стилиста"})
                    return

                conn.execute("DELETE FROM expenses WHERE id = ? AND stylist_id = ?", (expense_id, stylist["id"]))
                conn.commit()
            finally:
                conn.close()

            self.send_json(HTTPStatus.OK, {"ok": True, "expense_id": expense_id})

        def get_owner_token(self, conn: sqlite3.Connection) -> str | None:
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.startswith("Bearer ") else ""
            if not token:
                return None
            since = (datetime.now() - timedelta(days=OWNER_SESSION_DAYS)).isoformat(timespec="seconds")
            row = conn.execute(
                "SELECT token FROM owner_sessions WHERE token = ? AND created_at >= ?", (token, since)
            ).fetchone()
            return row["token"] if row else None

        def handle_owner_login(self) -> None:
            data = self.read_json_body() or {}
            pin = str(data.get("pin", "")).strip()
            wait = guard.seconds_left(self.owner_key())
            if wait:
                self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": lock_message(wait)})
                return
            if not owner_pin_matches(pin):
                guard.failed(self.owner_key())
                self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Неверный PIN салона"})
                return
            guard.succeeded(self.owner_key())
            token = secrets.token_urlsafe(32)
            conn = get_connection(db_path)
            try:
                conn.execute(
                    "INSERT INTO owner_sessions (token, created_at) VALUES (?, ?)",
                    (token, datetime.now().isoformat(timespec="seconds")),
                )
                conn.commit()
            finally:
                conn.close()
            self.send_json(HTTPStatus.OK, {"token": token})

        def handle_owner_logout(self) -> None:
            conn = get_connection(db_path)
            try:
                token = self.get_owner_token(conn)
                if token:
                    conn.execute("DELETE FROM owner_sessions WHERE token = ?", (token,))
                    conn.commit()
            finally:
                conn.close()
            self.send_json(HTTPStatus.OK, {"ok": True})

        def handle_stylist_photo(self, stylist_id: int) -> None:
            conn = get_connection(db_path)
            try:
                row = conn.execute(
                    "SELECT mime, data FROM stylist_photos WHERE stylist_id = ?", (stylist_id,)
                ).fetchone()
                owner_row = conn.execute("SELECT username FROM stylists WHERE id = ?", (stylist_id,)).fetchone()
            finally:
                conn.close()
            if row:
                mime, data = row["mime"], bytes(row["data"])
            else:
                path = builtin_photo_path(owner_row["username"]) if owner_row else None
                if not path:
                    self.send_json(HTTPStatus.NOT_FOUND, {"error": "Фото не найдено"})
                    return
                mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
                data = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            # в URL есть ?v=<время загрузки>, поэтому можно кэшировать надолго
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def handle_owner_list_stylists(self) -> None:
            conn = get_connection(db_path)
            try:
                if not self.get_owner_token(conn):
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Список мастеров доступен только владельцу салона"})
                    return
                rows = conn.execute("SELECT * FROM stylists ORDER BY id").fetchall()
                upcoming = dict(
                    conn.execute(
                        "SELECT stylist_id, COUNT(*) FROM bookings WHERE status = 'confirmed' GROUP BY stylist_id"
                    ).fetchall()
                )
                stylists = []
                for r in rows:
                    item = stylist_row_to_public_dict(conn, r)
                    item["upcoming"] = upcoming.get(r["id"], 0)
                    item["username"] = r["username"]
                    stylists.append(item)
            finally:
                conn.close()
            self.send_json(
                HTTPStatus.OK,
                {
                    "stylists": stylists,
                    "categories": [{"value": k, "label": v} for k, v in STYLIST_CATEGORIES.items()],
                },
            )

        def handle_owner_create_stylist(self) -> None:
            data = self.read_json_body(max_bytes=6_000_000)
            if data is None:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Некорректные данные или слишком большое фото"})
                return

            conn = get_connection(db_path)
            try:
                # Добавить мастера можно из кабинета салона (токен владельца)
                # или из «Кабинета мастера» на сайте — тогда нужен PIN салона.
                salon_pin = str(data.get("salon_pin", "") or "").strip()
                has_token = bool(self.get_owner_token(conn))
                if not has_token:
                    if not salon_pin:
                        self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Добавлять мастеров может только владелец салона"})
                        return
                    # PIN салона защищён от подбора так же, как вход владельца
                    wait = guard.seconds_left(self.owner_key())
                    if wait:
                        self.send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": lock_message(wait)})
                        return
                    if not owner_pin_matches(salon_pin):
                        guard.failed(self.owner_key())
                        self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Неверный PIN салона"})
                        return
                    guard.succeeded(self.owner_key())
                try:
                    item = clean_new_stylist(data)
                except ValueError as exc:
                    self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return

                try:
                    cur = conn.execute(
                        """
                        INSERT INTO stylists (
                            username, pin_hash, name, title, category, category_label,
                            location, experience, rating, reviews_count, work_hours,
                            bio, accent, initials, is_available
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 5.0, 0, ?, ?, '#d4b072', ?, 1)
                        """,
                        (
                            item["username"],
                            hash_pin(item["pin"]),
                            item["name"],
                            item["title"],
                            item["category"],
                            item["category_label"],
                            item["location"],
                            item["experience"],
                            item["work_hours"],
                            item["bio"],
                            item["initials"],
                        ),
                    )
                except sqlite3.IntegrityError:
                    self.send_json(HTTPStatus.CONFLICT, {"error": f"Логин «{item['username']}» уже занят — придумайте другой"})
                    return

                sid = cur.lastrowid
                conn.executemany(
                    "INSERT INTO services (stylist_id, name, price, duration_min) VALUES (?, ?, ?, ?)",
                    [(sid, n, p, d) for n, p, d in item["services"]],
                )
                if item["photo"]:
                    mime, raw = item["photo"]
                    conn.execute(
                        "INSERT INTO stylist_photos (stylist_id, mime, data, updated_at) VALUES (?, ?, ?, ?)",
                        (sid, mime, raw, datetime.now().isoformat(timespec="seconds")),
                    )
                conn.commit()
                row = conn.execute("SELECT * FROM stylists WHERE id = ?", (sid,)).fetchone()
                created = stylist_row_to_public_dict(conn, row)
            finally:
                conn.close()

            self.send_json(HTTPStatus.CREATED, {"stylist": created, "message": f"Мастер {created['name']} добавлен"})

        def handle_owner_report(self, query: dict) -> None:
            date_from = (query.get("from", [""])[0] or "").strip() or "0000-01-01"
            date_to = (query.get("to", [""])[0] or "").strip() or "9999-12-31"
            for value in (date_from, date_to):
                if value not in ("0000-01-01", "9999-12-31"):
                    try:
                        date.fromisoformat(value)
                    except ValueError:
                        self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Неверный формат даты (YYYY-MM-DD)"})
                        return

            conn = get_connection(db_path)
            try:
                if not self.get_owner_token(conn):
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Отчёт доступен только владельцу салона"})
                    return

                stylists = conn.execute("SELECT id, name, title, username, is_active FROM stylists ORDER BY id").fetchall()
                bookings = conn.execute(
                    """
                    SELECT stylist_id, service_name, price, client_phone, booking_date, status
                    FROM bookings
                    WHERE booking_date BETWEEN ? AND ?
                    """,
                    (date_from, date_to),
                ).fetchall()
                expenses = conn.execute(
                    """
                    SELECT stylist_id, category, amount
                    FROM expenses
                    WHERE expense_date BETWEEN ? AND ?
                    """,
                    (date_from, date_to),
                ).fetchall()
            finally:
                conn.close()

            per_stylist = {
                st["id"]: {
                    "stylist_id": st["id"],
                    "name": st["name"],
                    "title": st["title"],
                    "is_active": bool(st["is_active"]),
                    "visits": 0,
                    "upcoming": 0,
                    "cancelled": 0,
                    "revenue": 0,
                    "expected": 0,
                    "expenses": 0,
                    "clients": set(),
                }
                for st in stylists
            }
            services: dict[str, dict] = {}
            days: dict[str, dict] = {}
            expense_categories: dict[str, int] = {}
            all_clients: set[str] = set()

            for b in bookings:
                row = per_stylist.get(b["stylist_id"])
                if row is None:
                    continue
                if b["status"] == "completed":
                    row["visits"] += 1
                    row["revenue"] += b["price"]
                    phone = "".join(ch for ch in b["client_phone"] if ch.isdigit())
                    row["clients"].add(phone)
                    all_clients.add(phone)
                    svc = services.setdefault(b["service_name"], {"name": b["service_name"], "count": 0, "revenue": 0})
                    svc["count"] += 1
                    svc["revenue"] += b["price"]
                    day = days.setdefault(b["booking_date"], {"date": b["booking_date"], "visits": 0, "revenue": 0})
                    day["visits"] += 1
                    day["revenue"] += b["price"]
                elif b["status"] == "confirmed":
                    row["upcoming"] += 1
                    row["expected"] += b["price"]
                elif b["status"] == "cancelled":
                    row["cancelled"] += 1

            for e in expenses:
                row = per_stylist.get(e["stylist_id"])
                if row is not None:
                    row["expenses"] += e["amount"]
                expense_categories[e["category"]] = expense_categories.get(e["category"], 0) + e["amount"]

            stylist_rows = []
            for row in per_stylist.values():
                clients = row.pop("clients")
                row["unique_clients"] = len(clients)
                row["profit"] = row["revenue"] - row["expenses"]
                row["avg_check"] = round(row["revenue"] / row["visits"]) if row["visits"] else 0
                stylist_rows.append(row)
            stylist_rows.sort(key=lambda r: (r["revenue"], r["visits"]), reverse=True)

            visits = sum(r["visits"] for r in stylist_rows)
            revenue = sum(r["revenue"] for r in stylist_rows)
            total_expenses = sum(r["expenses"] for r in stylist_rows)
            totals = {
                "visits": visits,
                "unique_clients": len(all_clients),
                "upcoming": sum(r["upcoming"] for r in stylist_rows),
                "cancelled": sum(r["cancelled"] for r in stylist_rows),
                "revenue": revenue,
                "expected": sum(r["expected"] for r in stylist_rows),
                "expenses": total_expenses,
                "profit": revenue - total_expenses,
                "avg_check": round(revenue / visits) if visits else 0,
            }

            self.send_json(
                HTTPStatus.OK,
                {
                    "from": None if date_from == "0000-01-01" else date_from,
                    "to": None if date_to == "9999-12-31" else date_to,
                    "totals": totals,
                    "stylists": stylist_rows,
                    "top_services": sorted(services.values(), key=lambda s: s["revenue"], reverse=True)[:8],
                    "days": sorted(days.values(), key=lambda d: d["date"]),
                    "expense_categories": [
                        {"category": k, "amount": v}
                        for k, v in sorted(expense_categories.items(), key=lambda kv: kv[1], reverse=True)
                    ],
                },
            )

        def parse_analytics_range(self, query: dict) -> tuple[date | None, date | None] | None:
            raw_from = (query.get("from", [""])[0] or "").strip()
            raw_to = (query.get("to", [""])[0] or "").strip()
            try:
                d_from = date.fromisoformat(raw_from) if raw_from else None
                d_to = date.fromisoformat(raw_to) if raw_to else None
            except ValueError:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Неверный формат даты (YYYY-MM-DD)"})
                return None
            return d_from, d_to

        def handle_owner_analytics(self, query: dict) -> None:
            parsed = self.parse_analytics_range(query)
            if parsed is None:
                return
            conn = get_connection(db_path)
            try:
                if not self.get_owner_token(conn):
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Аналитика доступна только владельцу салона"})
                    return
                stylists = conn.execute(
                    "SELECT id, name, category_label FROM stylists WHERE is_active = 1 "
                    "OR id IN (SELECT DISTINCT stylist_id FROM bookings) ORDER BY id"
                ).fetchall()
                all_bookings = conn.execute(
                    """
                    SELECT stylist_id, service_name, price, client_name, client_phone,
                           booking_date, booking_time, status, duration_min
                    FROM bookings
                    ORDER BY booking_date, booking_time
                    """
                ).fetchall()
                all_expenses = conn.execute("SELECT stylist_id, amount, expense_date FROM expenses").fetchall()
            finally:
                conn.close()

            try:
                result = build_analytics(stylists, all_bookings, all_expenses, *parsed, personal=False)
            except ValueError as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self.send_json(HTTPStatus.OK, result)

        def handle_stylist_analytics(self, query: dict) -> None:
            parsed = self.parse_analytics_range(query)
            if parsed is None:
                return
            conn = get_connection(db_path)
            try:
                stylist = self.get_authenticated_stylist(conn)
                if not stylist:
                    self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Аналитика доступна только из личного кабинета стилиста"})
                    return
                # Только свои записи и расходы — данные других мастеров не покидают сервер
                all_bookings = conn.execute(
                    """
                    SELECT stylist_id, service_name, price, client_name, client_phone,
                           booking_date, booking_time, status, duration_min
                    FROM bookings
                    WHERE stylist_id = ?
                    ORDER BY booking_date, booking_time
                    """,
                    (stylist["id"],),
                ).fetchall()
                all_expenses = conn.execute(
                    "SELECT stylist_id, amount, expense_date FROM expenses WHERE stylist_id = ?",
                    (stylist["id"],),
                ).fetchall()
            finally:
                conn.close()

            me = {"id": stylist["id"], "name": stylist["name"], "category_label": stylist["category_label"]}
            try:
                result = build_analytics([me], all_bookings, all_expenses, *parsed, personal=True)
            except ValueError as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            result["stylist_id"] = stylist["id"]
            self.send_json(HTTPStatus.OK, result)

        def serve_static(self, req_path: str) -> None:
            rel = "index.html" if req_path in ("/", "") else req_path.lstrip("/")
            if rel.rstrip("/") == "salon":
                rel = "salon.html"
            elif rel.rstrip("/") == "privacy":
                rel = "privacy.html"
            target = (STATIC_DIR / rel).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                target = STATIC_DIR / "index.html"

            if not target.is_file():
                self.send_response(HTTPStatus.NOT_FOUND)
                self.end_headers()
                return

            ctype, _ = mimetypes.guess_type(str(target))
            if not ctype:
                ctype = "application/octet-stream"
            if ctype.startswith("text/") or ctype == "application/javascript":
                ctype = f"{ctype}; charset=utf-8"

            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.end_headers()
            self.wfile.write(data)

    # features.py обращается к защите от подбора через обработчик
    SayramHandler.guard = guard
    SayramHandler.client_guard = client_guard
    SayramHandler.account_guard = account_guard
    SayramHandler.rate = rate
    return SayramHandler


def create_server(host: str = "127.0.0.1", port: int = 8000, db_path: Path = DEFAULT_DB_PATH) -> ThreadingHTTPServer:
    init_db(db_path)
    return ThreadingHTTPServer((host, port), make_handler(db_path))


def owner_pin_problem() -> str | None:
    if not OWNER_PIN:
        return "не задан SALON_OWNER_PIN"
    if len(OWNER_PIN) < MIN_OWNER_PIN_LEN:
        return f"SALON_OWNER_PIN слишком короткий (нужно не меньше {MIN_OWNER_PIN_LEN} символов)"
    if len(set(OWNER_PIN)) == 1 or OWNER_PIN in "0123456789" or OWNER_PIN in "9876543210":
        return "SALON_OWNER_PIN слишком простой"
    return None


USAGE = """Использование:
  python app.py                 запустить сайт (нужен SALON_OWNER_PIN в окружении или в файле .env)
  python app.py --seed-demo     заполнить ПУСТУЮ базу демо-мастерами (PIN выдаются случайные)
  python app.py --reset-pins    выдать всем мастерам новые случайные PIN (старые перестают работать)
  python app.py --backup        сделать копию базы в папку backups/
"""


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else ""
    if command in ("-h", "--help"):
        print(USAGE)
        return 0
    if command == "--backup":
        init_db(DEFAULT_DB_PATH)
        print("Копия базы:", backup_db(DEFAULT_DB_PATH, "manual"))
        return 0
    if command == "--seed-demo":
        try:
            pins = seed_demo(DEFAULT_DB_PATH)
        except RuntimeError as exc:
            print("Ошибка:", exc)
            return 1
        print("Демо-мастера добавлены. Логины и PIN (сохраните, повторно не показываются):")
        for username, pin in pins.items():
            print(f"  {username:<10} {pin}")
        return 0
    if command == "--reset-pins":
        init_db(DEFAULT_DB_PATH)
        print("Копия базы:", backup_db(DEFAULT_DB_PATH, "before-reset-pins"))
        pins = reset_all_pins(DEFAULT_DB_PATH)
        print("Новые PIN мастеров (сохраните, повторно не показываются; все входы в кабинеты закрыты):")
        for username, pin in pins.items():
            print(f"  {username:<10} {pin}")
        return 0
    if command:
        print(USAGE)
        return 2

    problem = owner_pin_problem()
    if problem:
        print(f"Сервер не запущен: {problem}.")
        print("Создайте файл .env рядом с app.py со строкой:  SALON_OWNER_PIN=<ваш PIN, от 6 цифр>")
        return 1

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    server = create_server(host, port, DEFAULT_DB_PATH)
    print(f"Sayram Style server running at http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
