# 🎓 Telegram Event Register Bot

![Python](https://img.shields.io/badge/Python-3.x-3776AB?logo=python&logoColor=white)
![Telegram Bot API](https://img.shields.io/badge/Telegram-Bot%20API-26A5E4?logo=telegram&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-Database-003B57?logo=sqlite&logoColor=white)
![openpyxl](https://img.shields.io/badge/openpyxl-Excel%20Export-217346?logo=microsoftexcel&logoColor=white)

A reusable Persian **Telegram bot for multi-event student registration**. Students register step by step through a clean, guided flow, while the admin creates events, controls capacity, and exports full registration lists as **Excel files** — all from inside Telegram.

Built and used for student workshops and events at Islamic Azad University, Shahrood branch.

---

## ✨ Features

- 📅 **Multiple events at once** — create, close, reopen, and delete events from the in-Telegram admin panel
- 👥 **Step-by-step registration** — first name, last name, student number, phone number, semester, and field of study
- 🧾 **Unique registration code** for every student (e.g. `REG-XXXX`)
- 🚫 **Duplicate prevention** — blocked by both Telegram account and student number
- 🎯 **Capacity control** — limited or unlimited capacity (0 = unlimited), editable at any time
- 🔔 **Instant admin notifications** — every new registration is sent to the admin immediately
- 📊 **Excel export** of the full registration list for each event
- 📋 **Stats and paginated lists** of registrations inside the bot
- 🔐 **Secure token handling** — the token is read only from an environment variable, never hard-coded
- 🪶 **Lightweight, no framework** — Python standard library only, plus `openpyxl` for Excel; SQLite database

## 📸 Screenshots

| Student view — active events | Admin dashboard |
|---|---|
| ![Home](screenshots/events%20(3).png) | ![Dashboard](screenshots/events%20(4).png) |

| Events management | More tools |
|---|---|
| ![Events](screenshots/events%20(1).png) | ![More](screenshots/events%20(2).png) |

## 🧑‍🎓 Student Registration Flow

1. Send `/start` to see the active events
2. Pick an event from the inline buttons
3. Enter first name, last name, student number, phone number, semester, and field of study
4. Review the summary and tap **Confirm**
5. Receive a registration code ✅

Registration can be cancelled at any step with `/cancel`. If a student has already registered for the same event, their existing registration is shown instead of creating a duplicate.

## 🛠️ Admin Commands

Only the Telegram user IDs configured as admins can use these commands:

| Command | Description |
|---|---|
| `/admin` | Admin panel with inline buttons |
| `/new_event` | Create a new event: title, date & time, capacity, and description |
| `/events` | List all events with status, list, Excel, capacity edit, and close/open actions |
| `/stats` | Registration count per event |
| `/list 1` | Registrations for event 1 (10 per page) |
| `/excel 1` | Download the Excel file of registrations for event 1 |
| `/edit_capacity 1 50` | Set event 1 capacity to 50 (0 = unlimited) |
| `/close_event 1` | Close registration for event 1 |
| `/open_event 1` | Reopen registration for event 1 |
| `/delete_event 1` | Delete event 1 and its registrations (with admin confirmation) |

## 🚀 Installation & Usage

### Requirements

- Python 3
- A Telegram bot from [@BotFather](https://t.me/BotFather) (bot token)
- The admin's numeric Telegram user ID (get it from [@userinfobot](https://t.me/userinfobot))

### Steps

```bash
# 1) Clone the project
git clone https://github.com/Shahzadhpr/telegram-event-register-bot.git
cd telegram-event-register-bot

# 2) Install dependencies
pip install -r requirements.txt

# 3) Set the token and admin (Linux / macOS)
export BOT_TOKEN="your-bot-token"
export ADMIN_IDS="123456789"

# 4) Run
python3 src/bot.py
```

On Windows (PowerShell):

```powershell
$env:BOT_TOKEN = "your-bot-token"
$env:ADMIN_IDS = "123456789"
python src/bot.py
```

Instead of the `ADMIN_IDS` environment variable, you can create a `src/config.json` file (based on `config.example.json`):

```json
{"admin_ids": [123456789]}
```

The `register.db` database is created automatically on first run. Press `Ctrl+C` to stop the bot.

### Running Permanently on a Server (systemd)

The included `deploy/register-bot.service` is a ready-made template; adjust the user and paths for your server, then:

```bash
sudo cp deploy/register-bot.service /etc/systemd/system/register-bot.service
sudo systemctl daemon-reload
sudo systemctl enable --now register-bot
sudo systemctl status register-bot
```

## 🗂️ Project Structure

```
telegram-event-register-bot/
├── src/
│   └── bot.py              # Main bot code
├── deploy/
│   └── register-bot.service  # systemd service template
├── screenshots/            # README screenshots
├── requirements.txt        # Dependencies (openpyxl only)
├── .env.example            # Example environment variables
├── config.example.json     # Example admin config
├── .gitignore
└── README.md
```

Runtime files such as `register.db`, `config.json`, `bot.log`, `offset.txt`, and `states.json` are created while the bot runs and are covered by `.gitignore`, so they never end up on GitHub by accident.

## 🗄️ Database & Excel Export

- `events` table: title, date & time, capacity, description, and active/closed status
- `registrations` table: student details, event, registration code, and registration date
- Excel columns: row, first name, last name, student number, phone number, semester, field of study, Telegram username, and registration date

## 🔒 Important Security Notes

- **Never** put your bot token in the code or on GitHub; it is read only from the `BOT_TOKEN` environment variable.
- The `register.db` file contains students' personal data (names, student numbers, phone numbers) — never publish it.

---

### 📬 Contact

<div align="left">
  <a href="https://www.linkedin.com/in/shahzadhassanpour" target="_blank" style="display: inline-block; margin-right: 10px; vertical-align: middle;">
    <img src="https://upload.wikimedia.org/wikipedia/commons/c/ca/LinkedIn_logo_initials.png" height="35" width="35" alt="LinkedIn"/>
  </a>
  <a href="https://t.me/Shahzad_hpr" target="_blank" style="display: inline-block; margin-right: 10px; vertical-align: middle;">
    <img src="https://upload.wikimedia.org/wikipedia/commons/8/82/Telegram_logo.svg" height="35" width="35" alt="Telegram"/>
  </a>
  <a href="mailto:hprshahzad29@gmail.com" target="_blank" style="display: inline-block; margin-right: 10px; vertical-align: middle;">
    <img src="https://upload.wikimedia.org/wikipedia/commons/4/4e/Gmail_Icon.png" height="35" width="35" alt="Email"/>
  </a>
</div>

## ⭐ Support & Feedback

If this project helped you, please consider giving it a **⭐ Star** — it really helps others discover it.

Have feedback, a suggestion, or found a bug? Open an [Issue](https://github.com/Shahzadhpr/telegram-event-register-bot/issues) — I read all of them. 🙏

---

Built with ❤️ by **Shahzad Hassanpour**
