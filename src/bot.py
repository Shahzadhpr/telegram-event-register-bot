#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Register — reusable Telegram event-registration bot.

Islamic Azad University, Shahrood branch.
Display name: Register
Username: @AzadShahroodRegisterBot

Stdlib only, except openpyxl for the Excel export.
Polling via getUpdates (no webhook).
Portable version: set the bot token in the BOT_TOKEN environment
variable (never hard-code it). Admin ids live in config.json,
or set ADMIN_IDS=123,456 in the environment.
"""
import argparse
import fcntl
import json
import logging
import os
import random
import re
import sqlite3
import string
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DB_PATH = os.path.join(BASE_DIR, "register.db")
OFFSET_PATH = os.path.join(BASE_DIR, "offset.txt")
STATES_PATH = os.path.join(BASE_DIR, "states.json")
LOCK_PATH = os.path.join(BASE_DIR, "bot.lock")
LOG_PATH = os.path.join(BASE_DIR, "bot.log")

API_HOST = "api.telegram.org"


def bot_token():
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN environment variable is not set")
    return token

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"),
              logging.StreamHandler()],
)
log = logging.getLogger("register-bot")

# ---------------------------------------------------------------- API ----
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call_api(method, payload=None):
    """Call the Telegram Bot API."""
    url = f"https://{API_HOST}/bot{bot_token()}/{method}"
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url, data=data, headers=headers,
        method="POST" if data else "GET")
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=40) as resp:
        return json.load(resp)


def api_get_updates(offset, timeout=30):
    return call_api("getUpdates", {"offset": offset, "timeout": timeout})


def send_message(chat_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
               "disable_web_page_preview": True}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return call_api("sendMessage", payload)


def edit_message(chat_id, message_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "message_id": message_id,
               "text": text, "parse_mode": "HTML",
               "disable_web_page_preview": True}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return call_api("editMessageText", payload)


def answer_callback(callback_query_id, text=""):
    return call_api("answerCallbackQuery",
                    {"callback_query_id": callback_query_id, "text": text})


def send_document(chat_id, file_path, filename, caption=""):
    """Multipart sendDocument with stdlib only."""
    url = f"https://{API_HOST}/bot{bot_token()}/sendDocument"
    boundary = "----register-bot-" + uuid.uuid4().hex
    with open(file_path, "rb") as fh:
        file_bytes = fh.read()
    parts = []
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="chat_id"\r\n\r\n'
        f"{chat_id}\r\n".encode("utf-8"))
    if caption:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="caption"\r\n\r\n'
            f"{caption}\r\n".encode("utf-8"))
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="document"; filename="{filename}"\r\n'
        f"Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n".encode("utf-8"))
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as resp:
        return json.load(resp)


def inline_keyboard(rows):
    """rows: list of lists of (text, callback_data)."""
    return {"inline_keyboard": [
        [{"text": t, "callback_data": d} for t, d in row] for row in rows]}

# ------------------------------------------------------------- helpers ----
FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def to_latin_digits(s):
    return str(s).strip().translate(FA_DIGITS)


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def load_config():
    env_admins = os.environ.get("ADMIN_IDS", "").strip()
    if env_admins:
        return {"admin_ids": [int(x) for x in env_admins.split(",") if x.strip()]}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"admin_ids": []}


def is_admin(user_id):
    return int(user_id) in [int(x) for x in load_config().get("admin_ids", [])]


def admin_ids():
    return [int(x) for x in load_config().get("admin_ids", [])]


def load_offset():
    try:
        with open(OFFSET_PATH, encoding="utf-8") as fh:
            return int(fh.read().strip() or 0)
    except (FileNotFoundError, ValueError):
        return 0


def save_offset(offset):
    with open(OFFSET_PATH, "w", encoding="utf-8") as fh:
        fh.write(str(offset))


# -------------------------------------------------------------- database --
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            date_text TEXT NOT NULL,
            capacity INTEGER NOT NULL DEFAULT 0,
            description TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS registrations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL REFERENCES events(id),
            first_name TEXT NOT NULL,
            last_name TEXT NOT NULL,
            student_no TEXT NOT NULL,
            phone TEXT NOT NULL,
            semester INTEGER NOT NULL,
            major TEXT NOT NULL DEFAULT '',
            telegram_user_id INTEGER NOT NULL,
            telegram_username TEXT NOT NULL DEFAULT '',
            code TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_reg_event_student
            ON registrations(event_id, student_no);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_reg_event_user
            ON registrations(event_id, telegram_user_id);
    """)
    # Migration: older databases have no major column — add it so the
    # existing registrations keep working.
    cols = [row[1] for row in conn.execute(
        "PRAGMA table_info(registrations)").fetchall()]
    if "major" not in cols:
        conn.execute(
            "ALTER TABLE registrations ADD COLUMN major TEXT NOT NULL DEFAULT ''")
    conn.commit()
    conn.close()


def get_event(event_id):
    conn = db()
    row = conn.execute("SELECT * FROM events WHERE id = ?",
                       (event_id,)).fetchone()
    conn.close()
    return row


def active_events():
    conn = db()
    rows = conn.execute(
        "SELECT * FROM events WHERE active = 1 ORDER BY id DESC").fetchall()
    conn.close()
    return rows


def all_events():
    conn = db()
    rows = conn.execute("SELECT * FROM events ORDER BY id DESC").fetchall()
    conn.close()
    return rows


