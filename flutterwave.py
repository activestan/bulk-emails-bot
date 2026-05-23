"""Thin async wrapper around Flutterwave Standard API."""
import os
import uuid
import aiohttp

FLW_SECRET = os.getenv("FLW_SECRET_KEY", "")
CURRENCY   = os.getenv("CURRENCY", "NGN")
BASE       = "https://api.flutterwave.com/v3"


def new_tx_ref(tg_id: int) -> str:
    return f"bulkemails-{tg_id}-{uuid.uuid4().hex[:10]}"


async def create_payment_link(
    *,
    tx_ref: str,
    amount: int,
    email: str,
    name: str,
    redirect_url: str,
    plan_label: str,
) -> str:
    """Returns a hosted Flutterwave checkout URL."""
    payload = {
        "tx_ref": tx_ref,
        "amount": str(amount),
        "currency": CURRENCY,
        "redirect_url": redirect_url,
        "customer": {"email": email, "name": name},
        "customizations": {
            "title": "Bulk Emails Bot",
            "description": plan_label,
        },
    }
    headers = {"Authorization": f"Bearer {FLW_SECRET}"}
    async with aiohttp.ClientSession() as s:
        async with s.post(f"{BASE}/payments", json=payload, headers=headers, timeout=30) as r:
            data = await r.json()
            if data.get("status") != "success":
                raise RuntimeError(f"Flutterwave error: {data}")
            return data["data"]["link"]


async def verify_transaction(transaction_id: str) -> dict:
    headers = {"Authorization": f"Bearer {FLW_SECRET}"}
    async with aiohttp.ClientSession() as s:
        async with s.get(f"{BASE}/transactions/{transaction_id}/verify", headers=headers, timeout=30) as r:
            return await r.json()
