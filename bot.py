"""
Bulk Emails — Telegram bot
==========================
Flow:
  /start
    └─ choose account type (Personal / Workspace)
        └─ choose billing cycle (Weekly / Monthly)
            └─ pick plan
                └─ choose mail backend:
                       (a) 🔐 Connect Gmail (OAuth — one click)   OR
                       (b) ⚙️ Use SMTP (host/port/user/pass)
                    └─ Flutterwave checkout link → user pays
                        └─ /verify <tx> OR auto-callback → subscription active
                            └─ main menu: 📤 Send Message
                                └─ paste subject → paste body → paste recipients
                                    └─ enforce daily_limit + subscription expiry
                                        └─ send via chosen backend + report
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

import db
import flutterwave as flw
import google_oauth
from mailer import bulk_send
import recipients as rcp
import admin
from plans import PLANS, get_plan, plans_for_cycle

load_dotenv(Path(__file__).with_name(".env"))

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("bulk-emails")

BOT_TOKEN       = os.getenv("BOT_TOKEN", "")
CURRENCY        = os.getenv("CURRENCY", "NGN")
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
HAS_GOOGLE_OAUTH = bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))

# Conversation states
(
    ACCOUNT_TYPE,
    BILLING_CYCLE,
    PICK_PLAN,
    PICK_BACKEND,
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, SMTP_FROMNAME,
    AWAIT_GOOGLE,
    GOOGLE_FROMNAME,
    AWAIT_PAYMENT,
    COMPOSE_SUBJECT, COMPOSE_BODY, COMPOSE_RECIPIENTS, CONFIRM_SEND,
) = range(16)




# ════════════════════════════════════════════════════════════
#  Safe messaging helpers — never crash on Markdown parse errors
# ════════════════════════════════════════════════════════════
async def safe_send(send_fn, text, **kwargs):
    """Try to send with the given kwargs; on Markdown parse error, retry as plain text."""
    try:
        return await send_fn(text, **kwargs)
    except Exception as e:
        if "parse" in str(e).lower() or "entity" in str(e).lower() or "entities" in str(e).lower():
            kwargs.pop("parse_mode", None)
            # also strip the most common markdown chars so plain text looks clean
            clean = text.replace("*", "").replace("_", "").replace("`", "")
            try:
                return await send_fn(clean, **kwargs)
            except Exception:
                pass
        log.exception("safe_send failed: %s", e)


async def global_error_handler(update, context):
    """Catch any unhandled exception so the bot never silently hangs."""
    log.exception("Unhandled exception while handling update: %s", context.error)
    try:
        if update and getattr(update, "callback_query", None):
            await update.callback_query.answer("⚠️ Something went wrong, but it has been logged.")
        if update and getattr(update, "effective_chat", None):
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text="⚠️ Something went wrong on our end. The team has been notified. "
                     "If you just paid, your subscription is safe — tap /start to see your plan.",
            )
    except Exception:
        pass


# ════════════════════════════════════════════════════════════
#                      Helpers / keyboards
# ════════════════════════════════════════════════════════════
def fmt_money(n: int) -> str:
    return f"{CURRENCY} {n:,}"


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("📤 Send Message")],
            [KeyboardButton("📊 My Plan"), KeyboardButton("⚙️ Mail Settings")],
            [KeyboardButton("🔄 Renew / Upgrade"), KeyboardButton("ℹ️ Help")],
        ],
        resize_keyboard=True,
    )


def account_type_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("👤 Personal Email", callback_data="acct:personal")],
            [InlineKeyboardButton("🏢 Workspace Email", callback_data="acct:workspace")],
        ]
    )


def cycle_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("📅 Weekly plans", callback_data="cycle:weekly")],
            [InlineKeyboardButton("🗓 Monthly plans", callback_data="cycle:monthly")],
        ]
    )


def plans_kb(cycle: str) -> InlineKeyboardMarkup:
    rows = []
    for p in plans_for_cycle(cycle):
        rows.append([InlineKeyboardButton(
            f"{p.label}  —  {fmt_money(p.price)}",
            callback_data=f"plan:{p.code}",
        )])
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data="back:cycle")])
    return InlineKeyboardMarkup(rows)


def backend_kb() -> InlineKeyboardMarkup:
    rows = []
    if HAS_GOOGLE_OAUTH:
        rows.append([InlineKeyboardButton("🔐 Connect Gmail (1-click)", callback_data="be:gmail")])
    rows.append([InlineKeyboardButton("⚙️ Use SMTP (any provider)", callback_data="be:smtp")])
    return InlineKeyboardMarkup(rows)


# ════════════════════════════════════════════════════════════
#                       /start  +  onboarding
# ════════════════════════════════════════════════════════════
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    db.upsert_user(u.id, u.username)

    sub = db.active_subscription(u.id)
    user_row = db.get_user(u.id)

    if sub and db.has_mail_backend(user_row):
        await update.message.reply_text(
            f"👋 Welcome back, {u.first_name}!\n"
            f"Your *{get_plan(sub['plan_code']).label}* plan is active.",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=main_menu_kb(),
        )
        return ConversationHandler.END

    await update.message.reply_text(
        "🤖 *Welcome to Bulk Emails Bot!*\n\n"
        "I'll help you send emails in bulk to your contact lists, safely and on schedule.\n\n"
        "First — what kind of email account will you be sending *from*?",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=account_type_kb(),
    )
    return ACCOUNT_TYPE


async def on_account_type(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    choice = q.data.split(":", 1)[1]
    db.set_account_type(q.from_user.id, choice)
    ctx.user_data["account_type"] = choice

    nice = "Personal" if choice == "personal" else "Workspace"
    await q.edit_message_text(
        f"✅ Got it — *{nice}* email.\n\nNow choose your billing cycle:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=cycle_kb(),
    )
    return BILLING_CYCLE


async def on_cycle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    cycle = q.data.split(":", 1)[1]
    ctx.user_data["cycle"] = cycle
    await q.edit_message_text(
        f"💼 *{cycle.title()} plans*\nPick the one that fits your daily volume:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=plans_kb(cycle),
    )
    return PICK_PLAN


async def on_back_cycle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text("Choose your billing cycle:", reply_markup=cycle_kb())
    return BILLING_CYCLE


async def on_plan(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    code = q.data.split(":", 1)[1]
    plan = get_plan(code)
    if not plan:
        await q.edit_message_text("❌ Plan not found.")
        return ConversationHandler.END

    ctx.user_data["plan_code"] = code
    await q.edit_message_text(
        f"🧾 *Selected:* {plan.label}\n"
        f"*Price:* {fmt_money(plan.price)}\n"
        f"*Daily limit:* {plan.daily_limit} emails\n"
        f"*Duration:* {plan.duration_days} days\n\n"
        "How do you want me to send mail on your behalf?\n\n"
        "🔐 *Gmail OAuth* — 1-click, no passwords (Gmail / Workspace only)\n"
        "⚙️ *SMTP* — works with Zoho, Outlook, Yahoo, cPanel, any provider",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=backend_kb(),
    )
    return PICK_BACKEND


# ────── Backend choice ──────
async def on_backend(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    choice = q.data.split(":", 1)[1]
    ctx.user_data["backend"] = choice

    if choice == "smtp":
        await q.edit_message_text(
            "⚙️ *SMTP setup*\n\n"
            "👉 Send me your *SMTP host*\n"
            "_Examples:_ `smtp.gmail.com`, `smtp.office365.com`, `smtp.zoho.com`, `mail.yourdomain.com`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return SMTP_HOST

    # ── Gmail OAuth path ──
    if not HAS_GOOGLE_OAUTH:
        await q.edit_message_text("Google OAuth is not configured. Please use SMTP.")
        return ConversationHandler.END

    state = google_oauth.new_state(q.from_user.id)
    auth_url = google_oauth.build_auth_url(state)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔐 Connect Gmail", url=auth_url)],
        [InlineKeyboardButton("✅ I've connected — continue", callback_data="goog:check")],
    ])
    await q.edit_message_text(
        "🔐 *Connect your Gmail account*\n\n"
        "1. Tap the button below and sign in to Google.\n"
        "2. Grant *“send email”* permission.\n"
        "3. You'll be redirected back; then tap *✅ I've connected*.\n\n"
        "_Nothing is sent yet — this just lets the bot send mail through your account "
        "without storing your password._",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=kb,
    )
    return AWAIT_GOOGLE


async def on_google_check(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    row = db.get_user(q.from_user.id)
    if not row or row["backend"] != "gmail" or not row["google_refresh_tok"]:
        await q.edit_message_text(
            "⌛ I haven't received the Google confirmation yet.\n"
            "Make sure you completed the consent screen, then tap *✅ I've connected* again.",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔁 Try again", callback_data="goog:check")],
            ]),
        )
        return AWAIT_GOOGLE
    await q.edit_message_text(
        f"✅ Connected as *{row['google_email']}*\n\n"
        "Now send me the *display name* recipients should see (e.g. `Acme Marketing`):",
        parse_mode=ParseMode.MARKDOWN,
    )
    return GOOGLE_FROMNAME


async def on_google_fromname(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    row = db.get_user(update.effective_user.id)
    db.set_gmail_oauth(update.effective_user.id, row["google_email"], row["google_refresh_tok"], from_name=name)
    return await _proceed_to_payment(update, ctx)


# ────── SMTP collection ──────
async def on_smtp_host(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["smtp_host"] = update.message.text.strip()
    await update.message.reply_text("📨 SMTP *port*? (usually `587` for TLS or `465` for SSL)",
                                    parse_mode=ParseMode.MARKDOWN)
    return SMTP_PORT


async def on_smtp_port(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        ctx.user_data["smtp_port"] = int(update.message.text.strip())
    except ValueError:
        await update.message.reply_text("Port must be a number. Try again:")
        return SMTP_PORT
    await update.message.reply_text("📧 Your full *email address* (this will be the SMTP username & From address):",
                                    parse_mode=ParseMode.MARKDOWN)
    return SMTP_USER


async def on_smtp_user(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["smtp_user"] = update.message.text.strip()
    await update.message.reply_text(
        "🔐 Your *SMTP password / app password*.\n"
        "_For Gmail/Workspace SMTP: generate an App Password at https://myaccount.google.com/apppasswords_",
        parse_mode=ParseMode.MARKDOWN,
    )
    return SMTP_PASS


async def on_smtp_pass(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["smtp_pass"] = update.message.text.strip()
    try:
        await update.message.delete()
    except Exception:
        pass
    await update.message.reply_text(
        "👤 Finally, a *display name* recipients will see (e.g. `Acme Marketing`):",
        parse_mode=ParseMode.MARKDOWN,
    )
    return SMTP_FROMNAME


async def on_smtp_fromname(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["from_name"] = update.message.text.strip()
    db.set_smtp(
        update.effective_user.id,
        ctx.user_data["smtp_host"],
        ctx.user_data["smtp_port"],
        ctx.user_data["smtp_user"],
        ctx.user_data["smtp_pass"],
        ctx.user_data["from_name"],
    )
    return await _proceed_to_payment(update, ctx)


# ────── Common: create Flutterwave payment after mail backend is ready ──────
async def _proceed_to_payment(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    tg_id = update.effective_user.id
    plan = get_plan(ctx.user_data["plan_code"])
    tx_ref = flw.new_tx_ref(tg_id)
    db.create_pending(tx_ref, tg_id, plan.code)

    user_row = db.get_user(tg_id)
    payer_email = user_row["google_email"] or user_row["smtp_user"] or "noreply@example.com"
    payer_name  = user_row["from_name"] or update.effective_user.first_name

    redirect_url = f"{PUBLIC_BASE_URL}/flw/callback" if PUBLIC_BASE_URL else "https://example.com/return"

    try:
        link = await flw.create_payment_link(
            tx_ref=tx_ref, amount=plan.price,
            email=payer_email, name=payer_name,
            redirect_url=redirect_url, plan_label=plan.label,
        )
    except Exception as e:  # noqa: BLE001
        log.exception("flw error")
        await update.message.reply_text(f"❌ Couldn't create payment link: {e}")
        return ConversationHandler.END

    ctx.user_data["tx_ref"] = tx_ref
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("💳 Pay with Flutterwave", url=link)],
        [InlineKeyboardButton("✅ I've paid — verify now", callback_data=f"verify:{tx_ref}")],
    ])
    await update.message.reply_text(
        f"🧾 *{plan.label}*\nAmount: *{fmt_money(plan.price)}*\n\n"
        "Tap the button below to pay securely on Flutterwave. "
        "Once payment completes, come back and tap *✅ I've paid*.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=kb,
    )
    return AWAIT_PAYMENT


# ────── Payment verification ──────
async def verify_and_activate(update_or_q, tg_id: int, tx_ref: str, send_msg) -> bool:
    pending = db.get_pending(tx_ref)
    if not pending:
        sub = db.active_subscription(tg_id)
        if sub and sub["tx_ref"] == tx_ref:
            await send_msg("✅ Subscription is already active.")
            return True
        await send_msg("❓ No pending payment found for that reference.")
        return False

    import aiohttp
    headers = {"Authorization": f"Bearer {os.getenv('FLW_SECRET_KEY','')}"}
    async with aiohttp.ClientSession() as s:
        async with s.get(
            "https://api.flutterwave.com/v3/transactions/verify_by_reference",
            params={"tx_ref": tx_ref}, headers=headers, timeout=30,
        ) as r:
            data = await r.json()

    if data.get("status") != "success":
        await send_msg("⏳ Payment not confirmed yet. Try again in a moment.")
        return False

    tx = data["data"]
    plan = get_plan(pending["plan_code"])
    if (
        tx.get("status") == "successful"
        and int(float(tx.get("amount", 0))) >= plan.price
        and tx.get("currency") == CURRENCY
    ):
        db.activate_subscription(tx_ref, tg_id, plan.code, plan.daily_limit, plan.duration_days)
        # Use HTML mode to avoid Markdown issues with plan labels containing • etc.
        await safe_send(
            send_msg,
            f"🎉 <b>Payment confirmed!</b>\n\n"
            f"Plan: <b>{plan.label}</b>\n"
            f"Daily limit: <b>{plan.daily_limit} emails</b>\n"
            f"Valid for <b>{plan.duration_days} days</b>.\n\n"
            "Tap <b>📤 Send Message</b> to start blasting.",
            parse_mode=ParseMode.HTML,
            reply_markup=main_menu_kb(),
        )
        return True

    await send_msg(f"❌ Payment status: `{tx.get('status')}`. If you were charged, contact support.",
                   parse_mode=ParseMode.MARKDOWN)
    return False


async def on_verify_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer("Verifying…")
    tx_ref = q.data.split(":", 1)[1]

    async def send(msg, **kw):
        await ctx.bot.send_message(chat_id=q.from_user.id, text=msg, **kw)

    ok = await verify_and_activate(q, q.from_user.id, tx_ref, send)
    return ConversationHandler.END if ok else AWAIT_PAYMENT


async def cmd_verify(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.message.reply_text("Usage: `/verify <tx_ref>`", parse_mode=ParseMode.MARKDOWN)
        return
    await verify_and_activate(update, update.effective_user.id, ctx.args[0], update.message.reply_text)


# ════════════════════════════════════════════════════════════
#                  Compose & send  conversation
# ════════════════════════════════════════════════════════════
async def menu_send(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    tg_id = update.effective_user.id
    sub = db.active_subscription(tg_id)
    if not sub:
        await update.message.reply_text(
            "⛔ *Your subscription has ended or you don't have one yet.*\nTap /start to pick a plan.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return ConversationHandler.END

    user_row = db.get_user(tg_id)
    if not db.has_mail_backend(user_row):
        await update.message.reply_text("⚠️ No mail backend configured. Run /start.")
        return ConversationHandler.END

    sent_today = db.get_today_sent(tg_id)
    left = sub["daily_limit"] - sent_today
    if left <= 0:
        await update.message.reply_text(
            f"🚦 You've hit today's limit of *{sub['daily_limit']}* emails.\n"
            "Come back tomorrow — limit resets at 00:00 UTC.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return ConversationHandler.END

    await update.message.reply_text(
        f"📨 You have *{left}* emails left today.\n\n"
        "✏️ What's the *subject* of your email?",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=ReplyKeyboardRemove(),
    )
    return COMPOSE_SUBJECT


async def on_subject(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["subject"] = update.message.text.strip()
    await update.message.reply_text(
        "📝 Now paste the *message body*.\n\n"
        "_You may include HTML (e.g. `<b>bold</b>`, `<a href=\"…\">link</a>`)._\n"
        "Send /cancel to abort.",
        parse_mode=ParseMode.MARKDOWN,
    )
    return COMPOSE_BODY


async def on_body(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["body"] = update.message.text
    await update.message.reply_text(
        "✅ *Message accepted.*\n\n"
        "📥 Now send me your *recipient list*. Two ways:\n"
        "• *Paste* the addresses (commas / spaces / new lines all fine), or\n"
        "• *Upload* a `.csv`, `.txt` or `.xlsx` file (I'll auto-detect the `email` column).",
        parse_mode=ParseMode.MARKDOWN,
    )
    return COMPOSE_RECIPIENTS


MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB


async def _handle_recipient_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE,
                                 emails: list[str], source: str) -> int:
    """Shared logic for both pasted text and uploaded files."""
    tg_id = update.effective_user.id
    sub = db.active_subscription(tg_id)
    if not sub:
        await update.message.reply_text("⛔ Your subscription expired while composing. Run /start.")
        return ConversationHandler.END

    if not emails:
        await update.message.reply_text(
            f"⚠️ I couldn't find any valid email addresses in that {source}.\n"
            "Paste them directly or upload another file:",
        )
        return COMPOSE_RECIPIENTS

    sent_today = db.get_today_sent(tg_id)
    left = sub["daily_limit"] - sent_today
    requested = len(emails)

    if requested > left:
        await update.message.reply_text(
            f"❌ *Too many recipients.*\n\n"
            f"Your {source} contains *{requested}* addresses but you only have *{left}* emails left today "
            f"(plan: {sub['daily_limit']}/day, already sent {sent_today}).\n\n"
            "Trim your list and send again, or wait until tomorrow.",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=main_menu_kb(),
        )
        return ConversationHandler.END

    ctx.user_data["recipients"] = emails
    preview = ", ".join(emails[:5]) + (f"  …(+{len(emails)-5} more)" if len(emails) > 5 else "")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🚀 Send Now",  callback_data="confirm:yes"),
         InlineKeyboardButton("❌ Cancel",    callback_data="confirm:no")],
    ])
    await update.message.reply_text(
        f"📤 *Ready to send* (from {source})\n\n"
        f"Recipients: *{requested}*\n"
        f"After this you'll have *{left - requested}* emails left today.\n\n"
        f"_{preview}_\n\nConfirm?",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=kb,
    )
    return CONFIRM_SEND


async def on_recipients(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    emails = rcp.from_text(update.message.text or "")
    return await _handle_recipient_list(update, ctx, emails, source="pasted text")


async def on_recipients_file(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    doc = update.message.document
    if not doc:
        await update.message.reply_text("⚠️ Please upload a `.csv`, `.txt` or `.xlsx` file, or paste the list.")
        return COMPOSE_RECIPIENTS

    if doc.file_size and doc.file_size > MAX_UPLOAD_BYTES:
        await update.message.reply_text(
            f"📦 That file is too big ({doc.file_size//1024} KB). "
            f"Max {MAX_UPLOAD_BYTES//1024//1024} MB — split it or paste directly.",
        )
        return COMPOSE_RECIPIENTS

    await update.message.reply_text(f"📥 Got *{doc.file_name}* — extracting emails…",
                                    parse_mode=ParseMode.MARKDOWN)
    try:
        tg_file = await doc.get_file()
        data = bytes(await tg_file.download_as_bytearray())
        emails = rcp.from_file(doc.file_name or "", data)
    except Exception as e:  # noqa: BLE001
        await update.message.reply_text(f"❌ Couldn't read file: `{e}`",
                                        parse_mode=ParseMode.MARKDOWN)
        return COMPOSE_RECIPIENTS

    return await _handle_recipient_list(update, ctx, emails, source=f"file `{doc.file_name}`")


async def on_confirm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data.endswith(":no"):
        await q.edit_message_text("❌ Cancelled.")
        await ctx.bot.send_message(q.from_user.id, "Back to menu:", reply_markup=main_menu_kb())
        return ConversationHandler.END

    tg_id = q.from_user.id
    user = db.get_user(tg_id)
    subject = ctx.user_data["subject"]
    body    = ctx.user_data["body"]
    recipients = ctx.user_data["recipients"]

    await q.edit_message_text(f"🚀 Sending to {len(recipients)} recipients… I'll update you.")

    async def progress(done, total):
        try:
            await ctx.bot.send_message(tg_id, f"… {done}/{total} sent")
        except Exception:
            pass

    is_html = "<" in body and ">" in body
    try:
        sent, failures = await bulk_send(
            user_row=user,
            recipients=recipients,
            subject=subject,
            body_html=body if is_html else "",
            body_text=body if not is_html else "",
            progress_cb=progress,
        )
    except Exception as e:  # noqa: BLE001
        log.exception("send")
        await ctx.bot.send_message(tg_id, f"❌ Send error: `{e}`",
                                   parse_mode=ParseMode.MARKDOWN,
                                   reply_markup=main_menu_kb())
        return ConversationHandler.END

    db.add_today_sent(tg_id, sent)
    sub = db.active_subscription(tg_id)
    left = sub["daily_limit"] - db.get_today_sent(tg_id) if sub else 0

    fail_txt = ""
    if failures:
        fail_txt = "\n\n⚠️ *Failed:*\n" + "\n".join(f"• `{a}` — {err}" for a, err in failures[:10])
        if len(failures) > 10:
            fail_txt += f"\n…and {len(failures)-10} more."

    await ctx.bot.send_message(
        tg_id,
        f"✅ *Done!* Sent *{sent}/{len(recipients)}*\n"
        f"Remaining today: *{left}* / {sub['daily_limit']}{fail_txt}",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=main_menu_kb(),
    )
    return ConversationHandler.END


# ════════════════════════════════════════════════════════════
#                       Simple menu items
# ════════════════════════════════════════════════════════════
async def menu_plan(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    tg_id = update.effective_user.id
    sub = db.active_subscription(tg_id)
    if not sub:
        await update.message.reply_text("You don't have an active plan. Tap /start.")
        return
    plan = get_plan(sub["plan_code"])
    sent_today = db.get_today_sent(tg_id)
    left = sub["daily_limit"] - sent_today
    expires_in = max(0, sub["end_ts"] - int(time.time()))
    days_left = expires_in // 86400
    await update.message.reply_text(
        f"📊 *Your Plan*\n\n"
        f"• {plan.label}\n"
        f"• Sent today: *{sent_today}* / {sub['daily_limit']}\n"
        f"• Remaining today: *{left}*\n"
        f"• Expires in: *{days_left} day(s)*",
        parse_mode=ParseMode.MARKDOWN,
    )


async def menu_settings(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = db.get_user(update.effective_user.id)
    if not u or not db.has_mail_backend(u):
        await update.message.reply_text("No mail backend configured. /start to set it up.")
        return
    if u["backend"] == "gmail":
        body = (
            f"⚙️ *Mail Settings*\n"
            f"Backend: *Gmail OAuth*\n"
            f"Account: `{u['google_email']}`\n"
            f"From: `{u['from_name']}`\n\n"
            "Use /reset to disconnect."
        )
    else:
        body = (
            f"⚙️ *Mail Settings*\n"
            f"Backend: *SMTP*\n"
            f"Host: `{u['smtp_host']}`\n"
            f"Port: `{u['smtp_port']}`\n"
            f"User: `{u['smtp_user']}`\n"
            f"From: `{u['from_name']}`\n\n"
            "Use /reset to reconfigure."
        )
    await update.message.reply_text(body, parse_mode=ParseMode.MARKDOWN)


async def menu_renew(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Choose your billing cycle:", reply_markup=ReplyKeyboardRemove())
    await update.message.reply_text("…", reply_markup=cycle_kb())
    return BILLING_CYCLE


async def menu_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "ℹ️ *Help*\n\n"
        "• /start — onboarding / change plan\n"
        "• /verify <tx_ref> — re-check a payment\n"
        "• /reset — clear my data & disconnect mail\n"
        "• /cancel — abort current step\n\n"
        "Daily limit resets at 00:00 UTC.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await update.message.reply_text("Cancelled.", reply_markup=main_menu_kb())
    return ConversationHandler.END


async def cmd_reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    from db import conn
    tg_id = update.effective_user.id
    with conn() as c:
        c.execute("DELETE FROM users WHERE tg_id=?", (tg_id,))
        c.execute("DELETE FROM subscriptions WHERE tg_id=?", (tg_id,))
        c.execute("DELETE FROM daily_usage WHERE tg_id=?", (tg_id,))
        c.execute("DELETE FROM pending_payments WHERE tg_id=?", (tg_id,))
    await update.message.reply_text("🧹 Wiped. Tap /start to begin again.", reply_markup=ReplyKeyboardRemove())


# ════════════════════════════════════════════════════════════
#       aiohttp side-server: Flutterwave + Google callback
# ════════════════════════════════════════════════════════════
async def start_webhook_server(app: Application):
    from aiohttp import web

    # ───────── Flutterwave redirect ─────────
    async def flw_callback(request: web.Request):
        tx_ref = request.query.get("tx_ref")
        status = request.query.get("status")
        if tx_ref and status == "successful":
            pending = db.get_pending(tx_ref)
            if pending:
                async def _send(msg, **kw):
                    await app.bot.send_message(chat_id=pending["tg_id"], text=msg, **kw)
                await verify_and_activate(None, pending["tg_id"], tx_ref, _send)
        return web.Response(text="<h2>You can close this tab and return to Telegram ✨</h2>",
                            content_type="text/html")

    # ───────── Flutterwave webhook ─────────
    async def flw_webhook(request: web.Request):
        secret = request.headers.get("verif-hash", "")
        if secret != os.getenv("FLW_SECRET_HASH", ""):
            return web.Response(status=401)
        payload = await request.json()
        data = payload.get("data", {})
        tx_ref = data.get("tx_ref")
        if tx_ref:
            pending = db.get_pending(tx_ref)
            if pending:
                async def _send(msg, **kw):
                    await app.bot.send_message(chat_id=pending["tg_id"], text=msg, **kw)
                await verify_and_activate(None, pending["tg_id"], tx_ref, _send)
        return web.Response(text="ok")

    # ───────── Google OAuth callback ─────────
    async def google_cb(request: web.Request):
        state = request.query.get("state", "")
        code  = request.query.get("code", "")
        err   = request.query.get("error")
        if err:
            return web.Response(text=f"❌ Google returned: {err}", content_type="text/html")

        tg_id = google_oauth.consume_state(state)
        if not tg_id or not code:
            return web.Response(text="❌ Invalid or expired state. Try again from Telegram.",
                                content_type="text/html", status=400)
        try:
            tokens = await google_oauth.exchange_code(code)
            email  = await google_oauth.get_user_email(tokens["access_token"])
            refresh = tokens.get("refresh_token")
            if not refresh:
                return web.Response(
                    text="<h3>Google didn't return a refresh token.</h3>"
                         "<p>Go to https://myaccount.google.com/permissions, "
                         "remove Bulk Emails Bot, then try connecting again.</p>",
                    content_type="text/html", status=400,
                )
            db.set_gmail_oauth(tg_id, email, refresh)
            try:
                await app.bot.send_message(
                    chat_id=tg_id,
                    text=f"🔐 Gmail connected: *{email}*\n"
                         "Switch back to the chat and tap *✅ I've connected — continue*.",
                    parse_mode=ParseMode.MARKDOWN,
                )
            except Exception:
                pass
            return web.Response(
                text=f"<h2>✅ Connected as {email}</h2>"
                     "<p>You can close this tab and return to Telegram.</p>",
                content_type="text/html",
            )
        except Exception as e:  # noqa: BLE001
            log.exception("google cb")
            return web.Response(text=f"Error: {e}", content_type="text/html", status=500)

    aio = web.Application()
    aio.router.add_get("/flw/callback", flw_callback)
    aio.router.add_post("/flw/webhook", flw_webhook)
    aio.router.add_get("/google/callback", google_cb)
    aio.router.add_get("/", lambda r: web.Response(text="ok"))

    runner = web.AppRunner(aio)
    await runner.setup()
    port = int(os.getenv("WEBHOOK_PORT", "8080"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    log.info("Webhook server up on :%s", port)


# ════════════════════════════════════════════════════════════
#                            main
# ════════════════════════════════════════════════════════════
def build_app() -> Application:
    db.init()
    app = Application.builder().token(BOT_TOKEN).build()

    onboarding = ConversationHandler(
        entry_points=[
            CommandHandler("start", cmd_start),
            MessageHandler(filters.Regex(r"^🔄 Renew / Upgrade$"), menu_renew),
        ],
        states={
            ACCOUNT_TYPE:   [CallbackQueryHandler(on_account_type, pattern=r"^acct:")],
            BILLING_CYCLE:  [CallbackQueryHandler(on_cycle, pattern=r"^cycle:")],
            PICK_PLAN:      [
                CallbackQueryHandler(on_plan, pattern=r"^plan:"),
                CallbackQueryHandler(on_back_cycle, pattern=r"^back:cycle$"),
            ],
            PICK_BACKEND:   [CallbackQueryHandler(on_backend, pattern=r"^be:")],
            AWAIT_GOOGLE:   [CallbackQueryHandler(on_google_check, pattern=r"^goog:check$")],
            GOOGLE_FROMNAME:[MessageHandler(filters.TEXT & ~filters.COMMAND, on_google_fromname)],
            SMTP_HOST:      [MessageHandler(filters.TEXT & ~filters.COMMAND, on_smtp_host)],
            SMTP_PORT:      [MessageHandler(filters.TEXT & ~filters.COMMAND, on_smtp_port)],
            SMTP_USER:      [MessageHandler(filters.TEXT & ~filters.COMMAND, on_smtp_user)],
            SMTP_PASS:      [MessageHandler(filters.TEXT & ~filters.COMMAND, on_smtp_pass)],
            SMTP_FROMNAME:  [MessageHandler(filters.TEXT & ~filters.COMMAND, on_smtp_fromname)],
            AWAIT_PAYMENT:  [CallbackQueryHandler(on_verify_button, pattern=r"^verify:")],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
        allow_reentry=True,
    )

    compose = ConversationHandler(
        entry_points=[MessageHandler(filters.Regex(r"^📤 Send Message$"), menu_send)],
        states={
            COMPOSE_SUBJECT:    [MessageHandler(filters.TEXT & ~filters.COMMAND, on_subject)],
            COMPOSE_BODY:       [MessageHandler(filters.TEXT & ~filters.COMMAND, on_body)],
            COMPOSE_RECIPIENTS: [
                MessageHandler(filters.Document.ALL, on_recipients_file),
                MessageHandler(filters.TEXT & ~filters.COMMAND, on_recipients),
            ],
            CONFIRM_SEND:       [CallbackQueryHandler(on_confirm, pattern=r"^confirm:")],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
    )

    app.add_handler(onboarding)
    app.add_handler(compose)

    # admin commands
    admin.register(app)

    app.add_handler(CommandHandler("verify", cmd_verify))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("reset",  cmd_reset))

    app.add_handler(MessageHandler(filters.Regex(r"^📊 My Plan$"),         menu_plan))
    app.add_handler(MessageHandler(filters.Regex(r"^⚙️ Mail Settings$"),  menu_settings))
    app.add_handler(MessageHandler(filters.Regex(r"^ℹ️ Help$"),            menu_help))

    app.add_error_handler(global_error_handler)

    async def _post_init(a: Application):
        await start_webhook_server(a)

    app.post_init = _post_init
    return app


if __name__ == "__main__":
    if not BOT_TOKEN:
        raise SystemExit("Set BOT_TOKEN in .env")
    application = build_app()
    log.info("Bulk Emails bot starting…")
    application.run_polling(allowed_updates=Update.ALL_TYPES)
