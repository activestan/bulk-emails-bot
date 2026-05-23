"""
Admin commands (Telegram-side) for Bulk Emails bot.

Set ADMIN_IDS env var to a comma-separated list of Telegram user IDs, e.g.
    ADMIN_IDS=123456789,987654321

Available commands (admins only):
    /admin                       -> dashboard overview
    /users [page]                -> list users (10 per page)
    /userinfo <tg_id>            -> full detail on one user
    /grant <tg_id> <plan_code> [days]
                                 -> manually activate a subscription
    /revoke <tg_id>              -> cancel a user's active subscription
    /addemails <tg_id> <n>       -> grant N extra emails today (negative removes)
    /broadcast <msg>             -> DM every user
    /resetuser <tg_id>           -> wipe a user (full reset)
"""
from __future__ import annotations

import os
import time
import asyncio
import html
import logging

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import CommandHandler, ContextTypes

import db
from plans import PLANS, get_plan

log = logging.getLogger("bulk-emails.admin")


def _admin_ids() -> set[int]:
    raw = os.getenv("ADMIN_IDS", "")
    out = set()
    for chunk in raw.replace(" ", "").split(","):
        if chunk.isdigit():
            out.add(int(chunk))
    return out


def is_admin(tg_id: int) -> bool:
    return tg_id in _admin_ids()


def h(s) -> str:
    """Escape user-controlled text for safe HTML rendering."""
    return html.escape(str(s) if s is not None else "—")


async def reply(update: Update, text: str, **kwargs):
    """Send via HTML with automatic plain-text fallback if anything goes wrong."""
    try:
        return await update.message.reply_text(text, parse_mode=ParseMode.HTML, **kwargs)
    except Exception as e:
        log.warning("admin reply HTML failed (%s) — falling back to plain", e)
        # strip tags and try plain
        plain = text
        for tag in ("<b>", "</b>", "<i>", "</i>", "<code>", "</code>", "<pre>", "</pre>"):
            plain = plain.replace(tag, "")
        try:
            return await update.message.reply_text(plain, **kwargs)
        except Exception:
            log.exception("admin reply plain also failed")


async def _deny(update: Update):
    await update.message.reply_text("⛔ Admins only.")


# ───────────────────────── /admin ─────────────────────────
async def cmd_admin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await _deny(update)
    now = int(time.time())
    with db.conn() as c:
        total_users  = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        with_backend = c.execute(
            "SELECT COUNT(*) FROM users WHERE smtp_host IS NOT NULL OR google_refresh_tok IS NOT NULL"
        ).fetchone()[0]
        active_subs  = c.execute(
            "SELECT COUNT(*) FROM subscriptions WHERE active=1 AND end_ts>?", (now,)
        ).fetchone()[0]
        sent_today_total = c.execute(
            "SELECT COALESCE(SUM(sent),0) FROM daily_usage WHERE day=?",
            (time.strftime("%Y-%m-%d", time.gmtime()),),
        ).fetchone()[0]
        revenue_rows = c.execute(
            "SELECT plan_code, COUNT(*) FROM subscriptions GROUP BY plan_code"
        ).fetchall()

    total_rev = 0
    rev_lines = []
    for r in revenue_rows:
        p = get_plan(r["plan_code"])
        if p:
            line_rev = p.price * r[1]
            total_rev += line_rev
            rev_lines.append(f"  • <code>{h(r['plan_code'])}</code> × {r[1]} = {line_rev:,}")

    breakdown = "\n".join(rev_lines) or "  <i>(none yet)</i>"

    await reply(update,
        f"🛡 <b>Admin Dashboard</b>\n\n"
        f"👥 Total users: <b>{total_users}</b>\n"
        f"📧 With mail backend: <b>{with_backend}</b>\n"
        f"✅ Active subscriptions: <b>{active_subs}</b>\n"
        f"📤 Emails sent today (all users): <b>{sent_today_total}</b>\n\n"
        f"💰 <b>Lifetime gross (by plan):</b>\n{breakdown}\n"
        f"  <b>Total: {total_rev:,}</b>\n\n"
        "Commands: /users /userinfo /grant /revoke /addemails /broadcast /resetuser"
    )


