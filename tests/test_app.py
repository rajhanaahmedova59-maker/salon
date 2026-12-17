import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

os.environ["SALON_OWNER_PIN"] = "739214"  # тестовый PIN владельца, до импорта app
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as sayram_app  # noqa: E402

# PIN демо-мастеров только для тестов (в коде сайта PIN больше нет)
TEST_PINS = {
    "iroda": "1111", "shabnam": "2222", "manzura": "3333", "dilnoza": "4444",
    "shahzoda": "5555", "nilufar": "7777", "gulbahor": "8888", "zuhra": "0000",
}


def make_visit_past(db_path: Path, booking_id: int, days_ago: int = 1) -> str:
    """Переносит запись в прошлое (выполненной можно отметить только прошедший визит)."""
    day = (date.today() - timedelta(days=days_ago)).isoformat()
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE bookings SET booking_date = ? WHERE id = ?", (day, booking_id))
    conn.commit()
    conn.close()
    return day


class InMemoryRequest:
    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        if "r" in mode:
            return self._rfile
        return self._wfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)

    def close(self) -> None:
        pass


class DummyServer:
    server_name = "localhost"
    server_port = 8000


class SayramStylistsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"
        sayram_app.init_db(self.db_path)
        sayram_app.seed_demo(self.db_path, pins=TEST_PINS)
        self.handler_cls = sayram_app.make_handler(self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def request_json(self, method: str, path: str, body: dict | None = None, token: str | None = None) -> tuple[int, dict]:
        headers = [f"{method} {path} HTTP/1.1", "Host: localhost", "Connection: close"]
        raw_body = b""
        if body is not None:
            if method == "POST" and path == "/api/bookings" and "consent" not in body:
                body = {**body, "consent": True}
            raw_body = json.dumps(body).encode("utf-8")
            headers.append("Content-Type: application/json")
            headers.append(f"Content-Length: {len(raw_body)}")
        if token:
            headers.append(f"Authorization: Bearer {token}")
        raw_req = ("\r\n".join(headers) + "\r\n\r\n").encode("utf-8") + raw_body

        req = InMemoryRequest(raw_req)
        self.handler_cls(req, ("127.0.0.1", 50000), DummyServer())
        raw_resp = req._wfile.getvalue()
        head, resp_body = raw_resp.split(b"\r\n\r\n", 1)
        status_line = head.split(b"\r\n", 1)[0].decode("utf-8")
        status_code = int(status_line.split(" ")[1])
        return status_code, json.loads(resp_body.decode("utf-8"))

    def request_raw(self, method: str, path: str) -> tuple[int, bytes]:
        raw_req = f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode("utf-8")
        req = InMemoryRequest(raw_req)
        self.handler_cls(req, ("127.0.0.1", 50000), DummyServer())
        raw_resp = req._wfile.getvalue()
        head, resp_body = raw_resp.split(b"\r\n\r\n", 1)
        status_line = head.split(b"\r\n", 1)[0].decode("utf-8")
        status_code = int(status_line.split(" ")[1])
        return status_code, resp_body

    def login(self, username: str, pin: str) -> str:
        status, data = self.request_json("POST", "/api/stylist/login", {"username": username, "pin": pin})
        self.assertEqual(status, 200)
        return data["token"]

    def test_static_files_served(self) -> None:
        status, html = self.request_raw("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"SAYRAM STYLE", html)
        self.assertIn(b'lang="ru"', html)

    def test_eight_stylists_seeded_with_services_and_prices(self) -> None:
        status, data = self.request_json("GET", "/api/stylists")
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 8)
        for stylist in data["stylists"]:
            self.assertTrue(stylist["name"])
            self.assertTrue(stylist["location"])
            self.assertGreaterEqual(len(stylist["services"]), 4)
            for svc in stylist["services"]:
                self.assertGreater(svc["price"], 0)

    def test_public_endpoints_never_expose_client_pii(self) -> None:
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        _, stylists_resp = self.request_json("GET", "/api/stylists")
        raw_stylists = json.dumps(stylists_resp, ensure_ascii=False)
        self.assertNotIn("Давронбек", raw_stylists)
        self.assertNotIn("+7 701 442", raw_stylists)

        status, avail = self.request_json("GET", f"/api/stylists/1/availability?date={tomorrow}")
        self.assertEqual(status, 200)
        raw_avail = json.dumps(avail, ensure_ascii=False)
        self.assertNotIn("Давронбек", raw_avail)
        self.assertNotIn("+7 701 442", raw_avail)

    def test_booking_accepts_when_free_and_blocks_double_or_busy(self) -> None:
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        _, stylists_resp = self.request_json("GET", "/api/stylists")
        s1 = stylists_resp["stylists"][0]
        svc_id = s1["services"][0]["id"]

        # Book free slot 15:00 -> auto-accepted (201)
        status, created = self.request_json(
            "POST",
            "/api/bookings",
            {
                "stylist_id": s1["id"],
                "service_id": svc_id,
                "booking_date": tomorrow,
                "booking_time": "15:00",
                "client_name": "Олимжон",
                "client_phone": "+7 701 555 44 33",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(created["booking"]["status"], "confirmed")

        # Double booking same slot -> 409 Conflict
        status2, err2 = self.request_json(
            "POST",
            "/api/bookings",
            {
                "stylist_id": s1["id"],
                "service_id": svc_id,
                "booking_date": tomorrow,
                "booking_time": "15:00",
                "client_name": "Другой Клиент",
                "client_phone": "+7 701 999 00 11",
            },
        )
        self.assertEqual(status2, 409)
        self.assertIn("занят", err2["error"].lower())

        # Stylist marks self busy (break) -> only today is closed, other days stay open
        token = self.login("iroda", "1111")
        st_status, _ = self.request_json("PATCH", "/api/stylist/status", {"is_available": False}, token=token)
        self.assertEqual(st_status, 200)

        status3, _ = self.request_json(
            "POST",
            "/api/bookings",
            {
                "stylist_id": s1["id"],
                "service_id": svc_id,
                "booking_date": tomorrow,
                "booking_time": "16:00",
                "client_name": "Шухрат",
                "client_phone": "+7 705 111 22 33",
            },
        )
        self.assertEqual(status3, 201)

        today_iso = date.today().isoformat()
        avail_status, avail = self.request_json(
            "GET", f"/api/stylists/{s1['id']}/availability?date={today_iso}"
        )
        self.assertEqual(avail_status, 200)
        self.assertTrue(avail["paused_this_day"])
        self.assertFalse(any(slot["is_free"] for slot in avail["slots"]))

        avail_status2, avail2 = self.request_json(
            "GET", f"/api/stylists/{s1['id']}/availability?date={tomorrow}"
        )
        self.assertFalse(avail2["paused_this_day"])
        self.assertTrue(any(slot["is_free"] for slot in avail2["slots"]))

    def test_stylist_cannot_see_or_modify_other_stylist_clients(self) -> None:
        # Unauthenticated access rejected
        unauth_status, _ = self.request_json("GET", "/api/stylist/bookings")
        self.assertEqual(unauth_status, 401)

        token_iroda = self.login("iroda", "1111")
        token_shabnam = self.login("shabnam", "2222")

        st1, iroda_data = self.request_json("GET", "/api/stylist/bookings", token=token_iroda)
        st2, shabnam_data = self.request_json("GET", "/api/stylist/bookings", token=token_shabnam)
        self.assertEqual(st1, 200)
        self.assertEqual(st2, 200)

        iroda_clients = {b["client_name"] for b in iroda_data["bookings"]}
        shabnam_clients = {b["client_name"] for b in shabnam_data["bookings"]}

        self.assertIn("Малика Каримова", iroda_clients)
        self.assertNotIn("Малика Рустамова", iroda_clients)

        self.assertIn("Малика Рустамова", shabnam_clients)
        self.assertNotIn("Малика Каримова", shabnam_clients)

        # Attempting to pass another stylist_id explicitly -> 403 Forbidden
        forb_status, _ = self.request_json("GET", "/api/stylist/bookings?stylist_id=2", token=token_iroda)
        self.assertEqual(forb_status, 403)

        # Attempting to update Shabnam's booking using Iroda's token -> 403 Forbidden
        shabnam_booking_id = shabnam_data["bookings"][0]["id"]
        patch_status, _ = self.request_json(
            "PATCH",
            f"/api/stylist/bookings/{shabnam_booking_id}",
            {"status": "cancelled"},
            token=token_iroda,
        )
        self.assertEqual(patch_status, 403)

    def test_faqs_list_and_create(self) -> None:
        status, data = self.request_json("GET", "/api/faqs")
        self.assertEqual(status, 200)
        initial_count = len(data["faqs"])
        self.assertGreaterEqual(initial_count, 7)

        c_status, created = self.request_json(
            "POST",
            "/api/faqs",
            {"asked_by": "Рустам", "topic": "Порядок записи", "question": "Можно ли записаться вечером на 19:00?"},
        )
        self.assertEqual(c_status, 201)
        self.assertIn("19:00", created["faq"]["question"])

        # без ответа салона вопрос на сайте не виден
        _, after = self.request_json("GET", "/api/faqs")
        self.assertEqual(len(after["faqs"]), initial_count)

    def test_salon_page_is_separate(self) -> None:
        status, html = self.request_raw("GET", "/salon")
        self.assertEqual(status, 200)
        self.assertIn("owner-login-form".encode(), html)
        self.assertIn(b"/salon.js", html)

        # На публичном сайте нет отчёта салона — только ссылка на /salon
        _, index_html = self.request_raw("GET", "/")
        self.assertNotIn(b"owner-login-form", index_html)
        self.assertIn(b'href="/salon"', index_html)

    def test_owner_report(self) -> None:
        # Без входа и с неверным PIN — отказ
        st, _ = self.request_json("GET", "/api/owner/report")
        self.assertEqual(st, 401)
        st, _ = self.request_json("POST", "/api/owner/login", {"pin": "0000-wrong"})
        self.assertEqual(st, 401)

        # Токен стилиста не открывает отчёт салона
        stylist_token = self.login("iroda", "1111")
        st, _ = self.request_json("GET", "/api/owner/report", token=stylist_token)
        self.assertEqual(st, 401)

        st, data = self.request_json("POST", "/api/owner/login", {"pin": sayram_app.OWNER_PIN})
        self.assertEqual(st, 200)
        owner_token = data["token"]

        # Выполненная запись + расход у Ироды
        today = date.today().isoformat()
        _, bookings = self.request_json("GET", "/api/stylist/bookings", token=stylist_token)
        booking = bookings["bookings"][0]
        make_visit_past(self.db_path, booking["id"])
        st, _ = self.request_json(
            "PATCH", f"/api/stylist/bookings/{booking['id']}", {"status": "completed"}, token=stylist_token
        )
        self.assertEqual(st, 200)
        st, _ = self.request_json(
            "POST",
            "/api/stylist/expenses",
            {"title": "Краска", "category": "Материалы", "amount": 3000, "expense_date": today},
            token=stylist_token,
        )
        self.assertEqual(st, 201)

        st, report = self.request_json("GET", "/api/owner/report", token=owner_token)
        self.assertEqual(st, 200)
        self.assertEqual(len(report["stylists"]), 8)
        iroda = next(r for r in report["stylists"] if r["name"].startswith("Ирода"))
        self.assertEqual(iroda["visits"], 1)
        self.assertEqual(iroda["revenue"], booking["price"])
        self.assertEqual(iroda["expenses"], 3000)
        self.assertEqual(iroda["profit"], booking["price"] - 3000)
        self.assertEqual(report["totals"]["visits"], 1)
        self.assertEqual(report["totals"]["expenses"], 3000)

        # Фильтр по датам: период в прошлом — пусто
        st, empty = self.request_json("GET", "/api/owner/report?from=2000-01-01&to=2000-01-31", token=owner_token)
        self.assertEqual(st, 200)
        self.assertEqual(empty["totals"]["visits"], 0)
        self.assertEqual(empty["totals"]["expenses"], 0)

        st, _ = self.request_json("GET", "/api/owner/report?from=bad", token=owner_token)
        self.assertEqual(st, 400)


    def test_owner_analytics(self) -> None:
        st, _ = self.request_json("GET", "/api/owner/analytics")
        self.assertEqual(st, 401)

        _, data = self.request_json("POST", "/api/owner/login", {"pin": sayram_app.OWNER_PIN})
        owner_token = data["token"]

        stylist_token = self.login("iroda", "1111")
        _, bookings = self.request_json("GET", "/api/stylist/bookings", token=stylist_token)
        booking = bookings["bookings"][0]
        day = make_visit_past(self.db_path, booking["id"])
        st, _ = self.request_json("PATCH", f"/api/stylist/bookings/{booking['id']}", {"status": "completed"}, token=stylist_token)
        self.assertEqual(st, 200)

        st, a = self.request_json("GET", f"/api/owner/analytics?from={day}&to={day}", token=owner_token)
        self.assertEqual(st, 200)
        self.assertEqual(a["current"]["visits"], 1)
        self.assertEqual(a["current"]["revenue"], booking["price"])
        # прошлый период — предыдущий день такой же длины
        prev_day = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        self.assertEqual(a["previous"]["from"], prev_day)
        self.assertEqual(a["previous"]["to"], prev_day)
        self.assertEqual(a["clients"]["total"], 1)
        self.assertEqual(a["clients"]["new"], 1)
        self.assertEqual(len(a["top_clients"]), 1)
        iroda = next(o for o in a["occupancy"] if o["name"].startswith("Ирода"))
        self.assertGreaterEqual(iroda["booked"], 1)
        self.assertEqual(iroda["slots"], len(sayram_app.TIME_SLOTS))
        wd = date.fromisoformat(day).weekday()
        self.assertGreaterEqual(a["weekdays"][wd]["bookings"], 1)
        self.assertEqual(len(a["hours"]), len(sayram_app.TIME_SLOTS))
        self.assertTrue(a["insights"])

        st, _ = self.request_json("GET", "/api/owner/analytics?from=2026-12-10&to=2026-12-01", token=owner_token)
        self.assertEqual(st, 400)

    def owner_token(self) -> str:
        _, data = self.request_json("POST", "/api/owner/login", {"pin": sayram_app.OWNER_PIN})
        return data["token"]

    def new_stylist_payload(self, **overrides) -> dict:
        # минимальный PNG 1×1
        png = (
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        payload = {
            "name": "Камила Ахмедова",
            "title": "Мастер маникюра",
            "category": "makeup",
            "experience_years": 3,
            "location": "Центр Сайрама, ул. Ибрагим Ата 20",
            "work_start": "10:00",
            "work_end": "18:00",
            "bio": "Аккуратный маникюр и покрытие гель-лаком.",
            "username": "kamila",
            "pin": "4825",
            "services": [
                {"name": "Маникюр + гель-лак", "price": 6000, "duration_min": 90},
                {"name": "Снятие покрытия", "price": 1500, "duration_min": 20},
            ],
            "photo": f"data:image/png;base64,{png}",
        }
        payload.update(overrides)
        return payload

    def test_owner_adds_stylist(self) -> None:
        st, _ = self.request_json("POST", "/api/owner/stylists", self.new_stylist_payload())
        self.assertEqual(st, 401)
        st, _ = self.request_json("GET", "/api/owner/stylists")
        self.assertEqual(st, 401)

        token = self.owner_token()
        st, res = self.request_json("POST", "/api/owner/stylists", self.new_stylist_payload(), token=token)
        self.assertEqual(st, 201)
        created = res["stylist"]
        self.assertEqual(created["category_label"], "Макияж и брови")
        self.assertEqual(created["experience"], "3 года опыта")
        self.assertEqual(created["work_hours"], "10:00 – 18:00")
        self.assertEqual(created["initials"], "КА")
        self.assertEqual(len(created["services"]), 2)
        self.assertTrue(created["photo"].startswith(f"/api/stylists/{created['id']}/photo"))

        # виден на сайте и в списке владельца
        _, public = self.request_json("GET", "/api/stylists")
        self.assertEqual(public["total"], 9)
        _, owner_list = self.request_json("GET", "/api/owner/stylists", token=token)
        self.assertIn("kamila", [s["username"] for s in owner_list["stylists"]])
        self.assertEqual(len(owner_list["categories"]), 4)

        # фото отдаётся как картинка
        st, body = self.request_raw("GET", created["photo"])
        self.assertEqual(st, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))

        # мастер может войти в свой кабинет
        self.login("kamila", "4825")

        # тот же логин второй раз — конфликт
        st, err = self.request_json("POST", "/api/owner/stylists", self.new_stylist_payload(), token=token)
        self.assertEqual(st, 409)
        self.assertIn("kamila", err["error"])

    def test_public_list_hides_logins(self) -> None:
        _, data = self.request_json("GET", "/api/stylists")
        for s in data["stylists"]:
            self.assertNotIn("username", s)
            self.assertNotIn("iroda", json.dumps(s))  # ни в полях, ни в адресе фото
        st, body = self.request_raw("GET", data["stylists"][0]["photo"])
        self.assertEqual(st, 200)
        self.assertTrue(body)

    def test_stylist_changes_pin(self) -> None:
        st, _ = self.request_json("POST", "/api/stylist/pin", {"current_pin": "1111", "new_pin": "5830"})
        self.assertEqual(st, 401)

        token = self.login("iroda", "1111")
        other_device = self.login("iroda", "1111")  # кто-то вошёл со старым PIN

        bad = [
            ({"current_pin": "0000", "new_pin": "5830"}, "Текущий PIN"),
            ({"current_pin": "1111", "new_pin": "58a0"}, "4 цифр"),
            ({"current_pin": "1111", "new_pin": "1111"}, "совпадает"),
            ({"current_pin": "1111", "new_pin": "7777"}, "одинаковых"),
            ({"current_pin": "1111", "new_pin": "3456"}, "подряд"),
        ]
        for body, text in bad:
            st, err = self.request_json("POST", "/api/stylist/pin", body, token=token)
            self.assertEqual(st, 400, body)
            self.assertIn(text, err["error"])

        st, res = self.request_json("POST", "/api/stylist/pin", {"current_pin": "1111", "new_pin": "5830"}, token=token)
        self.assertEqual(st, 200)
        self.assertEqual(res["closed_sessions"], 1)

        # старый PIN больше не подходит, новый — подходит
        st, _ = self.request_json("POST", "/api/stylist/login", {"username": "iroda", "pin": "1111"})
        self.assertEqual(st, 401)
        self.login("iroda", "5830")
        # текущий вход остался, второй (со старым PIN) закрыт
        st, _ = self.request_json("GET", "/api/stylist/me", token=token)
        self.assertEqual(st, 200)
        st, _ = self.request_json("GET", "/api/stylist/me", token=other_device)
        self.assertEqual(st, 401)

    def test_pin_bruteforce_is_locked(self) -> None:
        for _ in range(sayram_app.LoginGuard.MAX_FAILS):
            st, _ = self.request_json("POST", "/api/stylist/login", {"username": "iroda", "pin": "9999"})
            self.assertEqual(st, 401)
        # даже верный PIN теперь не пускает — аккаунт временно заблокирован
        st, err = self.request_json("POST", "/api/stylist/login", {"username": "iroda", "pin": "1111"})
        self.assertEqual(st, 429)
        self.assertIn("Попробуйте снова", err["error"])
        # другой мастер не затронут
        self.login("shabnam", "2222")

        # PIN салона: общий счётчик для входа владельца и добавления мастера
        for _ in range(sayram_app.LoginGuard.MAX_FAILS):
            self.request_json("POST", "/api/owner/login", {"pin": "0000"})
        st, _ = self.request_json("POST", "/api/owner/login", {"pin": sayram_app.OWNER_PIN})
        self.assertEqual(st, 429)
        st, _ = self.request_json(
            "POST", "/api/owner/stylists", self.new_stylist_payload(salon_pin=sayram_app.OWNER_PIN)
        )
        self.assertEqual(st, 429)

    def test_add_stylist_from_cabinet_with_salon_pin(self) -> None:
        # без токена владельца, но с PIN салона — можно
        st, res = self.request_json(
            "POST", "/api/owner/stylists",
            self.new_stylist_payload(username="viapin", salon_pin=sayram_app.OWNER_PIN),
        )
        self.assertEqual(st, 201)
        self.login("viapin", "4825")

        # неверный PIN салона — нельзя, мастер не создаётся
        st, err = self.request_json(
            "POST", "/api/owner/stylists", self.new_stylist_payload(username="badpin", salon_pin="0000")
        )
        self.assertEqual(st, 401)
        self.assertIn("PIN салона", err["error"])
        _, public = self.request_json("GET", "/api/stylists")
        self.assertEqual(public["total"], 9)  # 8 исходных + viapin, badpin не создан

        # рубрики доступны публично
        st, cats = self.request_json("GET", "/api/categories")
        self.assertEqual(st, 200)
        self.assertEqual(len(cats["categories"]), 4)

    def test_owner_add_stylist_validation(self) -> None:
        token = self.owner_token()
        bad_cases = [
            {"pin": "12a4"},
            {"username": "Камила"},
            {"category": "barber"},
            {"services": []},
            {"services": [{"name": "Стрижка", "price": 0, "duration_min": 30}]},
            {"work_start": "19:00", "work_end": "10:00"},
            {"name": "К"},
            {"photo": "data:image/png;base64,PHN2Zz48L3N2Zz4="},  # svg под видом png
        ]
        for case in bad_cases:
            st, err = self.request_json("POST", "/api/owner/stylists", self.new_stylist_payload(**case), token=token)
            self.assertEqual(st, 400, case)
            self.assertTrue(err["error"], case)

        # без фото — можно
        st, res = self.request_json(
            "POST", "/api/owner/stylists", self.new_stylist_payload(username="nophoto", photo=None), token=token
        )
        self.assertEqual(st, 201)
        self.assertEqual(res["stylist"]["photo"], "")

    def test_stylist_analytics_only_own_data(self) -> None:
        st, _ = self.request_json("GET", "/api/stylist/analytics")
        self.assertEqual(st, 401)

        iroda = self.login("iroda", "1111")
        shabnam = self.login("shabnam", "2222")

        _, bookings = self.request_json("GET", "/api/stylist/bookings", token=iroda)
        booking = bookings["bookings"][0]
        day = make_visit_past(self.db_path, booking["id"])
        st, _ = self.request_json("PATCH", f"/api/stylist/bookings/{booking['id']}", {"status": "completed"}, token=iroda)
        self.assertEqual(st, 200)

        st, a = self.request_json("GET", f"/api/stylist/analytics?from={day}&to={day}", token=iroda)
        self.assertEqual(st, 200)
        self.assertEqual(a["current"]["visits"], 1)
        self.assertEqual(a["current"]["revenue"], booking["price"])
        self.assertEqual(len(a["occupancy"]), 1)
        self.assertTrue(a["occupancy"][0]["name"].startswith("Ирода"))
        self.assertEqual(a["top_services"][0]["name"], booking["service_name"])
        self.assertEqual(a["top_clients"][0]["phone"], booking["client_phone"])
        self.assertTrue(any("Ваша загрузка" in t for t in a["insights"]))

        # Другой мастер не видит чужой доход и клиентов
        st, other = self.request_json("GET", f"/api/stylist/analytics?from={day}&to={day}", token=shabnam)
        self.assertEqual(st, 200)
        self.assertEqual(other["current"]["revenue"], 0)
        self.assertEqual(other["top_clients"], [])
        self.assertTrue(all(o["name"].startswith("Shabnam") for o in other["occupancy"]))

        st, _ = self.request_json("GET", "/api/stylist/analytics?from=bad", token=iroda)
        self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
