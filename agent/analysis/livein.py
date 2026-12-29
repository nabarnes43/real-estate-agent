"""Living in it: what the place costs YOU each month once the other units and a roommate pay their part.

The investment IRR (underwrite.py) treats every unit, including yours, as rented at the market rate, which
is the right way to judge the building as an investment. This answers the other question: how much of
your own money goes out each month, compared with what you pay now.

  you live in the lowest-rent unit; the other units are rented to strangers, so they only pay when occupied
  (vacancy: the share of the year a unit sits empty, 9.2% here, comes off that rent)
  what is left of the monthly cost is split with your roommate: you pay (1 - roommate_share) of it
  your cost = (house cost per month - rent from the other units) x (1 - roommate_share)

The roommate is a person, not a vacancy risk: no vacancy comes off their share.
For a single-family house there are no other units: you pay half the house cost.
Your numbers (what you pay now, the roommate's share) live in data/profile.json (git-ignored, private).
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from agent.config import DATA_DIR

PROFILE_FILE = DATA_DIR / "profile.json"


@dataclass(frozen=True)
class Profile:
    current_housing: float | None = None     # your share of the rent now, per month: BASE RENT ONLY (utilities, internet, pet fee are the same in a house)
    roommate_share: float = 0.5              # share of your unit's rent a roommate pays
    apartment_total: float | None = None     # the WHOLE current apartment's base rent per month (everyone's share), same basis


def load_profile() -> Profile:
    if not PROFILE_FILE.exists():
        return Profile()
    d = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
    return Profile(d.get("current_housing"), d.get("roommate_share", 0.5), d.get("apartment_total"))


def your_monthly_cost(house_cost_per_month: float, unit_rents: list[float], vacancy_pct: float,
                      roommate_share: float) -> dict:
    """house_cost_per_month: mortgage + PMI + tax + insurance + maintenance (no rent in it)."""
    rents = sorted(unit_rents)
    others = rents[1:]
    from_others = sum(others) * (1 - vacancy_pct / 100)
    after_others = house_cost_per_month - from_others
    from_roommate = after_others * roommate_share
    return {"house_cost": round(house_cost_per_month), "from_other_units": round(from_others),
            "from_roommate": round(from_roommate),
            "your_cost": round(after_others - from_roommate)}