def registration_count(event_id):
    conn = db()
    n = conn.execute("SELECT COUNT(*) FROM registrations WHERE event_id = ?",
                     (event_id,)).fetchone()[0]
    conn.close()
    return n


def find_registration(event_id, telegram_user_id=None, student_no=None):
    conn = db()
    if telegram_user_id is not None:
        row = conn.execute(
            "SELECT * FROM registrations WHERE event_id = ? AND telegram_user_id = ?",
            (event_id, telegram_user_id)).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM registrations WHERE event_id = ? AND student_no = ?",
            (event_id, student_no)).fetchone()
    conn.close()
    return row


def make_code():
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(20):
        code = "REG-" + "".join(random.choice(alphabet) for _ in range(4))
        conn = db()
        exists = conn.execute("SELECT 1 FROM registrations WHERE code = ?",
                              (code,)).fetchone()
        conn.close()
        if not exists:
            return code
    return "REG-" + uuid.uuid4().hex[:4].upper()


def normalize_phone(raw):
    """Accept 09xxxxxxxxx, +989xxxxxxxxx, 989xxxxxxxxx -> 09xxxxxxxxx."""
    s = to_latin_digits(raw)
    s = re.sub(r"[\s\-()]", "", s)
    if s.startswith("+98"):
        s = "0" + s[3:]
    elif s.startswith("98"):
        s = "0" + s[2:]
    if re.fullmatch(r"09\d{9}", s):
        return s
    return None

# -------------------------------------------------------------- Excel ----
def build_excel(event_id):
    from openpyxl import Workbook
    event = get_event(event_id)
    conn = db()
    rows = conn.execute(
        "SELECT * FROM registrations WHERE event_id = ? ORDER BY id",
        (event_id,)).fetchall()
    conn.close()
    wb = Workbook()
    ws = wb.active
    ws.title = "ثبت‌نام‌ها"
    ws.sheet_view.rightToLeft = True
    headers = ["ردیف", "نام", "نام خانوادگی", "شماره دانشجویی",
               "شماره تماس", "ترم", "رشته تحصیلی", "نام کاربری تلگرام", "تاریخ ثبت‌نام"]
    ws.append(headers)
    for i, r in enumerate(rows, start=1):
        ws.append([i, r["first_name"], r["last_name"], r["student_no"],
                   r["phone"], r["semester"], r["major"] if "major" in r.keys() else "",
                   ("@" + r["telegram_username"]) if r["telegram_username"] else "",
                   r["created_at"]])
    widths = [8, 15, 18, 16, 15, 8, 18, 22, 20]
    for col, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=col).column_letter].width = w
    path = os.path.join(BASE_DIR, f"registrations-{event_id}.xlsx")
    wb.save(path)
    return path, len(rows)


# ------------------------------------------------- admin notification ----
def notify_admins(text):
    for admin_id in admin_ids():
        try:
            send_message(admin_id, text)
        except Exception as exc:  # noqa: BLE001 - one admin failing must not block others
            log.warning("notify admin %s failed: %s", admin_id, exc)


# -------------------------------------------------------- state machine --
# states[user_id] = {"mode": "reg"|"new_event"|"edit_capacity", "step": str, "data": dict}
states = {}


def save_states():
    """Persist in-progress registration/event flows to disk.

    The bot process dies silently every few minutes and is restarted by
    the watchdog, and the --once (cron-polling) mode exits after every
    batch — in both cases the in-memory `states` dict was lost, so a
    student mid-registration was sent back to /start on their next
    message. Writing through a temp file + os.replace keeps the file
    valid even if the process is killed mid-write.
    """
    tmp_path = STATES_PATH + ".tmp"
    try:
        payload = {str(uid): st for uid, st in states.items()}
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        os.replace(tmp_path, STATES_PATH)
    except OSError as exc:
        log.warning("save states failed: %s", exc)