# ───────────────────────── /users ─────────────────────────
async def cmd_users(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await _deny(update)
    page = 1
    if ctx.args and ctx.args[0].isdigit():
        page = max(1, int(ctx.args[0]))
    per = 10
    offset = (page - 1) * per

    now = int(time.time())
    with db.conn() as c:
        total = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        rows = c.execute(
            "SELECT u.tg_id, u.username, u.backend, "
            "(SELECT plan_code FROM subscriptions s WHERE s.tg_id=u.tg_id AND s.active=1 AND s.end_ts>? "
            " ORDER BY s.id DESC LIMIT 1) AS plan, "
            "(SELECT end_ts FROM subscriptions s WHERE s.tg_id=u.tg_id AND s.active=1 AND s.end_ts>? "
            " ORDER BY s.id DESC LIMIT 1) AS ends "
            "FROM users u ORDER BY u.created_at DESC LIMIT ? OFFSET ?",
            (now, now, per, offset),
        ).fetchall()

    if not rows:
        await reply(update, "No users on this page.")
        return

    lines = [f"👥 <b>Users — page {page}</b> (total: {total})\n"]
    for r in rows:
        uname = f"@{h(r['username'])}" if r['username'] else "—"
        plan  = r['plan'] or "no sub"
        if r['ends']:
            days = max(0, (r['ends'] - now) // 86400)
            plan = f"{plan} ({days}d left)"
        be = r['backend'] or "—"
        lines.append(f"• <code>{r['tg_id']}</code> {uname} · {h(be)} · <b>{h(plan)}</b>")

    pages = (total + per - 1) // per
    if pages > 1:
        lines.append(f"\n<i>Page {page}/{pages} — /users {page+1} for next</i>")

    await reply(update, "\n".join(lines))


# ───────────────────────── /userinfo ─────────────────────────
async def cmd_userinfo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await _deny(update)
    if not ctx.args or not ctx.args[0].lstrip("-").isdigit():
        await reply(update, "Usage: <code>/userinfo &lt;tg_id&gt;</code>")
        return
    tg_id = int(ctx.args[0])
    u = db.get_user(tg_id)
    if not u:
        await reply(update, "No such user.")
        return

    sub = db.active_subscription(tg_id)
    sent_today = db.get_today_sent(tg_id)

    if u["backend"] == "gmail":
        backend_line = f"Backend: <b>Gmail OAuth</b> (<code>{h(u['google_email'])}</code>)"
    elif u["backend"] == "smtp" and u["smtp_host"]:
        backend_line = (f"Backend: <b>SMTP</b> "
                        f"(<code>{h(u['smtp_user'])}@{h(u['smtp_host'])}:{h(u['smtp_port'])}</code>)")
    else:
        backend_line = "Backend: <b>none</b>"

    if sub:
        plan = get_plan(sub["plan_code"])
        days = max(0, (sub["end_ts"] - int(time.time())) // 86400)
        plan_label = h(plan.label) if plan else h(sub['plan_code'])
        sub_line = (f"Plan: <b>{plan_label}</b> "
                    f"({sub['daily_limit']}/day, expires in {days}d)\n"
                    f"Sent today: <b>{sent_today}/{sub['daily_limit']}</b>\n"
                    f"tx_ref: <code>{h(sub['tx_ref'])}</code>")
    else:
        sub_line = "Subscription: <b>none / expired</b>"

    await reply(update,
        f"👤 <b>User {tg_id}</b>\n"
        f"Username: @{h(u['username'] or '—')}\n"
        f"Account type: {h(u['account_type'] or '—')}\n"
        f"From-name: <code>{h(u['from_name'] or '—')}</code>\n"
        f"{backend_line}\n\n"
        f"{sub_line}"
    )


# ───────────────────────── /grant ─────────────────────────
async def cmd_grant(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await _deny(update)
    if len(ctx.args) < 2:
        plans_list = ", ".join(f"<code>{h(c)}</code>" for c in PLANS)
        await reply(update,
            "Usage: <code>/grant &lt;tg_id&gt; &lt;plan_code&gt; [days]</code>\n\n"
            f"Plans: {plans_list}"
        )
        return

    try:
        tg_id = int(ctx.args[0])
    except ValueError:
        await reply(update, "Bad tg_id.")
        return

    plan_code = ctx.args[1]
    plan = get_plan(plan_code)
    if not plan:
        await reply(update, f"Unknown plan <code>{h(plan_code)}</code>.")
        return

    days = plan.duration_days
    if len(ctx.args) >= 3:
        try:
            days = int(ctx.args[2])
        except ValueError:
            await reply(update, "Bad days value.")
            return

    if not db.get_user(tg_id):
        db.upsert_user(tg_id, None)

    tx_ref = f"admin-grant-{tg_id}-{int(time.time())}"
    db.activate_subscription(tx_ref, tg_id, plan.code, plan.daily_limit, days)

    await reply(update,
        f"✅ Granted <b>{h(plan.label)}</b> to <code>{tg_id}</code> for <b>{days} days</b>.\n"
        f"tx_ref: <code>{tx_ref}</code>"
    )
    # try to notify the user (uses HTML too for the same reason)
    try:
        await ctx.bot.send_message(
            tg_id,
            f"🎁 An admin has activated <b>{h(plan.label)}</b> on your account "
            f"(<b>{plan.daily_limit} emails/day</b> for <b>{days} days</b>).\n"
            "Tap /start to begin.",
            parse_mode=ParseMode.HTML,
        )
    except Exception as e:
        log.info("Could not DM granted user %s: %s", tg_id, e)


# ───────────────────────── /revoke ─────────────────────────
async def cmd_revoke(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await _deny(update)
    if not ctx.args or not ctx.args[0].isdigit():
        await reply(update, "Usage: <code>/revoke &lt;tg_id&gt;</code>")
        return
    tg_id = int(ctx.args[0])
    with db.conn() as c:
        rows = c.execute(
            "UPDATE subscriptions SET active=0 WHERE tg_id=? AND active=1", (tg_id,)
        ).rowcount
    await reply(update, f"🗑 Revoked {rows} active subscription(s) for <code>{tg_id}</code>.")
    try:
        await ctx.bot.send_message(
            tg_id,
            "⛔ Your subscription has been deactivated by an admin. "
            "Contact support if this is a mistake.",
        )
    except Exception:
        pass


# ───────────────────────── /addemails ─────────────────────────
async def cmd_addemails(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await _deny(update)
    if len(ctx.args) < 2 or not ctx.args[0].isdigit():
        await reply(update,
            "Usage: <code>/addemails &lt;tg_id&gt; &lt;n&gt;</code>\n"
            "Positive n = mark as already sent (reduce remaining today)\n"
            "Negative n = give back capacity"
        )
        return
    tg_id = int(ctx.args[0])
    try:
        n = int(ctx.args[1])
    except ValueError:
        await reply(update, "Bad n.")
        return
    db.add_today_sent(tg_id, n)
    await reply(update,
        f"✏️ Adjusted today's counter for <code>{tg_id}</code> by {n:+d}. "
        f"Now sent: <b>{db.get_today_sent(tg_id)}</b>"
    )


# ───────────────────────── /broadcast ─────────────────────────
async def cmd_broadcast(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await _deny(update)
    if not ctx.args:
        await reply(update, "Usage: <code>/broadcast &lt;message&gt;</code>")
        return
    # Take everything after the command as plain text (no formatting attempted on the body)
    msg = update.message.text.split(" ", 1)[1]
    with db.conn() as c:
        rows = c.execute("SELECT tg_id FROM users").fetchall()
    sent = failed = 0
    progress = await update.message.reply_text(f"📣 Broadcasting to {len(rows)} users…")
    for r in rows:
        try:
            # send as plain text to avoid Markdown/HTML issues in user-supplied content
            await ctx.bot.send_message(r["tg_id"], f"📣 Announcement\n\n{msg}")
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)  # ~20 msg/s, safely under Telegram limits
    try:
        await progress.edit_text(f"📣 Done. Sent: {sent}, Failed: {failed}")
    except Exception:
        pass


# ───────────────────────── /resetuser ─────────────────────────
async def cmd_resetuser(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return await _deny(update)
    if not ctx.args or not ctx.args[0].isdigit():
        await reply(update, "Usage: <code>/resetuser &lt;tg_id&gt;</code>")
        return
    tg_id = int(ctx.args[0])
    with db.conn() as c:
        c.execute("DELETE FROM users WHERE tg_id=?", (tg_id,))
        c.execute("DELETE FROM subscriptions WHERE tg_id=?", (tg_id,))
        c.execute("DELETE FROM daily_usage WHERE tg_id=?", (tg_id,))
        c.execute("DELETE FROM pending_payments WHERE tg_id=?", (tg_id,))
    await reply(update, f"🧹 Wiped user <code>{tg_id}</code>.")


# ───────────────────────── handler registration ─────────────────────────
def register(app):
    app.add_handler(CommandHandler("admin",     cmd_admin))
    app.add_handler(CommandHandler("users",     cmd_users))
    app.add_handler(CommandHandler("userinfo",  cmd_userinfo))
    app.add_handler(CommandHandler("grant",     cmd_grant))
    app.add_handler(CommandHandler("revoke",    cmd_revoke))
    app.add_handler(CommandHandler("addemails", cmd_addemails))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))
    app.add_handler(CommandHandler("resetuser", cmd_resetuser))
