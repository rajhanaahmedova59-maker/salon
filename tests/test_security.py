"""Проверки по замечаниям аудита: PIN, сохранность базы, двойные записи, спам, сессии, FAQ, отзывы, согласие."""
import contextlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import TEST_PINS, DummyServer, InMemoryRequest, make_visit_past  # noqa: E402  (задаёт SALON_OWNER_PIN)
import app as sayram_app  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class SecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"
        sayram_app.init_db(self.db_path)
        sayram_app.seed_demo(self.db_path, pins=TEST_PINS)
        self.handler_cls = sayram_app.make_handler(self.db_path)
        self.day = (date.today() + timedelta(days=2)).isoformat()

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def request(self, method, path, body=None, token=None, ip="127.0.0.1", raw_body=None, forwarded=None):
        headers = [f"{method} {path} HTTP/1.1", "Host: localhost", "Connection: close"]
        if forwarded:
            headers.append(f"X-Forwarded-For: {forwarded}")
        payload = b""
        if raw_body is not None:
            payload = raw_body
        elif body is not None:
            payload = json.dumps(body).encode("utf-8")
        if payload:
            headers += ["Content-Type: application/json", f"Content-Length: {len(payload)}"]
        if token:
            headers.append(f"Authorization: Bearer {token}")
        req = InMemoryRequest(("\r\n".join(headers) + "\r\n\r\n").encode("utf-8") + payload)
        self.handler_cls(req, (ip, 50000), DummyServer())
        head, resp = req._wfile.getvalue().split(b"\r\n\r\n", 1)
        status = int(head.split(b"\r\n", 1)[0].split(b" ")[1])
        return status, json.loads(resp.decode("utf-8") or "{}")

    def booking(self, time, phone="+7 701 555 44 33", consent=True, ip="127.0.0.1", day=None, svc_index=0, forwarded=None):
        _, data = self.request("GET", "/api/stylists")
        s1 = next(s for s in data["stylists"] if s["id"] == 1)
        body = {
            "stylist_id": 1,
            "service_id": s1["services"][svc_index]["id"],
            "booking_date": day or self.day,
            "booking_time": time,
            "client_name": "Тест Клиент",
            "client_phone": phone,
        }
        if consent is not None:
            body["consent"] = consent
        return self.request("POST", "/api/bookings", body, ip=ip, forwarded=forwarded)

    def login(self, username, pin, ip="127.0.0.1"):
        st, data = self.request("POST", "/api/stylist/login", {"username": username, "pin": pin}, ip=ip)
        self.assertEqual(st, 200, data)
        return data["token"]

    def owner(self, ip="127.0.0.1"):
        st, data = self.request("POST", "/api/owner/login", {"pin": sayram_app.OWNER_PIN}, ip=ip)
        self.assertEqual(st, 200, data)
        return data["token"]

    def sql(self, query, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute(query, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    # ---------- 1. PIN не в коде ----------

    def test_no_pins_in_source(self) -> None:
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertNotIn('"pin": "', source)
        self.assertNotIn('"2026"', source)

    def test_server_refuses_to_start_without_strong_owner_pin(self) -> None:
        old = sayram_app.OWNER_PIN
        try:
            for bad in ("", "2026", "111111", "123456"):
                sayram_app.OWNER_PIN = bad
                self.assertIsNotNone(sayram_app.owner_pin_problem(), bad)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(sayram_app.main(["app.py"]), 1)
            sayram_app.OWNER_PIN = ""
            st, _ = self.request("POST", "/api/owner/login", {"pin": ""})
            self.assertEqual(st, 401)  # пустой PIN владельца никого не пускает
        finally:
            sayram_app.OWNER_PIN = old
        self.assertIsNone(sayram_app.owner_pin_problem())

    def test_photo_urls_do_not_reveal_logins(self) -> None:
        _, data = self.request("GET", "/api/stylists")
        for s in data["stylists"]:
            for login in TEST_PINS:
                self.assertNotIn(login, s["photo"])
        self.assertFalse(list((ROOT / "static" / "images").glob("*.jpg")))

    def test_reset_pins(self) -> None:
        token = self.login("iroda", "1111")
        pins = sayram_app.reset_all_pins(self.db_path)
        self.assertEqual(set(pins), set(TEST_PINS))
        st, _ = self.request("GET", "/api/stylist/me", token=token)
        self.assertEqual(st, 401)  # старые входы закрыты
        st, _ = self.request("POST", "/api/stylist/login", {"username": "iroda", "pin": "1111"})
        self.assertEqual(st, 401)
        self.login("iroda", pins["iroda"])

    # ---------- 2. обновление не стирает базу ----------

    def test_init_db_keeps_data_and_seed_demo_only_into_empty_db(self) -> None:
        st, _ = self.booking("15:00")
        self.assertEqual(st, 201)
        before = self.sql("SELECT COUNT(*) FROM bookings")[0][0]
        self.sql("INSERT OR REPLACE INTO app_meta (key, value) VALUES ('seed_version', '1')")
        sayram_app.init_db(self.db_path)
        sayram_app.init_db(self.db_path)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM bookings")[0][0], before)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM stylists")[0][0], 8)
        with self.assertRaises(RuntimeError):
            sayram_app.seed_demo(self.db_path)

        empty = Path(self.tmpdir.name) / "empty.db"
        sayram_app.init_db(empty)
        conn = sqlite3.connect(empty)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM stylists").fetchone()[0], 0)
        conn.close()

    def test_backup_copy(self) -> None:
        path = sayram_app.backup_db(self.db_path, "test")
        self.assertTrue(path.exists())
        conn = sqlite3.connect(path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM stylists").fetchone()[0], 8)
        conn.close()

    # ---------- 3. двойная запись при смене статуса ----------

    def test_restore_cancelled_booking_onto_taken_time_is_blocked(self) -> None:
        st, first = self.booking("15:00")
        self.assertEqual(st, 201)
        token = self.login("iroda", "1111")
        bid = first["booking"]["id"]
        st, _ = self.request("PATCH", f"/api/stylist/bookings/{bid}", {"status": "cancelled"}, token)
        self.assertEqual(st, 200)
        # то же время и пересекающееся
        st, _ = self.booking("15:00", phone="+7 702 222 33 44")
        self.assertEqual(st, 201)
        st, err = self.request("PATCH", f"/api/stylist/bookings/{bid}", {"status": "confirmed"}, token)
        self.assertEqual(st, 409)
        self.assertIn("занято", err["error"])
        # отмена мастером видна клиенту
        st, mine = self.request(
            "POST", "/api/my-booking", {"code": first["booking"]["booking_code"], "phone": "+7 701 555 44 33"}
        )
        self.assertEqual(st, 200, mine)
        self.assertEqual(mine["booking"]["cancelled_by"], "master")

    def test_restore_on_free_time_works(self) -> None:
        st, first = self.booking("15:00")
        token = self.login("iroda", "1111")
        bid = first["booking"]["id"]
        self.request("PATCH", f"/api/stylist/bookings/{bid}", {"status": "cancelled"}, token)
        st, _ = self.request("PATCH", f"/api/stylist/bookings/{bid}", {"status": "confirmed"}, token)
        self.assertEqual(st, 200)

    # ---------- 4. спам ----------

    def test_booking_limits_per_phone_and_ip(self) -> None:
        for i, t in enumerate(("10:00", "12:00", "14:00")):
            st, _ = self.booking(t, ip=f"10.0.0.{i}")
            self.assertEqual(st, 201)
        st, err = self.booking("16:00", ip="10.0.0.9")
        self.assertEqual(st, 429)
        self.assertIn("номер", err["error"])

        for i, t in enumerate(("10:00", "11:00", "12:00", "13:00", "14:00")):
            st, _ = self.booking(t, phone=f"+7 705 000 11 {i:02d}", ip="10.1.1.1", day=self.day_after())
            self.assertEqual(st, 201)
        st, _ = self.booking("16:00", phone="+7 705 000 11 99", ip="10.1.1.1", day=self.day_after())
        self.assertEqual(st, 429)

    def day_after(self) -> str:
        return (date.today() + timedelta(days=3)).isoformat()

    def test_booking_requires_kz_mobile_and_consent(self) -> None:
        st, _ = self.booking("15:00", phone="12345")
        self.assertEqual(st, 400)
        st, err = self.booking("15:00", consent=None)
        self.assertEqual(st, 400)
        self.assertIn("согласие", err["error"])
        st, _ = self.booking("15:00", consent=False)
        self.assertEqual(st, 400)
        st, res = self.booking("15:00")
        self.assertEqual(st, 201)
        consent_at = self.sql("SELECT consent_at FROM bookings WHERE id = ?", (res["booking"]["id"],))[0][0]
        self.assertTrue(consent_at)

    # ---------- 5. блокировка входа владельца ----------

    def test_strangers_cannot_lock_out_owner_or_master(self) -> None:
        for _ in range(sayram_app.LoginGuard.MAX_FAILS + 2):
            self.request("POST", "/api/owner/login", {"pin": "000000"}, ip="203.0.113.5")
            self.request("POST", "/api/stylist/login", {"username": "iroda", "pin": "9999"}, ip="203.0.113.5")
        st, _ = self.request("POST", "/api/owner/login", {"pin": sayram_app.OWNER_PIN}, ip="203.0.113.5")
        self.assertEqual(st, 429)  # атакующий заблокирован
        self.owner(ip="192.168.1.10")  # владелец со своего устройства входит
        self.login("iroda", "1111", ip="192.168.1.11")

    # ---------- 6. сессии с ограниченным сроком ----------

    def test_old_sessions_expire(self) -> None:
        self.sql("INSERT INTO owner_sessions (token, created_at) VALUES ('old-owner', '2020-01-01T10:00:00')")
        self.sql("INSERT INTO sessions (token, stylist_id, created_at) VALUES ('old-master', 1, '2020-01-01T10:00:00')")
        st, _ = self.request("GET", "/api/owner/report", token="old-owner")
        self.assertEqual(st, 401)
        st, _ = self.request("GET", "/api/stylist/me", token="old-master")
        self.assertEqual(st, 401)
        st, _ = self.request("GET", "/api/owner/report", token=self.owner())
        self.assertEqual(st, 200)

    def test_archived_master_session_stops_working(self) -> None:
        token = self.login("iroda", "1111")
        self.sql("UPDATE stylists SET is_active = 0 WHERE username = 'iroda'")
        st, _ = self.request("GET", "/api/stylist/me", token=token)
        self.assertEqual(st, 401)

    # ---------- 7. модерация FAQ ----------

    def test_faq_moderation(self) -> None:
        _, before = self.request("GET", "/api/faqs")
        st, _ = self.request("POST", "/api/faqs", {"topic": "Порядок записи", "question": "x" * 900_000})
        self.assertNotEqual(st, 201)
        st, odd = self.request("POST", "/api/faqs", {"topic": "Хакер", "question": "Нормальный вопрос?"}, ip="10.7.7.7")
        self.assertEqual(odd["faq"]["topic"], "Общий вопрос")  # чужие темы не принимаются
        st, created = self.request("POST", "/api/faqs", {"topic": "Порядок записи", "question": "Работаете ли в воскресенье?"})
        self.assertEqual(st, 201)
        fid = created["faq"]["id"]
        _, after = self.request("GET", "/api/faqs")
        self.assertEqual(len(after["faqs"]), len(before["faqs"]))

        st, _ = self.request("GET", "/api/owner/faqs")
        self.assertEqual(st, 401)
        owner = self.owner()
        _, listing = self.request("GET", "/api/owner/faqs", token=owner)
        self.assertEqual(listing["faqs"][0]["id"], fid)  # новые без ответа — сверху
        st, _ = self.request("PATCH", f"/api/owner/faqs/{fid}", {"answer": "", "publish": True}, owner)
        self.assertEqual(st, 400)
        st, _ = self.request("PATCH", f"/api/owner/faqs/{fid}", {"answer": "Да, с 10:00", "publish": True}, owner)
        self.assertEqual(st, 200)
        _, published = self.request("GET", "/api/faqs")
        self.assertIn("Да, с 10:00", json.dumps(published, ensure_ascii=False))
        st, _ = self.request("DELETE", f"/api/owner/faqs/{fid}", token=owner)
        self.assertEqual(st, 200)

        for _ in range(3):
            self.request("POST", "/api/faqs", {"topic": "Порядок записи", "question": "Ещё один вопрос?"}, ip="10.9.9.9")
        st, _ = self.request("POST", "/api/faqs", {"topic": "Порядок записи", "question": "Ещё один вопрос?"}, ip="10.9.9.9")
        self.assertEqual(st, 429)

    # ---------- 8. накрутка отзывов ----------

    def test_future_visit_cannot_be_completed_or_reviewed(self) -> None:
        st, res = self.booking("15:00")
        bid, code = res["booking"]["id"], res["booking"]["booking_code"]
        token = self.login("iroda", "1111")
        st, _ = self.request("PATCH", f"/api/stylist/bookings/{bid}", {"status": "completed"}, token)
        self.assertEqual(st, 409)
        # даже если статус поменять в обход — отзыв на будущий визит не принимается
        self.sql("UPDATE bookings SET status = 'completed' WHERE id = ?", (bid,))
        st, _ = self.request("POST", "/api/my-booking/review", {"code": code, "phone": "+7 701 555 44 33", "rating": 5})
        self.assertEqual(st, 409)
        make_visit_past(self.db_path, bid)
        st, _ = self.request("POST", "/api/my-booking/review", {"code": code, "phone": "+7 701 555 44 33", "rating": 5})
        self.assertEqual(st, 201)
        st, _ = self.request("PATCH", f"/api/stylist/bookings/{bid}", {"status": "cancelled"}, token)
        self.assertEqual(st, 409)  # после отзыва статус не меняется


    # ---------- второй аудит ----------

    def test_real_client_ip_behind_own_proxy(self) -> None:
        # за Nginx все запросы приходят с 127.0.0.1, но у клиентов разные адреса
        for i in range(8):
            st, err = self.booking(f"{10 + i}:00", phone=f"+7 705 300 00 {i:02d}", forwarded=f"85.117.1.{i}")
            self.assertEqual(st, 201, err)
        # один и тот же клиент за прокси по-прежнему упирается в лимит
        for i in range(5):
            self.booking(f"{10 + i}:00", phone=f"+7 705 400 00 {i:02d}", forwarded="85.117.9.9", day=self.day_after())
        st, _ = self.booking("16:00", phone="+7 705 400 00 99", forwarded="85.117.9.9", day=self.day_after())
        self.assertEqual(st, 429)
        # чужой сервер не может подделать адрес заголовком: учитывается его собственный IP
        for i in range(5):
            self.booking(f"{10 + i}:30", phone=f"+7 705 500 00 {i:02d}", ip="203.0.113.7", forwarded=f"1.1.1.{i}")
        st, _ = self.booking("17:30", phone="+7 705 500 00 99", ip="203.0.113.7", forwarded="1.1.1.99")
        self.assertEqual(st, 429)

    def test_non_ascii_owner_pin_does_not_break_request(self) -> None:
        for pin in ("пароль", "２０２６", "🙂"):
            st, err = self.request("POST", "/api/owner/login", {"pin": pin})
            self.assertEqual(st, 401, err)
            st, _ = self.request("POST", "/api/stylist/login", {"username": "iroda", "pin": pin}, ip="10.3.3.3")
            self.assertEqual(st, 401)
        st, err = self.request(
            "POST", "/api/owner/stylists", {"salon_pin": "кириллица", "name": "X"}, ip="10.4.4.4"
        )
        self.assertIn(st, (400, 401))

    def test_owner_deletes_client_data_on_request(self) -> None:
        st, res = self.booking("15:00")
        code = res["booking"]["booking_code"]
        owner = self.owner()
        st, _ = self.request("POST", "/api/owner/clients/forget", {"phone": "8 701 555 44 33"})
        self.assertEqual(st, 401)
        st, _ = self.request("POST", "/api/owner/clients/forget", {"phone": "12"}, owner)
        self.assertEqual(st, 400)
        st, out = self.request("POST", "/api/owner/clients/forget", {"phone": "8 701 555 44 33"}, owner)
        self.assertEqual(st, 200, out)
        self.assertEqual(out["cancelled"], 1)
        rows = self.sql("SELECT client_name, client_phone, status FROM bookings WHERE booking_code = ?", (code,))
        self.assertEqual(rows[0], ("Клиент удалён", "", "cancelled"))
        st, _ = self.request("POST", "/api/owner/clients/forget", {"phone": "+7 701 555 44 33"}, owner)
        self.assertEqual(st, 404)

    def test_privacy_page_mentions_telegram(self) -> None:
        st, _ = self.request("GET", "/api/stylists")
        html = (ROOT / "static" / "privacy.html").read_text(encoding="utf-8")
        self.assertIn("Telegram", html)
        self.assertNotIn("не передаём третьим лицам", html)


if __name__ == "__main__":
    unittest.main()