def load_states():
    """Load persisted flows saved by save_states(); {} when absent/bad."""
    try:
        with open(STATES_PATH, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (FileNotFoundError, ValueError, OSError):
        return {}
    restored = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            try:
                uid = int(key)
            except (TypeError, ValueError):
                continue
            if (isinstance(value, dict) and isinstance(value.get("mode"), str)
                    and isinstance(value.get("step"), str)
                    and isinstance(value.get("data"), dict)):
                restored[uid] = value
    return restored


def set_state(user_id, mode, step, data=None):
    states[user_id] = {"mode": mode, "step": step, "data": data or {}}
    save_states()


def clear_state(user_id):
    states.pop(user_id, None)
    save_states()


# ------------------------------------------------------------ UI texts ----
def start_text():
    return (
        "<b>🎓 سلام! به بات ثبت‌نام خوش آمدید ✨</b>\n\n"
        "برای ثبت‌نام، یکی از رویدادهای فعال زیر را انتخاب کنید 👇\n\n"
        "❓ اگر سوالی دارید، با برگزارکننده در تماس باشید:\n"
        "@Shahzad_hpr"
    )


def events_keyboard(events):
    rows = [[(f"{e['name']} — {e['date_text']}", f"ev:{e['id']}")]
            for e in events]
    return inline_keyboard(rows)


def admin_panel_text():
    return (
        "<b>⚙️ پنل مدیریت ✨</b>\n\n"
        "یکی از گزینه‌ها را انتخاب کنید 👇"
    )


def admin_keyboard():
    return inline_keyboard([
        [("رویداد جدید", "admin:new_event")],
        [("فهرست رویدادها", "admin:events")],
        [("آمار", "admin:stats")],
    ])


def registration_summary(data, event):
    return (
        "<b>📋 خلاصه ثبت‌نام</b>\n\n"
        f"🎉 رویداد: {esc(event['name'])}\n"
        f"🕐 زمان: {esc(event['date_text'])}\n\n"
        f"👤 نام: {esc(data['first_name'])}\n"
        f"👤 نام خانوادگی: {esc(data['last_name'])}\n"
        f"🎓 شماره دانشجویی: {esc(data['student_no'])}\n"
        f"📱 شماره تماس: {esc(data['phone'])}\n"
        f"📚 ترم: {esc(data['semester'])}\n"
        f"📖 رشته تحصیلی: {esc(data.get('major', ''))}\n\n"
        "✅ اطلاعات بالا درست است؟"
    )


def summary_keyboard():
    return inline_keyboard([
        [("تایید", "reg:confirm"), ("شروع دوباره", "reg:restart")],
        [("لغو", "reg:cancel")],
    ])


def already_registered_text(reg, event):
    return (
        "<b>✅ شما قبلاً برای این رویداد ثبت‌نام کرده‌اید</b>\n\n"
        f"🎉 رویداد: {esc(event['name'])}\n"
        f"👤 نام: {esc(reg['first_name'])} {esc(reg['last_name'])}\n"
        f"🎓 شماره دانشجویی: {esc(reg['student_no'])}\n"
        f"📱 شماره تماس: {esc(reg['phone'])}\n"
        f"📚 ترم: {esc(reg['semester'])}\n"
        + (f"📖 رشته تحصیلی: {esc(reg['major'])}\n" if reg["major"] else "")
        + "\n"
        "🔑 کد ثبت‌نام:\n"
        f"{esc(reg['code'])}\n\n"
        "برای انتخاب رویداد دیگر، دستور زیر را بفرستید:\n"
        "/start"
    )


# ---------------------------------------------------------- registration --
def start_registration(chat_id, user_id, event_id):
    event = get_event(event_id)
    if not event:
        send_message(chat_id, "این رویداد پیدا نشد.")
        return
    if not event["active"]:
        send_message(chat_id, "ثبت‌نام این رویداد بسته شده است.")
        return
    existing = find_registration(event_id, telegram_user_id=user_id)
    if existing:
        send_message(chat_id, already_registered_text(existing, event))
        return
    cap = event["capacity"]
    if cap and registration_count(event_id) >= cap:
        send_message(chat_id, "ظرفیت این رویداد تکمیل شده است.")
        return
    set_state(user_id, "reg", "first_name", {"event_id": event_id})
    send_message(
        chat_id,
        f"<b>🎉 ثبت‌نام: {esc(event['name'])}</b>\n"
        f"🕐 زمان: {esc(event['date_text'])}\n\n"
        "👤 نام خود را بفرستید.\n\n"
        "برای لغو، دستور زیر را بفرستید:\n"
        "/cancel")


def confirm_registration(chat_id, user, data):
    event = get_event(data["event_id"])
    if not event or not event["active"]:
        send_message(chat_id, "ثبت‌نام این رویداد بسته شده است.")
        clear_state(user["id"])
        return
    if find_registration(data["event_id"], telegram_user_id=user["id"]):
        reg = find_registration(data["event_id"], telegram_user_id=user["id"])
        send_message(chat_id, already_registered_text(reg, event))
        clear_state(user["id"])
        return
    if find_registration(data["event_id"], student_no=data["student_no"]):
        send_message(
            chat_id,
            "این شماره دانشجویی قبلاً برای این رویداد ثبت شده است.\n"
            "اگر فکر می‌کنید اشتباه است، با برگزارکننده در تماس باشید.")
        clear_state(user["id"])
        return
    cap = event["capacity"]
    if cap and registration_count(data["event_id"]) >= cap:
        send_message(chat_id, "ظرفیت این رویداد تکمیل شده است.")
        clear_state(user["id"])
        return
    code = make_code()
    username = user.get("username") or ""
    conn = db()
    try:
        conn.execute(
            "INSERT INTO registrations "
            "(event_id, first_name, last_name, student_no, phone, semester, major, "
            " telegram_user_id, telegram_username, code) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (data["event_id"], data["first_name"], data["last_name"],
             data["student_no"], data["phone"], int(data["semester"]),
             data.get("major", ""),
             user["id"], username, code))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        send_message(chat_id, "این ثبت‌نام قبلاً انجام شده است.")
        clear_state(user["id"])
        conn.close()
        return
    conn.close()
    clear_state(user["id"])
    send_message(
        chat_id,
        "<b>✅ ثبت‌نام شما با موفقیت انجام شد 🎉</b>\n\n"
        f"🎉 رویداد: {esc(event['name'])}\n"
        f"🕐 زمان: {esc(event['date_text'])}\n"
        f"👤 نام: {esc(data['first_name'])} {esc(data['last_name'])}\n\n"
        "🔑 کد ثبت‌نام:\n"
        f"{esc(code)}\n\n"
        "این کد را نگه دارید ✨")
    notify_admins(
        "<b>🆕 ثبت‌نام جدید</b>\n\n"
        f"🎉 رویداد: {esc(event['name'])}\n"
        f"🕐 زمان: {esc(event['date_text'])}\n\n"
        f"👤 نام: {esc(data['first_name'])}\n"
        f"👤 نام خانوادگی: {esc(data['last_name'])}\n"
        f"🎓 شماره دانشجویی: {esc(data['student_no'])}\n"
        f"📱 شماره تماس: {esc(data['phone'])}\n"
        f"📚 ترم: {esc(data['semester'])}\n"
        f"📖 رشته تحصیلی: {esc(data.get('major', ''))}\n"
        f"نام کاربری تلگرام: {esc('@' + username) if username else '—'}\n\n"
        "🔑 کد ثبت‌نام:\n"
        f"{esc(code)}")


