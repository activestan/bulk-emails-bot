# 🚀 Deploy Bulk Emails Bot to Fly.io — 5-Minute Guide

End result: a live bot at `https://<your-app>.fly.dev`, always-on, free.

---

## ✅ Pre-flight checklist

You need these **before** running any commands:

| Item | How to get |
|------|-----------|
| 🤖 **Telegram bot token** | DM [@BotFather](https://t.me/BotFather) → `/newbot` → name: `Bulk Emails` → username: `your_bulkemails_bot` → copy the `123456:ABC…` token |
| 💳 **Flutterwave secret key** | [dashboard.flutterwave.com](https://dashboard.flutterwave.com) → Settings → API. Use **TEST** keys first (`FLWSECK_TEST-…`); switch to live keys after business verification. **Safe to reuse the same keys as your other bots — see ⚠️ section below** |
| 🌐 **(Optional) Google OAuth** | See `README.md` "Optional — Gmail OAuth" section. Skip for v1 if you want — users can still use SMTP |
| 💻 **Fly.io account + CLI** | `curl -L https://fly.io/install.sh \| sh` then `fly auth signup` (needs credit card; no charge on free tier) |

---

## ⚠️ Already running another bot/app on this Flutterwave account?

**No problem — this bot is designed to coexist.** Just follow these rules:

✅ **DO** use the same `FLW_SECRET_KEY` and `FLW_PUBLIC_KEY` as your other bot.
✅ **DO** leave your other bot's webhook URL in the Flutterwave dashboard untouched.
🚫 **DON'T** add this bot's webhook URL to the Flutterwave dashboard — it would overwrite the other one (Flutterwave only allows 1 webhook per account).

**How does this bot verify payments without a webhook?** Three layers, all reliable:

1. **Redirect** — after paying, the user is sent back to `/flw/callback`, which auto-verifies & activates the subscription.
2. **"✅ I've paid" button** — manual fallback inside Telegram. User taps it → bot calls Flutterwave's `verify_by_reference` API → activates.
3. **Transaction ref namespacing** — every payment from this bot starts with `bulkemails-…`, so the two bots can never mix up each other's transactions even sharing a Flutterwave account.

You can still set `FLW_SECRET_HASH` to any random string (it's only used *if* a webhook ever arrives — harmless otherwise).

---

## 🛠 Step 1 — Pick a unique app name

Edit `fly.toml`:

```toml
app = "bulk-emails-bot"   ← change to e.g. "bulk-emails-john" (must be globally unique)
```

You can also change `primary_region` if you prefer:
* `jnb` — Johannesburg 🇿🇦 (best for Nigerian/African users)
* `fra` — Frankfurt 🇩🇪
* `lhr` — London 🇬🇧
* `iad` — US East 🇺🇸

---

## 🚀 Step 2 — Launch

In a terminal, inside the `bulk_emails_bot/` folder:

```bash
fly launch --no-deploy --copy-config
```

Answer:
* "Would you like to copy its configuration to the new app?" → **Yes**
* "Would you like to set up a Postgres database?" → **No**
* "Would you like to set up an Upstash Redis database?" → **No**

Fly creates the app and a persistent **volume** for the SQLite database.

If `fly launch` doesn't auto-create the volume, run:

```bash
fly volumes create bulk_emails_data --size 1 --region jnb
```

---

## 🔑 Step 3 — Set your secrets

Replace each `…` with your real value:

```bash
fly secrets set \
  BOT_TOKEN="123456:ABC-your-telegram-bot-token" \
  FLW_SECRET_KEY="FLWSECK_TEST-xxxxxxxxxxxxxxxxxxxxxxxx-X" \
  FLW_PUBLIC_KEY="FLWPUBK_TEST-xxxxxxxxxxxxxxxxxxxxxxxx-X" \
  FLW_SECRET_HASH="pick-any-random-string-12345" \
  PUBLIC_BASE_URL="https://your-app-name.fly.dev" \
  CURRENCY="NGN"
```

**Optional (only if you want Gmail OAuth):**

```bash
fly secrets set \
  GOOGLE_CLIENT_ID="xxxx.apps.googleusercontent.com" \
  GOOGLE_CLIENT_SECRET="GOCSPX-xxxxxxxxxxxxxxxxxxxx"
```

> ⚠️ `PUBLIC_BASE_URL` must match the URL Fly assigned you. If your app is
> `bulk-emails-john`, then it's `https://bulk-emails-john.fly.dev`.

---

## 🛫 Step 4 — Deploy

```bash
fly deploy
```

Wait ~60 seconds. When you see `1 desired, 1 placed, 1 healthy` → you're live.

Check it's running:
```bash
fly logs              # tail real-time logs
fly status            # see machine state
```

You should see:
```
Bulk Emails bot starting…
Webhook server up on :8080
```

---

## 🔗 Step 5 — Wire callbacks (no Flutterwave webhook needed!)

### Flutterwave dashboard — **leave it alone** ✅
Since you're sharing the account with another bot, **don't touch the webhook URL**.
This bot verifies via the return-redirect + the "✅ I've paid" button, both of which work without the dashboard webhook. Your other bot keeps its webhook untouched.

### Google Cloud Console — only if you enabled Gmail OAuth
Go to **Credentials → your OAuth client → Authorized redirect URIs**:

* Add: `https://your-app-name.fly.dev/google/callback`

Click **Save**.

---

## 🧪 Step 6 — Test it

1. Open Telegram, find your bot by its username, tap **Start**.
2. Walk through: Personal → Weekly → 20 emails/day → SMTP (use your Gmail + an [App Password](https://myaccount.google.com/apppasswords)) → pay with a **Flutterwave test card** (`5531 8866 5214 2950`, CVV `564`, expiry `09/32`, PIN `3310`, OTP `12345`).
3. After "Payment confirmed!" appears → tap **📤 Send Message** → subject → body → paste 2-3 emails (or upload a CSV) → confirm.
4. Check your inbox 🎉.

> 💡 **About payment confirmation timing:** Since we're not using the dashboard webhook, confirmation happens the moment the user returns from Flutterwave (via the redirect) *or* taps **✅ I've paid**. Typically that's 2-5 seconds after they finish paying — feels instant to the user.

---

## 🔄 Updating later

Edit code → `fly deploy` → live in 60 seconds. Secrets persist between deploys.

To swap to **live** Flutterwave keys once your account is verified:

```bash
fly secrets set FLW_SECRET_KEY="FLWSECK-…" FLW_PUBLIC_KEY="FLWPUBK-…"
fly deploy
```

---

## 💰 Costs

* **Fly.io free tier:** 3 shared-CPU 256 MB VMs + 3 GB storage + 160 GB bandwidth/month. This bot uses 1 VM.
* **Flutterwave:** 1.4% of each NGN transaction (no monthly fee). Shared with your other bot — all txns land in the same dashboard.
* **Domain:** not required. `*.fly.dev` is free and HTTPS-ready.

You start paying Fly only if you scale past their free tier (~$2–5/mo for a bigger VM).

---

## 🆘 Troubleshooting

| Symptom | Fix |
|---------|-----|
| `app name not available` | Pick a more unique name in `fly.toml` |
| Bot doesn't reply on Telegram | `fly logs` → check `BOT_TOKEN` was set correctly |
| Flutterwave button opens but redirect fails | `PUBLIC_BASE_URL` doesn't match your `.fly.dev` URL |
| Payment made but bot doesn't activate | User can tap **✅ I've paid** in chat — bot will manually verify via API. Or run `/verify <tx_ref>` |
| Google "redirect_uri_mismatch" | The URI in Google Console must **exactly** match (`https://…fly.dev/google/callback`) |
| Emails not sending — `SMTPAuthenticationError` | User used real Gmail password instead of App Password. Tell them to make one at myaccount.google.com/apppasswords |
| `database is locked` after redeploy | Make sure the `[[mounts]]` block exists in `fly.toml` so the DB survives |
| Old bot stopped getting payments after I deployed this one | You probably overrode the dashboard webhook — go back into Flutterwave dashboard and restore your old bot's webhook URL. This bot doesn't need one |

---

## 🔐 Going from TEST → LIVE on Flutterwave

If your account is already verified (because your other bot is live), **just use your existing live keys**:

```bash
fly secrets set FLW_SECRET_KEY="FLWSECK-…" FLW_PUBLIC_KEY="FLWPUBK-…"
fly deploy
```

If not yet verified:
1. Complete business KYC in Flutterwave dashboard (BVN, govt ID, business doc).
2. Wait for approval (usually 1–3 business days).
3. Switch the toggle in the dashboard from "Test mode" to "Live mode".
4. Copy your **live** API keys (start with `FLWSECK-…` and `FLWPUBK-…`, no `_TEST`).
5. Set them as Fly secrets and redeploy.

---

Need help? `fly logs --app your-app-name` is your best friend.
