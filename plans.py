"""Subscription plan catalogue for Bulk Emails bot."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    code: str           # unique id used in callback data + db
    label: str          # human readable
    cycle: str          # "weekly" or "monthly"
    daily_limit: int    # emails/day allowed
    price: int          # in major currency unit (e.g. NGN)
    duration_days: int  # 7 or 30


# Reasonable suggested pricing (NGN). Tweak freely.
PLANS: dict[str, Plan] = {
    # ---------- WEEKLY ----------
    "w_20":  Plan("w_20",  "20 emails/day  • 1 week",   "weekly",  20,   9_000, 7),
    "w_50":  Plan("w_50",  "50 emails/day  • 1 week",   "weekly",  50,  18_000, 7),
    "w_100": Plan("w_100", "100 emails/day • 1 week",   "weekly", 100,  32_000, 7),
    "w_200": Plan("w_200", "200 emails/day • 1 week",   "weekly", 200,  55_000, 7),

    # ---------- MONTHLY ----------
    "m_20":  Plan("m_20",  "20 emails/day  • 1 month",  "monthly",  20,  35_000, 30),
    "m_50":  Plan("m_50",  "50 emails/day  • 1 month",  "monthly",  50,  70_000, 30),
    "m_100": Plan("m_100", "100 emails/day • 1 month",  "monthly", 100, 120_000, 30),
    "m_200": Plan("m_200", "200 emails/day • 1 month",  "monthly", 200, 200_000, 30),
    "m_500": Plan("m_500", "500 emails/day • 1 month",  "monthly", 500, 400_000, 30),
}


def plans_for_cycle(cycle: str) -> list[Plan]:
    return [p for p in PLANS.values() if p.cycle == cycle]


def get_plan(code: str) -> Plan | None:
    return PLANS.get(code)