# --------------------------------------------------------------- admin ----
def cmd_admin(chat_id, user_id):
    if not is_admin(user_id):
        log.warning("admin denied: user_id=%s admin_ids=%s", user_id, admin_ids())
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    send_message(chat_id, admin_panel_text(), admin_keyboard())


def cmd_events(chat_id, user_id):
    if not is_admin(user_id):
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    events = all_events()
    if not events:
        send_message(chat_id, "هنوز رویدادی ساخته نشده است.\n"
                              "با دستور زیر رویداد جدید بسازید:\n/new_event")
        return
    lines = ["<b>📋 فهرست رویدادها ✨</b>\n"]
    rows = []
    for e in events:
        n = registration_count(e["id"])
        cap = f" / {e['capacity']}" if e["capacity"] else ""
        status = "🟢 فعال" if e["active"] else "🔴 بسته"
        lines.append(
            f"———————————\n"
            f"🆔 شناسه: {e['id']}\n"
            f"🎉 نام: {esc(e['name'])}\n"
            f"🕐 زمان: {esc(e['date_text'])}\n"
            f"📌 وضعیت: {status}\n"
            f"👥 ثبت‌نام: {n}{cap} نفر\n")
        rows.append([(f"لیست {e['id']}", f"list:{e['id']}:0"),
                     (f"اکسل {e['id']}", f"excel:{e['id']}")])
        toggle = ("بستن", f"close:{e['id']}") if e["active"] else ("باز کردن", f"open:{e['id']}")
        rows.append([toggle, ("🗑️ حذف", f"delete:{e['id']}")])
        rows.append([("✏️ ویرایش ظرفیت", f"editcap:{e['id']}")])
    send_message(chat_id, "\n".join(lines), inline_keyboard(rows))


def cmd_stats(chat_id, user_id):
    if not is_admin(user_id):
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    events = all_events()
    if not events:
        send_message(chat_id, "هنوز رویدادی ساخته نشده است.")
        return
    lines = ["<b>📊 آمار ثبت‌نام ✨</b>\n"]
    total = 0
    for e in events:
        n = registration_count(e["id"])
        total += n
        cap = f" از {e['capacity']}" if e["capacity"] else ""
        status = "🟢 فعال" if e["active"] else "🔴 بسته"
        lines.append(f"🎉 {esc(e['name'])} ({status}): {n}{cap} نفر")
    lines.append(f"\n———————————\n👥 جمع کل: {total} نفر")
    send_message(chat_id, "\n".join(lines))


def send_event_list(chat_id, user_id, event_id, page):
    if not is_admin(user_id):
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    event = get_event(event_id)
    if not event:
        send_message(chat_id, "این رویداد پیدا نشد.")
        return
    conn = db()
    rows = conn.execute(
        "SELECT * FROM registrations WHERE event_id = ? ORDER BY id "
        "LIMIT 10 OFFSET ?", (event_id, page * 10)).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM registrations WHERE event_id = ?",
                         (event_id,)).fetchone()[0]
    conn.close()
    if total == 0:
        send_message(chat_id, f"برای رویداد «{esc(event['name'])}» هنوز ثبت‌نامی نیست.")
        return
    pages = (total + 9) // 10
    lines = [f"<b>📋 ثبت‌نام‌های رویداد ✨</b>\n"
             f"🎉 {esc(event['name'])}\n"
             f"📄 صفحه {page + 1} از {pages} — 👥 جمع: {total} نفر\n"]
    for i, r in enumerate(rows, start=page * 10 + 1):
        lines.append(
            f"———————————\n"
            f"{i}. 👤 {esc(r['first_name'])} {esc(r['last_name'])}\n"
            f"🎓 {esc(r['student_no'])} — 📱 {esc(r['phone'])} — 📚 ترم {r['semester']}"
            + (f" — 📖 {esc(r['major'])}" if r["major"] else ""))
    nav = []
    if page > 0:
        nav.append(("قبلی", f"list:{event_id}:{page - 1}"))
    if page + 1 < pages:
        nav.append(("بعدی", f"list:{event_id}:{page + 1}"))
    kb = inline_keyboard([nav]) if nav else None
    send_message(chat_id, "\n".join(lines), kb)


def send_event_excel(chat_id, user_id, event_id):
    if not is_admin(user_id):
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    event = get_event(event_id)
    if not event:
        send_message(chat_id, "این رویداد پیدا نشد.")
        return
    path, n = build_excel(event_id)
    filename = f"registrations-{event_id}.xlsx"
    try:
        send_document(chat_id, path, filename,
                      caption=f"📊 فایل اکسل ثبت‌نام‌ها ✨\n🎉 {event['name']} — 👥 {n} نفر")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def toggle_event(chat_id, user_id, event_id, active):
    if not is_admin(user_id):
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    event = get_event(event_id)
    if not event:
        send_message(chat_id, "این رویداد پیدا نشد.")
        return
    conn = db()
    conn.execute("UPDATE events SET active = ? WHERE id = ?",
                 (1 if active else 0, event_id))
    conn.commit()
    conn.close()
    state = "باز شد ✅" if active else "بسته شد 🔴"
    send_message(chat_id, f"🎉 رویداد «{esc(event['name'])}» {state}.")


