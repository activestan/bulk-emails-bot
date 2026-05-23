# 📬 Bulk Emails — Telegram Bot

A Telegram bot that lets users buy a **weekly or monthly subscription** (paid via **Flutterwave**) for sending bulk emails.

Users choose between two mail backends:
- **🔐 Gmail OAuth** — 1-click connect, no passwords (Gmail / Workspace only)
- **⚙️ SMTP** — works with **any** provider: Zoho, Outlook/Office 365, Yahoo, cPanel, custom domains…

The bot enforces a **per-day email limit** and an **expiry date** based on the chosen plan.

---

## ✨ Flow

```
/start
  └─ Personal vs Workspace email
      └─ Weekly vs Monthly billing
          └─ Pick a plan (price + daily limit shown)
              └─ Choose backend:  Gmail OAuth   OR   SMTP
                  ├─ Gmail: click → grant on Google → auto-return
                  └─ SMTP:  paste host / port / user / password / from-name
                       └─ Flutterwave checkout link → user pays
                           └─ Auto-verify → subscription active
                               └─ Main menu (📤 Send Message, 📊 My Plan…)
                                   └─ Compose: Subject → Body → Recipients
                                       └─ Limit checks → bulk send → report
```

## 💰 Plans (NGN — edit in `plans.py`)

| Plan          | Weekly     | Monthly    |
| ------------- | ---------- | ---------- |
| 20 emails/day | ₦9,000     | ₦35,000    |
| 50 emails/day | ₦18,000    | ₦70,000    |
| 100 emails/day| ₦32,000    | ₦120,000   |
| 200 emails/day| ₦55,000    | ₦200,000   |
| 500 emails/day| —          | ₦400,000   |

## 📥 Recipients — paste **or** upload

At the "send me your recipient list" step the bot accepts either:

* **Pasted text** — emails separated by commas, spaces, newlines, or even mixed into a sentence. Junk is ignored, duplicates dropped.
* **A file upload** — `.csv`, `.txt`, `.tsv`, or `.xlsx` (max 5 MB).
  * CSV with an `email` / `e-mail` / `mail` column → uses that column.
  * No header? → scans every cell for email-shaped tokens.
  * `.xlsx` parsed without extra deps (just stdlib `zipfile` + `xml`).

## 🛡 Limit logic

* Daily counter resets at **00:00 UTC**.
* Recipients **>** remaining → error with exact numbers.
* Recipients **≤** remaining → send + tell user how many left.
* Subscription past `end_ts` → "⛔ Your subscription has ended".

## 🚀 Setup

```bash
git clone <this>
cd bulk_emails_bot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env       # then fill in real values
python bot.py
```

### Required env vars
| Var               | Where to get it |
| ----------------- | --------------- |
| `BOT_TOKEN`       | @BotFather on Telegram |
| `FLW_SECRET_KEY`  | dashboard.flutterwave.com → Settings → API |
| `FLW_PUBLIC_KEY`  | same place |
| `FLW_SECRET_HASH` | Settings → Webhooks → set a random string |
| `PUBLIC_BASE_URL` | the public HTTPS URL of *this* server (Fly.io / Render / Railway / VPS) |
| `WEBHOOK_PORT`    | default `8080` |
| `CURRENCY`        | `NGN` by default |

### Optional — Gmail OAuth
Leave `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` empty to disable the
"🔐 Connect Gmail" button (only the SMTP path will be shown).

To enable:
1. [console.cloud.google.com](https://console.cloud.google.com) → **New project**
2. **APIs & Services → Library →** enable **Gmail API**
3. **OAuth consent screen** → External → fill app name/support email →
   add scopes: `gmail.send`, `userinfo.email`, `openid`
4. **Audience** → add yourself + early users as **Test users** (up to 100 allowed without verification)
5. **Credentials → Create OAuth client ID → Web application**
   - **Authorized redirect URI:** `https://<your-host>/google/callback`
6. Copy the **Client ID** + **Client secret** into `.env`

> ⚠️ Until you submit your app for Google verification, users will see an
> "unverified app" warning and only added test users can connect. For >100
> users with `gmail.send` scope, Google requires a security assessment.
> See [Google's docs](https://support.google.com/cloud/answer/9110914).

### Flutterwave dashboard
1. **Webhooks** → URL = `https://<your-host>/flw/webhook`, secret = same as `FLW_SECRET_HASH`.
2. **Redirect** is set per-transaction by the bot to `https://<your-host>/flw/callback`.

## 🏗 Deploy

### Free, always-on options
| Host | Notes |
| ---- | ----- |
| **Fly.io** | 3 free VMs, no sleep, ~5 min setup with `fly launch` |
| **Railway** | $5/mo free credit, easiest UI |
| **Render** | 750 hr/mo free **but sleeps after 15 min** — needs UptimeRobot pinging `/` |
| **Oracle Cloud Free Tier** | 24GB ARM forever-free, most manual setup |

For Render/Heroku-style deploys a `Procfile` is included:
```
web: python bot.py
```

## 🔒 Notes on storage

* SQLite (`bulk_emails.db`) holds SMTP creds **and** Google refresh tokens.
* For production move secrets to encrypted storage (SQLCipher, KMS, or per-user OAuth-only).
* Sending throttled to ~2.5/sec by default. Tune `per_message_delay` in `mailer.py`.
* Gmail API quota: free Gmail = **500/day**, Workspace = **2,000/day**. Plan accordingly.

## 📁 Files

| File              | Role |
| ----------------- | ---- |
| `bot.py`          | Telegram conversation logic + Flutterwave & Google callback server |
| `plans.py`        | Subscription catalogue |
| `db.py`           | SQLite schema + helpers (incl. OAuth tokens) |
| `flutterwave.py`  | Payment link + verification |
| `google_oauth.py` | Google OAuth + Gmail API send |
| `mailer.py`       | Async bulk sender (SMTP **or** Gmail backend) |
| `recipients.py`   | Email extraction from pasted text & uploaded `.csv` / `.txt` / `.xlsx` files |
| `.env.example`    | Required environment variables |

## 🧪 Smoke test without Flutterwave

```bash
python -c "import db; db.init(); db.activate_subscription('manual', <your_tg_id>, 'm_20', 20, 30)"
```
Then `/start` will skip payment so you can test the send flow with a small list.

## 🪪 License
MIT — use freely.
