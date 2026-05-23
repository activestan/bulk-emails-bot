# 🚀 Deploy Bulk Emails Bot to Render — Free, No Credit Card

Result: a live bot at `https://<your-app>.onrender.com`, kept always-on by a free cron pinger.

---

## ⚠️ Important caveat — Render's free tier wipes the disk

Render's free Web Service does **not** keep files between deploys/restarts. That means **the SQLite database resets** when you redeploy or when Render restarts the VM (which they do occasionally for maintenance).

**Translation for you:** users who paid yesterday could lose their subscription if Render restarts the VM tonight.

For launch this is OK if you:
- ✅ Are testing with friends / soft launching
- ✅ Don't redeploy frequently
- ✅ Use the `/grant` admin command to restore any paying user if they lose their sub

**When you're ready to take real money long-term**, ping me and I'll swap the bot to a free Neon Postgres database (~30 min job, also $0 cost) so data survives forever.

---

## ✅ Pre-flight checklist

| Item | How to get |
|------|-----------|
| 🤖 **Telegram bot token** | DM [@BotFather](https://t.me/BotFather) → `/newbot` → save the `123456:ABC…` token |
| 🆔 **Your Telegram user ID** | DM [@userinfobot](https://t.me/userinfobot) → it'll reply with your numeric ID (e.g. `5123456789`). You'll need this for admin access. |
| 💳 **Flutterwave keys** | dashboard.flutterwave.com → Settings → API. Reuse from your existing bot — that's fine. |
| 📦 **GitHub account** | [github.com](https://github.com) — free, no card |
| 🌐 **Render account** | [render.com](https://render.com) — free, no card |

---

## 📤 Step 1 — Push the code to GitHub

Render deploys from a Git repo, so the code needs to be on GitHub.

1. Go to [github.com/new](https://github.com/new) → create a **private** repo called `bulk-emails-bot` → don't initialize with README.
2. Open Git Bash inside your `bulk_emails_bot/` folder and run:

```bash
git init
git add .
git commit -m "initial commit"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/bulk-emails-bot.git
git push -u origin main
```

If Git asks for credentials, use a [GitHub Personal Access Token](https://github.com/settings/tokens) (Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new → check `repo` scope) as the password.

> ⚠️ Make sure `.env` is **not** in the commit. The included `.gitignore`… wait, we don't have one. Let me fix:
>
> ```bash
> echo -e ".env\n*.db\n__pycache__/\n.venv/\nvenv/" > .gitignore
> git add .gitignore
> git commit -m "gitignore"
> git push
> ```

---

## 🛠 Step 2 — Create the Render Web Service

1. Log into [render.com](https://render.com) → **New +** → **Web Service**
2. Click **Connect GitHub**, authorize Render, pick your `bulk-emails-bot` repo.
3. Fill in:
   * **Name:** `bulk-emails-bot` (this becomes part of your URL)
   * **Region:** Frankfurt (closest to Africa) or whichever you prefer
   * **Branch:** `main`
   * **Runtime:** `Docker` *(Render auto-detects from Dockerfile)*
   * **Instance Type:** **Free**
4. Scroll down to **Environment Variables** → click **Add Environment Variable** for each:

| Key | Value |
|-----|-------|
| `BOT_TOKEN` | `123456:ABC-your-telegram-token` |
| `ADMIN_IDS` | your Telegram user ID (from @userinfobot) |
| `FLW_SECRET_KEY` | `FLWSECK-...` (your existing key) |
| `FLW_PUBLIC_KEY` | `FLWPUBK-...` |
| `FLW_SECRET_HASH` | any random string, e.g. `bulk-emails-2026` |
| `PUBLIC_BASE_URL` | `https://bulk-emails-bot.onrender.com` ← match your service name exactly |
| `CURRENCY` | `NGN` |
| `WEBHOOK_PORT` | `8080` |
| `DB_DIR` | `/tmp` |

> 📝 `DB_DIR=/tmp` tells the bot to put the SQLite file in `/tmp`, which exists on Render (no Fly-style volume).

5. Click **Create Web Service**. Render starts building (~3 minutes).

---

## 🩺 Step 3 — Watch the build

Watch the **Logs** tab. You're looking for:
```
Bulk Emails bot starting…
Webhook server up on :8080
```

If the build fails, paste the error here.

---

## ⏰ Step 4 — Set up the keep-alive pinger (CRITICAL)

Render's free tier puts the app to sleep after 15 min of no traffic. We need to ping it every few minutes to keep it awake (otherwise Telegram polling dies).

1. Go to [cron-job.org](https://cron-job.org) → sign up free (no card).
2. **Cronjobs → Create cronjob:**
   * **Title:** `Keep Bulk Emails Bot awake`
   * **URL:** `https://bulk-emails-bot.onrender.com/` *(use your real Render URL)*
   * **Schedule:** every 10 minutes
   * Save.
3. Trigger it once manually to wake the bot.

That's it — your bot stays awake 24/7 for free.

---

## 🧪 Step 5 — Test it

1. Open Telegram → find your bot → tap **Start**.
2. Walk through: Personal → Weekly → 20 emails/day → SMTP (Gmail + [App Password](https://myaccount.google.com/apppasswords)).
3. Pay with a Flutterwave **test card** (if you used test keys):
   * Card: `5531 8866 5214 2950` · CVV: `564` · Expiry: `09/32` · PIN: `3310` · OTP: `12345`
4. After "Payment confirmed!" → tap **📤 Send Message** → subject → body → paste or upload recipients → send.
5. Check your inbox 📬

---

## 🛡 Step 6 — Try admin commands

In your Telegram chat with the bot, send:

```
/admin
```

You should see the dashboard. If you get "⛔ Admins only" — your `ADMIN_IDS` env var doesn't match your Telegram ID. Fix it in Render → Environment → re-deploy.

### All admin commands

| Command | Purpose | Example |
|---------|---------|---------|
| `/admin` | Dashboard: total users, active subs, sent today, lifetime revenue | `/admin` |
| `/users` | List all users (10/page) | `/users 1` or `/users 2` |
| `/userinfo <tg_id>` | Detailed user info (sub, backend, usage) | `/userinfo 5123456789` |
| `/grant <tg_id> <plan_code> [days]` | Activate a sub manually (no payment) | `/grant 5123456789 m_50` or `/grant 5123 m_50 60` |
| `/revoke <tg_id>` | Cancel active sub | `/revoke 5123456789` |
| `/addemails <tg_id> <n>` | Adjust today's send counter (negative = give more) | `/addemails 5123 -50` (gives 50 more today) |
| `/broadcast <message>` | DM every user | `/broadcast Hi everyone! New plan available 🎉` |
| `/resetuser <tg_id>` | Full wipe of a user | `/resetuser 5123456789` |

### Plan codes (for `/grant`)
- Weekly: `w_20`, `w_50`, `w_100`, `w_200`
- Monthly: `m_20`, `m_50`, `m_100`, `m_200`, `m_500`

---

## 🆘 Troubleshooting

| Symptom | Fix |
|---------|-----|
| Build fails: "no Dockerfile" | Make sure Dockerfile is committed and pushed |
| Bot doesn't reply on Telegram | Check `BOT_TOKEN` in Render env vars, re-deploy |
| First message takes 30s to reply | App was asleep — make sure cron-job.org is set up |
| Payment made but bot doesn't activate sub | User can tap "✅ I've paid" in chat, or you can `/grant` manually |
| "⛔ Admins only" on /admin | `ADMIN_IDS` is wrong. Re-check via @userinfobot, update env, redeploy |
| Users disappeared after redeploy | Expected on Render free tier — use `/grant` to restore, or upgrade to Postgres |

---

## 🔄 Updating code later

1. Edit code locally
2. `git add . && git commit -m "update" && git push`
3. Render auto-redeploys (~3 min)

⚠️ Every push wipes the SQLite DB. Use `/grant` to restore any paying users until you migrate to Postgres.

---

## 💰 Costs

* **Render free tier:** $0/forever for this size
* **cron-job.org:** $0/forever
* **GitHub private repo:** $0
* **Flutterwave:** 1.4% per NGN transaction (no monthly fee)

---

## 📈 When you're ready to scale (signs to watch)

Migrate from Render free + SQLite to either Render paid ($7/mo + persistent disk) OR Render free + Neon Postgres ($0) when:
- You have >20 paying users
- You've lost data once and don't want it to happen again
- You're doing >1 deploy per week

Just say "migrate to postgres" and I'll handle the swap.