def ask_delete_event(chat_id, user_id, event_id):
    if not is_admin(user_id):
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    event = get_event(event_id)
    if not event:
        send_message(chat_id, "این رویداد پیدا نشد.")
        return
    n = registration_count(event_id)
    send_message(
        chat_id,
        "<b>🗑️ حذف رویداد</b>\n\n"
        f"رویداد: {esc(event['name'])}\n"
        f"زمان: {esc(event['date_text'])}\n"
        f"ثبت‌نام‌ها: {n} نفر\n\n"
        "⚠️ با حذف رویداد، همه ثبت‌نام‌های آن هم حذف می‌شوند.\n"
        "مطمئن هستید؟",
        inline_keyboard([
            [("بله، حذف شود", f"delete_confirm:{event_id}")],
            [("لغو", "delete_cancel")],
        ]))


def delete_event(chat_id, user_id, event_id):
    if not is_admin(user_id):
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    event = get_event(event_id)
    if not event:
        send_message(chat_id, "این رویداد پیدا نشد.")
        return
    name = event["name"]
    conn = db()
    conn.execute("DELETE FROM registrations WHERE event_id = ?", (event_id,))
    conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
    conn.commit()
    conn.close()
    send_message(chat_id, f"رویداد «{esc(name)}» حذف شد. 🗑️")


def format_capacity(cap):
    return "نامحدود ✨" if not cap else f"{cap} نفر"


def apply_capacity_change(chat_id, user_id, event_id, new_capacity):
    """Apply a new capacity. Returns True on success, False if refused.

    Refuses when the new capacity is above zero and below the number of
    registrations already made for the event.
    """
    if not is_admin(user_id):
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return False
    event = get_event(event_id)
    if not event:
        send_message(chat_id, "این رویداد پیدا نشد.")
        return False
    n = registration_count(event_id)
    if new_capacity > 0 and new_capacity < n:
        send_message(
            chat_id,
            "<b>⚠️ ظرفیت کمتر از ثبت‌نام‌هاست</b>\n\n"
            f"🎉 رویداد: {esc(event['name'])}\n"
            f"👥 ثبت‌نام‌های انجام‌شده: {n} نفر\n"
            f"👥 ظرفیت جدید: {new_capacity} نفر\n\n"
            "ظرفیت نمی‌تواند کمتر از تعداد ثبت‌نام‌های انجام‌شده باشد.\n"
            "ظرفیت دیگری بفرستید ✨")
        return False
    old_capacity = event["capacity"]
    conn = db()
    conn.execute("UPDATE events SET capacity = ? WHERE id = ?",
                 (new_capacity, event_id))
    conn.commit()
    conn.close()
    send_message(
        chat_id,
        "<b>✅ ظرفیت رویداد تغییر کرد 🎉</b>\n\n"
        f"🎉 رویداد: {esc(event['name'])}\n"
        f"🕐 زمان: {esc(event['date_text'])}\n"
        f"👥 ظرفیت قبلی: {format_capacity(old_capacity)}\n"
        f"👥 ظرفیت جدید: {format_capacity(new_capacity)}\n"
        f"📋 ثبت‌نام‌های انجام‌شده: {n} نفر")
    return True


def ask_edit_capacity(chat_id, user_id, event_id):
    """Start the inline capacity-edit flow for one event."""
    if not is_admin(user_id):
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    event = get_event(event_id)
    if not event:
        send_message(chat_id, "این رویداد پیدا نشد.")
        return
    set_state(user_id, "edit_capacity", "capacity", {"event_id": event_id})
    send_message(
        chat_id,
        "<b>✏️ ویرایش ظرفیت ✨</b>\n\n"
        f"🎉 رویداد: {esc(event['name'])}\n"
        f"👥 ظرفیت فعلی: {format_capacity(event['capacity'])}\n\n"
        "ظرفیت جدید را بفرستید.\n\n"
        "برای لغو، دستور زیر را بفرستید:\n"
        "/cancel")


def handle_edit_capacity_step(chat_id, user_id, text, state):
    num = to_latin_digits(text)
    if not num.isdigit() or int(num) < 0:
        send_message(chat_id, "ظرفیت باید یک عدد باشد. دوباره بفرستید.")
        return
    if apply_capacity_change(chat_id, user_id,
                             state["data"]["event_id"], int(num)):
        clear_state(user_id)

