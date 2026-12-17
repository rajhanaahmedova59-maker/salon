import base64
import io
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app as sayram_app  # noqa: E402
import notify  # noqa: E402
from test_app import TEST_PINS, DummyServer, InMemoryRequest, make_visit_past  # noqa: E402

PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 32).decode()
PHONE = "+7 701 555 44 33"


class FeatureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"
        sayram_app.init_db(self.db_path)
        sayram_app.seed_demo(self.db_path, pins=TEST_PINS)
        self.handler_cls = sayram_app.make_handler(self.db_path)
        self.day = (date.today() + timedelta(days=3)).isoformat()
        # предсказуемые скидки: по умолчанию выключены
        self.owner = self.owner_token()
        self.request("PUT", "/api/owner/settings", {"promo_enabled": False, "loyalty_enabled": False}, self.owner)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    # ---------- помощники ----------

    def raw(self, method: str, path: str, body: dict | None = None, token: str | None = None) -> tuple[int, bytes, str]:
        headers = [f"{method} {path} HTTP/1.1", "Host: localhost", "Connection: close"]
        raw_body = b""
        if body is not None:
            raw_body = json.dumps(body).encode("utf-8")
            headers += ["Content-Type: application/json", f"Content-Length: {len(raw_body)}"]
        if token:
            headers.append(f"Authorization: Bearer {token}")
        req = InMemoryRequest(("\r\n".join(headers) + "\r\n\r\n").encode("utf-8") + raw_body)
        self.handler_cls(req, ("127.0.0.1", 50000), DummyServer())
        head, resp = req._wfile.getvalue().split(b"\r\n\r\n", 1)
        lines = head.decode("utf-8").split("\r\n")
        ctype = next((l.split(":", 1)[1].strip() for l in lines if l.lower().startswith("content-type")), "")
        return int(lines[0].split(" ")[1]), resp, ctype

    def request(self, method: str, path: str, body: dict | None = None, token: str | None = None) -> tuple[int, dict]:
        status, resp, _ = self.raw(method, path, body, token)
        return status, json.loads(resp.decode("utf-8"))

    def owner_token(self) -> str:
        _, data = self.request("POST", "/api/owner/login", {"pin": sayram_app.OWNER_PIN})
        return data["token"]

    def login(self, username: str, pin: str) -> str:
        status, data = self.request("POST", "/api/stylist/login", {"username": username, "pin": pin})
        self.assertEqual(status, 200, data)
        return data["token"]

    def stylist(self, sid: int = 1) -> dict:
        _, data = self.request("GET", "/api/stylists")
        return next(s for s in data["stylists"] if s["id"] == sid)

    def book(self, service_id: int, time: str, day: str | None = None, phone: str = PHONE, sid: int = 1):
        return self.request(
            "POST",
            "/api/bookings",
            {
                "stylist_id": sid,
                "service_id": service_id,
                "booking_date": day or self.day,
                "booking_time": time,
                "client_name": "Тест Клиентова",
                "client_phone": phone,
                "consent": True,
            },
        )

    def slots(self, service_id: int, day: str | None = None, sid: int = 1) -> dict:
        _, data = self.request("GET", f"/api/stylists/{sid}/availability?date={day or self.day}&service_id={service_id}")
        return {s["time"]: s for s in data["slots"]}

    # ---------- 1. слоты 30 минут + длительность ----------

    def test_half_hour_slots_respect_service_duration(self) -> None:
        services = self.stylist()["services"]
        long_svc = max(services, key=lambda s: s["duration_min"])
        short_svc = min(services, key=lambda s: s["duration_min"])
        slots = self.slots(short_svc["id"])
        self.assertIn("09:30", slots)
        self.assertIn("10:30", slots)

        st, res = self.book(long_svc["id"], "10:00")
        self.assertEqual(st, 201, res)
        self.assertEqual(res["booking"]["duration_min"], long_svc["duration_min"])

        end = 10 * 60 + long_svc["duration_min"]
        slots = self.slots(short_svc["id"])
        # всё, что начинается во время длинной услуги, занято
        t = 10 * 60
        while t < end:
            key = f"{t // 60:02d}:{t % 60:02d}"
            self.assertFalse(slots[key]["is_free"], key)
            t += 30
        # слот перед ней занят, если короткая услуга не успевает закончиться до 10:00
        if short_svc["duration_min"] > 30:
            self.assertFalse(slots["09:30"]["is_free"])
        first_free = ((end + 29) // 30) * 30
        self.assertTrue(slots[f"{first_free // 60:02d}:{first_free % 60:02d}"]["is_free"])

        st, res = self.book(short_svc["id"], "10:30")
        self.assertEqual(st, 409)

    def test_service_must_fit_before_closing(self) -> None:
        services = self.stylist()["services"]
        long_svc = max(services, key=lambda s: s["duration_min"])
        slots = self.slots(long_svc["id"])
        # iroda работает до 20:00 — последняя запись должна закончиться не позже
        last = max(slots)
        h, m = map(int, last.split(":"))
        self.assertLessEqual(h * 60 + m + long_svc["duration_min"], 20 * 60)
        st, _ = self.book(long_svc["id"], "19:30")
        self.assertEqual(st, 400)

    def test_rejects_off_grid_time(self) -> None:
        svc = self.stylist()["services"][0]
        st, _ = self.book(svc["id"], "10:15")
        self.assertEqual(st, 400)

    # ---------- 8. выходные ----------

    def test_day_off_closes_booking(self) -> None:
        token = self.login("iroda", "1111")
        st, data = self.request("POST", "/api/stylist/days-off", {"from": self.day, "to": self.day}, token)
        self.assertEqual(st, 200)
        self.assertIn(self.day, data["days_off"])
        self.assertIn(self.day, self.stylist()["days_off"])

        svc = self.stylist()["services"][0]
        slots = self.slots(svc["id"])
        self.assertTrue(all(not s["is_free"] and s["status_label"] == "Выходной" for s in slots.values()))
        st, _ = self.book(svc["id"], "12:00")
        self.assertEqual(st, 409)

        st, data = self.request("DELETE", f"/api/stylist/days-off/{self.day}", None, token)
        self.assertEqual(st, 200)
        st, _ = self.book(svc["id"], "12:00")
        self.assertEqual(st, 201)

    def test_day_off_reports_existing_bookings(self) -> None:
        svc = self.stylist()["services"][0]
        self.book(svc["id"], "12:00")
        token = self.login("iroda", "1111")
        _, data = self.request("POST", "/api/stylist/days-off", {"from": self.day}, token)
        self.assertEqual(len(data["conflicts"]), 1)

    # ---------- 3. клиент отменяет / переносит ----------

    def test_client_reschedules_and_cancels(self) -> None:
        svc = self.stylist()["services"][0]
        _, res = self.book(svc["id"], "12:00")
        code = res["booking"]["booking_code"]

        st, _ = self.request("POST", "/api/my-booking", {"code": code, "phone": "+7 700 000 00 00"})
        self.assertEqual(st, 404)
        st, data = self.request("POST", "/api/my-booking", {"code": code.lower(), "phone": "87015554433"})
        self.assertEqual(st, 200)
        self.assertTrue(data["booking"]["can_cancel"])
        self.assertNotIn("client_phone", data["booking"])

        st, data = self.request(
            "POST", "/api/my-booking/reschedule", {"code": code, "phone": PHONE, "date": self.day, "time": "15:00"}
        )
        self.assertEqual(st, 200, data)
        self.assertEqual(data["booking"]["booking_time"], "15:00")
        self.assertTrue(self.slots(svc["id"])["12:00"]["is_free"])
        self.assertFalse(self.slots(svc["id"])["15:00"]["is_free"])

        st, data = self.request("POST", "/api/my-booking/cancel", {"code": code, "phone": PHONE})
        self.assertEqual(st, 200)
        self.assertEqual(data["booking"]["status"], "cancelled")
        self.assertTrue(self.slots(svc["id"])["15:00"]["is_free"])
        st, _ = self.request("POST", "/api/my-booking/cancel", {"code": code, "phone": PHONE})
        self.assertEqual(st, 409)

        token = self.login("iroda", "1111")
        _, mine = self.request("GET", "/api/stylist/bookings", None, token)
        row = next(b for b in mine["bookings"] if b["booking_code"] == code)
        self.assertEqual(row["cancelled_by"], "client")

    def test_client_lookup_is_rate_limited(self) -> None:
        for _ in range(10):
            self.request("POST", "/api/my-booking", {"code": "SYR-1041", "phone": "+7 700 000 00 01"})
        st, _ = self.request("POST", "/api/my-booking", {"code": "SYR-1041", "phone": "+7 701 442 18 90"})
        self.assertEqual(st, 429)

    # ---------- 4. отзывы ----------

    def test_real_reviews_after_completed_visit(self) -> None:
        self.assertEqual(self.stylist()["reviews_count"], 0)  # фейкового рейтинга больше нет
        svc = self.stylist()["services"][0]
        _, res = self.book(svc["id"], "12:00")
        code, bid = res["booking"]["booking_code"], res["booking"]["id"]
        st, _ = self.request("POST", "/api/my-booking/review", {"code": code, "phone": PHONE, "rating": 5})
        self.assertEqual(st, 409)

        token = self.login("iroda", "1111")
        st, _ = self.request("PATCH", f"/api/stylist/bookings/{bid}", {"status": "completed"}, token)
        self.assertEqual(st, 409)  # визит ещё не наступил — отметить нельзя, отзыв тоже
        make_visit_past(self.db_path, bid)
        st, _ = self.request("PATCH", f"/api/stylist/bookings/{bid}", {"status": "completed"}, token)
        self.assertEqual(st, 200)
        st, _ = self.request("POST", "/api/my-booking/review", {"code": code, "phone": PHONE, "rating": 9})
        self.assertEqual(st, 400)
        st, _ = self.request(
            "POST", "/api/my-booking/review", {"code": code, "phone": PHONE, "rating": 4, "text": "Очень красиво"}
        )
        self.assertEqual(st, 201)
        st, _ = self.request("POST", "/api/my-booking/review", {"code": code, "phone": PHONE, "rating": 5})
        self.assertEqual(st, 409)

        s = self.stylist()
        self.assertEqual((s["rating"], s["reviews_count"]), (4.0, 1))
        _, data = self.request("GET", "/api/stylists/1/reviews")
        self.assertEqual(data["reviews"][0]["client_name"], "Тест К.")
        self.assertNotIn("Клиентова", json.dumps(data, ensure_ascii=False))

    # ---------- 12. скидки ----------

    def test_quiet_hours_promo(self) -> None:
        self.request(
            "PUT",
            "/api/owner/settings",
            {"promo_enabled": True, "promo_percent": 20, "promo_days": list(range(7)), "promo_from": "09:00", "promo_to": "12:00"},
            self.owner,
        )
        svc = self.stylist()["services"][0]
        self.assertEqual(self.slots(svc["id"])["10:00"]["promo_percent"], 20)
        self.assertEqual(self.slots(svc["id"])["14:00"]["promo_percent"], 0)
        _, res = self.book(svc["id"], "10:00")
        self.assertEqual(res["booking"]["discount_pct"], 20)
        self.assertEqual(res["booking"]["price"], int(svc["price"] * 0.8) // 100 * 100)
        _, res = self.book(svc["id"], "16:00", phone="+7 702 111 22 33")
        self.assertEqual(res["booking"]["price"], svc["price"])

    def test_loyalty_every_nth_visit(self) -> None:
        self.request("PUT", "/api/owner/settings", {"loyalty_enabled": True, "loyalty_every": 2, "loyalty_percent": 10}, self.owner)
        svc = self.stylist()["services"][0]
        _, first = self.book(svc["id"], "10:00")
        self.assertEqual(first["booking"]["discount_pct"], 0)
        token = self.login("iroda", "1111")
        make_visit_past(self.db_path, first["booking"]["id"])
        st, _ = self.request("PATCH", f"/api/stylist/bookings/{first['booking']['id']}", {"status": "completed"}, token)
        self.assertEqual(st, 200)
        _, second = self.book(svc["id"], "14:00", phone="8 701 555 44 33")  # тот же номер в другом формате
        self.assertEqual(second["booking"]["discount_pct"], 10)
        self.assertIn("визит", second["booking"]["discount_reason"])

    def test_settings_validation_and_public_contacts(self) -> None:
        st, _ = self.request("PUT", "/api/owner/settings", {"promo_from": "12:00", "promo_to": "10:00"}, self.owner)
        self.assertEqual(st, 400)
        st, _ = self.request("PUT", "/api/owner/settings", {"whatsapp": "12"}, self.owner)
        self.assertEqual(st, 400)
        st, _ = self.request("PUT", "/api/owner/settings", {"whatsapp": "+7 701 123 45 67", "instagram": "@sayram.style"}, self.owner)
        self.assertEqual(st, 200)
        _, data = self.request("GET", "/api/salon")
        self.assertEqual(data["whatsapp"], "77011234567")
        self.assertEqual(data["instagram"], "sayram.style")
        st, _ = self.request("PUT", "/api/owner/settings", {"promo_enabled": True})
        self.assertEqual(st, 401)

    # ---------- 6. портфолио ----------

    def test_portfolio(self) -> None:
        token = self.login("iroda", "1111")
        st, data = self.request("POST", "/api/stylist/portfolio", {"photo": PNG, "caption": "Локоны"}, token)
        self.assertEqual(st, 201)
        pid = data["items"][0]["id"]
        _, pub = self.request("GET", "/api/stylists/1/portfolio")
        self.assertEqual(len(pub["items"]), 1)
        st, body, ctype = self.raw("GET", f"/api/portfolio/{pid}")
        self.assertEqual((st, ctype), (200, "image/png"))
        self.assertTrue(body.startswith(b"\x89PNG"))

        other = self.login("shabnam", "2222")
        st, _ = self.request("DELETE", f"/api/stylist/portfolio/{pid}", None, other)
        self.assertEqual(st, 404)
        st, _ = self.request("POST", "/api/stylist/portfolio", {"photo": "data:image/png;base64,AAAA"}, token)
        self.assertEqual(st, 400)
        st, _ = self.request("DELETE", f"/api/stylist/portfolio/{pid}", None, token)
        self.assertEqual(st, 200)

    # ---------- 9. мастер редактирует профиль и услуги ----------

    def test_stylist_edits_profile_and_services(self) -> None:
        token = self.login("iroda", "1111")
        st, data = self.request("GET", "/api/stylist/profile", None, token)
        self.assertEqual(st, 200)
        services = data["profile"]["services"]
        _, booked = self.book(services[1]["id"], "12:00")

        new_services = [
            {"id": services[0]["id"], "name": "Новое название", "price": 9900, "duration_min": 90},
            {"name": "Новая услуга", "price": 3000, "duration_min": 30},
        ]
        st, data = self.request(
            "PATCH",
            "/api/stylist/profile",
            {"title": "Визажист", "work_start": "10:00", "work_end": "18:00", "services": new_services,
             "instagram": "https://instagram.com/iroda.style/", "photo": PNG},
            token,
        )
        self.assertEqual(st, 200, data)
        pub = self.stylist()
        self.assertEqual(pub["title"], "Визажист")
        self.assertEqual(pub["instagram"], "iroda.style")
        self.assertEqual([s["name"] for s in pub["services"]], ["Новое название", "Новая услуга"])
        self.assertNotEqual(pub["photo"], "")
        # запись на скрытую услугу осталась
        _, mine = self.request("GET", "/api/stylist/bookings", None, token)
        self.assertTrue(any(b["id"] == booked["booking"]["id"] for b in mine["bookings"]))
        # новые рабочие часы
        slots = self.slots(pub["services"][1]["id"])
        self.assertEqual(min(slots), "10:00")
        self.assertEqual(max(slots), "17:30")

        st, _ = self.request("PATCH", "/api/stylist/profile", {"whatsapp": "123"}, token)
        self.assertEqual(st, 400)
        st, _ = self.request("PATCH", "/api/stylist/profile", {"name": "Взлом"}, token)
        self.assertEqual(st, 200)
        self.assertNotEqual(self.stylist()["name"], "Взлом")  # имя меняет только владелец

    # ---------- 10. владелец ----------

    def test_owner_archive_restore_and_reset_pin(self) -> None:
        svc = self.stylist(2)["services"][0]
        self.book(svc["id"], "12:00", sid=2)
        st, data = self.request("DELETE", "/api/owner/stylists/2", None, self.owner)
        self.assertEqual(st, 409)
        self.assertEqual(data["upcoming"], 2)  # наша + демо-запись на завтра
        st, data = self.request("DELETE", "/api/owner/stylists/2?force=1", None, self.owner)
        self.assertEqual(st, 200)
        _, pub = self.request("GET", "/api/stylists")
        self.assertEqual(pub["total"], 7)
        st, _ = self.request("POST", "/api/stylist/login", {"username": "shabnam", "pin": "2222"})
        self.assertEqual(st, 401)

        st, _ = self.request("POST", "/api/owner/stylists/2/restore", None, self.owner)
        self.assertEqual(st, 200)
        st, data = self.request("POST", "/api/owner/stylists/2/pin", {}, self.owner)
        self.assertEqual(st, 200)
        new_pin = data["pin"]
        st, _ = self.request("POST", "/api/stylist/login", {"username": "shabnam", "pin": "2222"})
        self.assertEqual(st, 401)
        self.login("shabnam", new_pin)
        st, _ = self.request("POST", "/api/owner/stylists/2/pin", {"pin": "1234"}, self.owner)
        self.assertEqual(st, 400)
        st, _ = self.request("POST", "/api/owner/stylists/2/pin", {}, None)
        self.assertEqual(st, 401)

    def test_owner_edits_stylist(self) -> None:
        st, _ = self.request("PATCH", "/api/owner/stylists/3", {"name": "Манзура Новая", "category": "bridal"}, self.owner)
        self.assertEqual(st, 200)
        s = self.stylist(3)
        self.assertEqual((s["name"], s["category"], s["initials"]), ("Манзура Новая", "bridal", "МН"))
        st, _ = self.request("PATCH", "/api/owner/stylists/3", {"category": "barber"}, self.owner)
        self.assertEqual(st, 400)
        st, data = self.request("GET", "/api/owner/stylists/3", None, self.owner)
        self.assertEqual(data["profile"]["username"], "manzura")

    # ---------- 11. Excel ----------

    def test_excel_export(self) -> None:
        svc = self.stylist()["services"][0]
        self.book(svc["id"], "12:00")
        st, body, ctype = self.raw("GET", "/api/owner/export.xlsx", None, self.owner)
        self.assertEqual(st, 200)
        self.assertIn("spreadsheetml", ctype)
        z = zipfile.ZipFile(io.BytesIO(body))
        self.assertIn("xl/worksheets/sheet2.xml", z.namelist())
        sheet = z.read("xl/worksheets/sheet2.xml").decode("utf-8")
        self.assertIn("Тест Клиентова", sheet)
        st, _, _ = self.raw("GET", "/api/owner/export.xlsx")
        self.assertEqual(st, 401)

    # ---------- 2. Telegram ----------

    def test_telegram_notification(self) -> None:
        notify.TEST_MODE, notify.SALON_CHAT = True, "-100500"
        notify.sent_log.clear()
        try:
            svc = self.stylist()["services"][0]
            self.book(svc["id"], "12:00")
            self.assertEqual(len(notify.sent_log), 1)
            chat, text = notify.sent_log[0]
            self.assertEqual(chat, "-100500")
            self.assertIn("Новая запись", text)
            self.assertIn("12:00", text)
        finally:
            notify.TEST_MODE, notify.SALON_CHAT = False, ""
            notify.sent_log.clear()


if __name__ == "__main__":
    unittest.main()
