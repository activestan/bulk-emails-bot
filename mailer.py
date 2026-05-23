"""Async bulk sender. Supports two backends:

  • 'smtp'  — uses the user's SMTP creds (host/port/user/pass)
  • 'gmail' — uses the Google OAuth refresh token + Gmail API
"""
import asyncio
import re
from email.message import EmailMessage

import aiosmtplib

import google_oauth

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def parse_email_list(raw: str) -> list[str]:
    """Accepts comma / newline / space separated emails. Dedupes, lowercases."""
    parts = re.split(r"[\s,;]+", raw.strip())
    out, seen = [], set()
    for p in parts:
        e = p.strip().lower()
        if e and EMAIL_RE.match(e) and e not in seen:
            seen.add(e)
            out.append(e)
    return out


# ───────────────────────── SMTP backend ─────────────────────────
async def _smtp_bulk(
    *, host, port, user, password, from_name, recipients, subject,
    body_html, body_text, per_message_delay, progress_cb,
):
    use_tls   = port == 465
    start_tls = port in (587, 25)
    smtp = aiosmtplib.SMTP(hostname=host, port=port, use_tls=use_tls, timeout=30)
    await smtp.connect()
    if start_tls:
        try:
            await smtp.starttls()
        except aiosmtplib.SMTPException:
            pass
    await smtp.login(user, password)

    sent, failures = 0, []
    try:
        for i, addr in enumerate(recipients, 1):
            try:
                msg = EmailMessage()
                msg["From"] = f"{from_name} <{user}>" if from_name else user
                msg["To"] = addr
                msg["Subject"] = subject
                msg.set_content(body_text or "Please view this message in an HTML compatible client.")
                if body_html:
                    msg.add_alternative(body_html, subtype="html")
                await smtp.send_message(msg)
                sent += 1
            except Exception as e:  # noqa: BLE001
                failures.append((addr, str(e)[:120]))
            if progress_cb and i % 10 == 0:
                await progress_cb(i, len(recipients))
            await asyncio.sleep(per_message_delay)
    finally:
        try:
            await smtp.quit()
        except Exception:  # noqa: BLE001
            pass
    return sent, failures


# ───────────────────────── Gmail OAuth backend ─────────────────────────
async def _gmail_bulk(
    *, refresh_token, from_email, from_name, recipients, subject,
    body_html, body_text, per_message_delay, progress_cb,
):
    # exchange refresh -> short-lived access token (valid ~1 hour, plenty)
    access_token = await google_oauth.refresh_access_token(refresh_token)

    sent, failures = 0, []
    for i, addr in enumerate(recipients, 1):
        try:
            await google_oauth.gmail_send(
                access_token=access_token,
                from_addr=from_email, from_name=from_name,
                to_addr=addr, subject=subject,
                body_html=body_html, body_text=body_text,
            )
            sent += 1
        except Exception as e:  # noqa: BLE001
            err = str(e)
            failures.append((addr, err[:120]))
            # if token expired mid-run, refresh once and retry next iteration
            if "401" in err or "invalid" in err.lower():
                try:
                    access_token = await google_oauth.refresh_access_token(refresh_token)
                except Exception:
                    pass
        if progress_cb and i % 10 == 0:
            await progress_cb(i, len(recipients))
        await asyncio.sleep(per_message_delay)
    return sent, failures


# ───────────────────────── public entry ─────────────────────────
async def bulk_send(
    *, user_row,                       # sqlite Row from db.get_user
    recipients: list[str], subject: str, body_html: str, body_text: str,
    per_message_delay: float = 0.4,
    progress_cb=None,
) -> tuple[int, list[tuple[str, str]]]:
    backend  = user_row["backend"] or "smtp"
    from_name = user_row["from_name"] or ""

    if backend == "gmail":
        return await _gmail_bulk(
            refresh_token=user_row["google_refresh_tok"],
            from_email=user_row["google_email"],
            from_name=from_name,
            recipients=recipients, subject=subject,
            body_html=body_html, body_text=body_text,
            per_message_delay=per_message_delay,
            progress_cb=progress_cb,
        )

    return await _smtp_bulk(
        host=user_row["smtp_host"], port=user_row["smtp_port"],
        user=user_row["smtp_user"], password=user_row["smtp_pass"],
        from_name=from_name,
        recipients=recipients, subject=subject,
        body_html=body_html, body_text=body_text,
        per_message_delay=per_message_delay,
        progress_cb=progress_cb,
    )