# ------------------------------------------------------ message handling --
def handle_new_event_step(chat_id, user_id, text, state):
    data = state["data"]
    step = state["step"]
    if step == "name":
        if len(text) < 2:
            send_message(chat_id, "نام رویداد خیلی کوتاه است. دوباره بفرستید.")
            return
        data["name"] = text
        set_state(user_id, "new_event", "date_text", data)
        send_message(chat_id, "تاریخ و ساعت رویداد را بفرستید.\n"
                              "مثال:\nسه‌شنبه ۱۰ آذر ۱۴۰۵ ساعت ۱۳")
    elif step == "date_text":
        if len(text) < 3:
            send_message(chat_id, "تاریخ رویداد خیلی کوتاه است. دوباره بفرستید.")
            return
        data["date_text"] = text
        set_state(user_id, "new_event", "capacity", data)
        send_message(chat_id, "ظرفیت رویداد را به عدد بفرستید.\n"
                              "اگر ظرفیت نامحدود است، عدد ۰ را بفرستید.")
    elif step == "capacity":
        num = to_latin_digits(text)
        if not num.isdigit() or int(num) < 0:
            send_message(chat_id, "ظرفیت باید یک عدد باشد. دوباره بفرستید.")
            return
        data["capacity"] = int(num)
        set_state(user_id, "new_event", "description", data)
        send_message(chat_id, "توضیح رویداد را بفرستید.\n"
                              "اگر توضیحی ندارد، کلمه زیر را بفرستید:\n"
                              "رد کردن")
    elif step == "description":
        data["description"] = "" if text.strip() == "رد کردن" else text
        set_state(user_id, "new_event", "confirm", data)
        cap = f"{data['capacity']} نفر" if data["capacity"] else "نامحدود"
        desc = f"\nتوضیح: {esc(data['description'])}" if data["description"] else ""
        send_message(
            chat_id,
            "<b>📋 خلاصه رویداد جدید ✨</b>\n\n"
            f"🎉 نام: {esc(data['name'])}\n"
            f"🕐 زمان: {esc(data['date_text'])}\n"
            f"👥 ظرفیت: {cap}{desc}\n\n"
            "✅ ساخته شود؟",
            inline_keyboard([
                [("ساختن رویداد", "event:confirm")],
                [("لغو", "event:cancel")],
            ]))


def handle_reg_step(chat_id, user, text, state):
    data = state["data"]
    step = state["step"]
    event = get_event(data["event_id"])
    if not event:
        send_message(chat_id, "این رویداد پیدا نشد.")
        clear_state(user["id"])
        return
    if step == "first_name":
        if len(text) < 2:
            send_message(chat_id, "نام خیلی کوتاه است. دوباره بفرستید.")
            return
        data["first_name"] = text
        set_state(user["id"], "reg", "last_name", data)
        send_message(chat_id, "👤 نام خانوادگی خود را بفرستید.")
    elif step == "last_name":
        if len(text) < 2:
            send_message(chat_id, "نام خانوادگی خیلی کوتاه است. دوباره بفرستید.")
            return
        data["last_name"] = text
        set_state(user["id"], "reg", "student_no", data)
        send_message(chat_id, "🎓 شماره دانشجویی خود را بفرستید.")
    elif step == "student_no":
        num = re.sub(r"[\s\-]", "", to_latin_digits(text))
        if not num.isdigit():
            send_message(chat_id, "شماره دانشجویی درست نیست. دوباره بفرستید.")
            return
        data["student_no"] = num
        set_state(user["id"], "reg", "phone", data)
        send_message(chat_id, "📱 شماره تماس خود را بفرستید.")
    elif step == "phone":
        phone = normalize_phone(text)
        if not phone:
            send_message(chat_id, "شماره تماس درست نیست. دوباره بفرستید.")
            return
        data["phone"] = phone
        set_state(user["id"], "reg", "semester", data)
        send_message(chat_id, "📚 ترم چندم هستید؟ (عدد وارد کنید)")
    elif step == "semester":
        num = to_latin_digits(text)
        if not num.isdigit() or not 1 <= int(num) <= 14:
            send_message(chat_id, "دوباره بفرستید.")
            return
        data["semester"] = int(num)
        set_state(user["id"], "reg", "major", data)
        send_message(chat_id, "📖 رشته تحصیلی شما چیست؟")
    elif step == "major":
        if len(text.strip()) < 2:
            send_message(chat_id, "رشته خیلی کوتاه است. دوباره بفرستید.")
            return
        data["major"] = text.strip()
        set_state(user["id"], "reg", "confirm", data)
        send_message(chat_id, registration_summary(data, event),
                     summary_keyboard())


