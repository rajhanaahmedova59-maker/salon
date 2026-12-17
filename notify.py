"""Уведомления в Telegram о новых записях, отменах и переносах.

Выключено, пока не задан токен бота:
    TELEGRAM_BOT_TOKEN   — токен от @BotFather
    TELEGRAM_SALON_CHAT  — chat id владельца/группы салона (необязательно)
Мастер может указать свой chat id в кабинете — тогда сообщения идут и ему.
Отправка идёт в фоне и никогда не ломает запись, даже если Telegram недоступен.
"""

import json
import os
import threading
import urllib.request

TOKEN = ""
SALON_CHAT = ""


def reload_config() -> None:
    """Перечитать токен и chat id (app.py вызывает после загрузки .env)."""
    global TOKEN, SALON_CHAT
    TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    SALON_CHAT = os.environ.get("TELEGRAM_SALON_CHAT", "").strip()


reload_config()

# для тестов: сюда складываются сообщения вместо отправки
sent_log: list[tuple[str, str]] = []
TEST_MODE = False


def enabled() -> bool:
    return bool(TOKEN) or TEST_MODE


def _post(chat_id: str, text: str) -> None:
    if TEST_MODE:
        sent_log.append((chat_id, text))
        return
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    body = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=8).close()
    except Exception:
        pass  # уведомление не должно мешать работе сайта


def send(text: str, stylist_chat: str = "") -> None:
    if not enabled():
        return
    chats = [c for c in {SALON_CHAT, (stylist_chat or "").strip()} if c]
    for chat in chats:
        if TEST_MODE:
            _post(chat, text)
        else:
            threading.Thread(target=_post, args=(chat, text), daemon=True).start()


def booking_text(kind: str, b: dict) -> str:
    titles = {
        "new": "Новая запись",
        "cancel": "Клиент отменил запись",
        "move": "Клиент перенёс запись",
        "review": "Новый отзыв",
    }
    lines = [f"SAYRAM STYLE — {titles.get(kind, kind)}", ""]
    if kind == "review":
        lines += [
            f"Мастер: {b.get('stylist_name', '')}",
            f"Оценка: {'★' * int(b.get('rating', 0))}",
            f"Клиент: {b.get('client_name', '')}",
        ]
        if b.get("text"):
            lines.append(f"«{b['text']}»")
        return "\n".join(lines)
    lines += [
        f"Код: {b.get('booking_code', '')}",
        f"Мастер: {b.get('stylist_name', '')}",
        f"Услуга: {b.get('service_name', '')}",
        f"Когда: {b.get('booking_date', '')} {b.get('booking_time', '')}",
        f"Клиент: {b.get('client_name', '')}, {b.get('client_phone', '')}",
    ]
    if b.get("price") is not None and kind != "cancel":
        lines.append(f"Цена: {b['price']:,} ₸".replace(",", " "))
    if b.get("old_when"):
        lines.append(f"Было: {b['old_when']}")
    return "\n".join(lines)