def handle_message(msg):
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    user = msg.get("from", {})
    user_id = user.get("id")
    text = (msg.get("text") or "").strip()
    if not chat_id or not user_id:
        return

    if text == "/cancel":
        if user_id in states:
            clear_state(user_id)
            send_message(chat_id, "لغو شد.\nبرای شروع دوباره دستور زیر را بفرستید:\n/start")
        else:
            send_message(chat_id, "چیزی برای لغو نیست.\nبرای شروع دستور زیر را بفرستید:\n/start")
        return

    if text == "/start":
        clear_state(user_id)
        events = active_events()
        if not events:
            send_message(chat_id,
                         "<b>🎓 سلام! به بات ثبت‌نام خوش آمدید ✨</b>\n\n"
                         "در حال حاضر رویداد فعالی برای ثبت‌نام نیست.\n\n"
                         "❓ اگر سوالی دارید، با برگزارکننده در تماس باشید:\n"
                         "@Shahzad_hpr")
            return
        send_message(chat_id, start_text(), events_keyboard(events))
        return

    if text == "/admin":
        cmd_admin(chat_id, user_id)
        return

    if text == "/events":
        cmd_events(chat_id, user_id)
        return

    if text == "/stats":
        cmd_stats(chat_id, user_id)
        return

    if text.startswith("/list"):
        if not is_admin(user_id):
            send_message(chat_id, "شما دسترسی مدیریت ندارید.")
            return
        parts = text.split()
        if len(parts) < 2 or not parts[1].isdigit():
            send_message(chat_id, "شناسه رویداد را هم بفرستید.\nمثال:\n/list 1")
            return
        send_event_list(chat_id, user_id, int(parts[1]), 0)
        return

    if text.startswith("/excel"):
        if not is_admin(user_id):
            send_message(chat_id, "شما دسترسی مدیریت ندارید.")
            return
        parts = text.split()
        if len(parts) < 2 or not parts[1].isdigit():
            send_message(chat_id, "شناسه رویداد را هم بفرستید.\nمثال:\n/excel 1")
            return
        send_event_excel(chat_id, user_id, int(parts[1]))
        return

    if text.startswith("/close_event"):
        if not is_admin(user_id):
            send_message(chat_id, "شما دسترسی مدیریت ندارید.")
            return
        parts = text.split()
        if len(parts) < 2 or not parts[1].isdigit():
            send_message(chat_id, "شناسه رویداد را هم بفرستید.\nمثال:\n/close_event 1")
            return
        toggle_event(chat_id, user_id, int(parts[1]), False)
        return

    if text.startswith("/open_event"):
        if not is_admin(user_id):
            send_message(chat_id, "شما دسترسی مدیریت ندارید.")
            return
        parts = text.split()
        if len(parts) < 2 or not parts[1].isdigit():
            send_message(chat_id, "شناسه رویداد را هم بفرستید.\nمثال:\n/open_event 1")
            return
        toggle_event(chat_id, user_id, int(parts[1]), True)
        return

    if text.startswith("/delete_event"):
        if not is_admin(user_id):
            send_message(chat_id, "شما دسترسی مدیریت ندارید.")
            return
        parts = text.split()
        if len(parts) < 2 or not parts[1].isdigit():
            send_message(chat_id, "شناسه رویداد را هم بفرستید.\nمثال:\n/delete_event 1")
            return
        ask_delete_event(chat_id, user_id, int(parts[1]))
        return

    if text.startswith("/edit_capacity"):
        if not is_admin(user_id):
            send_message(chat_id, "شما دسترسی مدیریت ندارید.")
            return
        parts = text.split()
        if len(parts) == 1:
            events = all_events()
            if not events:
                send_message(chat_id, "هنوز رویدادی ساخته نشده است.\n"
                                      "با دستور زیر رویداد جدید بسازید:\n/new_event")
                return
            send_message(
                chat_id,
                "<b>✏️ ویرایش ظرفیت ✨</b>\n\n"
                "رویدادی را که می‌خواهید ظرفیتش را تغییر دهید، انتخاب کنید 👇",
                inline_keyboard([[(f"{e['name']} — {e['date_text']}",
                                  f"editcap:{e['id']}")] for e in events]))
            return
        event_num = to_latin_digits(parts[1])
        if not event_num.isdigit():
            send_message(chat_id, "شناسه رویداد درست نیست.\nمثال:\n/edit_capacity 1 50")
            return
        if len(parts) == 2:
            ask_edit_capacity(chat_id, user_id, int(event_num))
            return
        cap_num = to_latin_digits(parts[2])
        if not cap_num.isdigit() or int(cap_num) < 0:
            send_message(chat_id, "ظرفیت باید یک عدد باشد. دوباره بفرستید.")
            return
        apply_capacity_change(chat_id, user_id, int(event_num), int(cap_num))
        return

    if text == "/new_event":
        if not is_admin(user_id):
            send_message(chat_id, "شما دسترسی مدیریت ندارید.")
            return
        set_state(user_id, "new_event", "name", {})
        send_message(chat_id, "نام رویداد را بفرستید.\n\n"
                              "برای لغو، دستور زیر را بفرستید:\n/cancel")
        return

    # In-flow text
    state = states.get(user_id)
    if state and text:
        if state["mode"] == "reg":
            handle_reg_step(chat_id, user, text, state)
        elif state["mode"] == "new_event":
            handle_new_event_step(chat_id, user_id, text, state)
        elif state["mode"] == "edit_capacity":
            handle_edit_capacity_step(chat_id, user_id, text, state)
        return

    send_message(chat_id, "برای شروع، دستور زیر را بفرستید:\n/start")


def handle_callback(query):
    data = query.get("data") or ""
    msg = query.get("message") or {}
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    message_id = msg.get("message_id")
    user = query.get("from", {})
    user_id = user.get("id")
    if not chat_id or not user_id:
        return
    answer_callback(query.get("id", ""))

    if data.startswith("ev:"):
        try:
            start_registration(chat_id, user_id, int(data[3:]))
        except ValueError:
            send_message(chat_id, "رویداد نامعتبر است.")
        return

    if data == "reg:confirm":
        state = states.get(user_id)
        if not state or state["mode"] != "reg" or state["step"] != "confirm":
            send_message(chat_id, "ثبت‌نام فعالی نیست.\n/start")
            return
        confirm_registration(chat_id, user, state["data"])
        return

    if data == "reg:restart":
        state = states.get(user_id)
        if not state or state["mode"] != "reg":
            send_message(chat_id, "ثبت‌نام فعالی نیست.\n/start")
            return
        event_id = state["data"]["event_id"]
        start_registration(chat_id, user_id, event_id)
        return

    if data == "reg:cancel":
        clear_state(user_id)
        try:
            edit_message(chat_id, message_id, "ثبت‌نام لغو شد.")
        except Exception:  # noqa: BLE001
            send_message(chat_id, "ثبت‌نام لغو شد.")
        return

    if data == "event:confirm":
        state = states.get(user_id)
        if not state or state["mode"] != "new_event":
            send_message(chat_id, "رویداد فعالی نیست.")
            return
        d = state["data"]
        conn = db()
        cur = conn.execute(
            "INSERT INTO events (name, date_text, capacity, description) "
            "VALUES (?,?,?,?)",
            (d["name"], d["date_text"], d["capacity"], d.get("description", "")))
        event_id = cur.lastrowid
        conn.commit()
        conn.close()
        clear_state(user_id)
        cap = f"{d['capacity']} نفر" if d["capacity"] else "نامحدود"
        send_message(
            chat_id,
            "<b>🎉 رویداد ساخته شد ✅</b>\n\n"
            f"🆔 شناسه: {event_id}\n"
            f"🎉 نام: {esc(d['name'])}\n"
            f"🕐 زمان: {esc(d['date_text'])}\n"
            f"👥 ظرفیت: {cap}\n\n"
            "دانشجوها با دستور زیر می‌توانند ثبت‌نام کنند:\n"
            "/start\n\n"
            "لینک بات را برایشان بفرستید.")
        return

    if data == "event:cancel":
        clear_state(user_id)
        send_message(chat_id, "ساخت رویداد لغو شد.")
        return

    # Admin callbacks — all require admin
    if not is_admin(user_id):
        log.warning("admin callback denied: user_id=%s data=%s admin_ids=%s",
                    user_id, data, admin_ids())
        send_message(chat_id, "شما دسترسی مدیریت ندارید.")
        return
    if data == "admin:new_event":
        set_state(user_id, "new_event", "name", {})
        send_message(chat_id, "نام رویداد را بفرستید.\n\n"
                              "برای لغو، دستور زیر را بفرستید:\n/cancel")
    elif data == "admin:events":
        cmd_events(chat_id, user_id)
    elif data == "admin:stats":
        cmd_stats(chat_id, user_id)
    elif data.startswith("list:"):
        _, eid, page = data.split(":")
        send_event_list(chat_id, user_id, int(eid), int(page))
    elif data.startswith("excel:"):
        send_event_excel(chat_id, user_id, int(data.split(":")[1]))
    elif data.startswith("close:"):
        toggle_event(chat_id, user_id, int(data.split(":")[1]), False)
    elif data.startswith("open:"):
        toggle_event(chat_id, user_id, int(data.split(":")[1]), True)
    elif data.startswith("delete:"):
        ask_delete_event(chat_id, user_id, int(data.split(":")[1]))
    elif data.startswith("delete_confirm:"):
        delete_event(chat_id, user_id, int(data.split(":")[1]))
    elif data == "delete_cancel":
        send_message(chat_id, "حذف لغو شد.")
    elif data.startswith("editcap:"):
        ask_edit_capacity(chat_id, user_id, int(data.split(":")[1]))


# ----------------------------------------------------------------- main ---
def poll_once(offset, timeout=30):
    """Fetch one batch of updates, handle them, persist the offset.

    Returns (new_offset, ok). A failed getUpdates never raises: it logs
    and returns (offset, False) so the caller can retry later. One bad
    update still never kills the batch.
    """
    try:
        result = api_get_updates(offset, timeout=timeout)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        log.warning("getUpdates failed: %s", exc)
        return offset, False
    except Exception as exc:  # noqa: BLE001
        log.warning("getUpdates error: %s", exc)
        return offset, False
    updates = result.get("result", []) if isinstance(result, dict) else []
    for update in updates:
        offset = update.get("update_id", 0) + 1
        save_offset(offset)
        try:
            if "message" in update:
                handle_message(update["message"])
            elif "callback_query" in update:
                handle_callback(update["callback_query"])
        except Exception as exc:  # noqa: BLE001 - one update must not kill polling
            log.exception("update %s failed: %s",
                          update.get("update_id"), exc)
    return offset, True


def main():
    parser = argparse.ArgumentParser(description="Register event-registration bot")
    parser.add_argument("--once", action="store_true",
                        help="poll one batch of updates and exit (cron mode: "
                             "no long-running process, state stays in "
                             "register.db + offset.txt)")
    args = parser.parse_args()
    init_db()
    # Restore any in-progress flows saved before the previous process
    # died / exited (see save_states): without this, --once mode and
    # every watchdog restart forget students mid-registration.
    states.update(load_states())
    offset = load_offset()
    if args.once:
        # Single-flight: if a previous --once run is still polling, skip
        # instead of fetching the same updates twice.
        log.info("Register bot single poll (--once)")
        lock_fh = open(LOCK_PATH, "w", encoding="utf-8")
        try:
            fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log.info("another --once run is active, skipping")
            return 0
        try:
            _, ok = poll_once(offset, timeout=25)
        finally:
            fcntl.flock(lock_fh, fcntl.LOCK_UN)
        return 0 if ok else 1
    log.info("Register bot started (polling)")
    backoff = 5
    while True:
        offset, ok = poll_once(offset, timeout=30)
        if ok:
            backoff = 5
            continue
        log.warning("getUpdates failed — retry in %ss", backoff)
        time.sleep(backoff)
        backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    sys.exit(main())
