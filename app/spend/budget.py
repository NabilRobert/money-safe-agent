"""The monthly budget, spent as a daily slice (D14, after Yosan's D65, re-implemented).

Each WIB day may spend what's left of the month divided by the days left, today
included, so a busy morning pauses the agent until midnight rather than for the rest of
the month. Once today's slice is used, no new pack gets a model call: it waits for a
person with `SPENDING_CAP_REASON`. Payouts already approved never call a model, so they
keep running. The month running out is the same case, since the last day's slice is all
that's left.

Two known gaps, both small on the default model:
- the slice is checked before a pack's calls, so the pack that crosses it finishes,
  going over by that pack's calls at most;
- a run that fails part-way (a gateway error, a model timeout) records none of its
  calls, so those are not counted.
"""

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.reconcile.period import JAKARTA
from app.spend.prices import ModelPrice, call_cost_microusd
from app.spend.tables import ModelCall

MICROUSD_PER_USD: Final = 1_000_000
ONE_DAY: Final = timedelta(days=1)
SPENDING_CAP_REASON: Final = "spending cap reached, back tomorrow"


@dataclass(frozen=True)
class TokenUsage:
    """The tokens one model call used, as the model's answer reports them."""

    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class BudgetToday:
    """Where today stands, in micro-dollars."""

    month_budget: int
    spent_before_today: int  # This month, before today.
    spent_today: int
    days_left: int  # In the month, today included.

    @property
    def slice(self) -> int:
        """What today may spend: what's left of the month over the days left."""
        left_this_month = max(self.month_budget - self.spent_before_today, 0)
        return left_this_month // self.days_left

    @property
    def is_used_up(self) -> bool:
        return self.spent_today >= self.slice


def spend_day(moment: datetime) -> date:
    """The WIB day a call's cost counts towards."""
    return moment.astimezone(JAKARTA).date()


def days_left_in_month(today: date) -> int:
    """Days left in the month, today included."""
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    return days_in_month - today.day + 1


def wib_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=JAKARTA)


def spent_between(session: Session, first_day: date, before_day: date) -> int:
    """Micro-dollars spent from the start of `first_day` (WIB) up to the start of
    `before_day`."""
    total = session.scalar(
        select(func.sum(ModelCall.cost_microusd)).where(
            ModelCall.called_at >= wib_midnight(first_day),
            ModelCall.called_at < wib_midnight(before_day),
        )
    )
    # A sum over no rows is NULL. Postgres sums a bigint into a numeric, hence int().
    return 0 if total is None else int(total)


def budget_today(session: Session, monthly_budget_usd: float, now: datetime) -> BudgetToday:
    today = spend_day(now)
    return BudgetToday(
        month_budget=round(monthly_budget_usd * MICROUSD_PER_USD),
        spent_before_today=spent_between(session, today.replace(day=1), today),
        spent_today=spent_between(session, today, today + ONE_DAY),
        days_left=days_left_in_month(today),
    )


def record_calls(
    session: Session, pack_id: UUID, price_id: str, price: ModelPrice, calls: list[TokenUsage]
) -> None:
    """Add one row per call, priced now. The caller commits."""
    for call in calls:
        session.add(
            ModelCall(
                pack_id=pack_id,
                price_id=price_id,
                input_tokens=call.input_tokens,
                output_tokens=call.output_tokens,
                cost_microusd=call_cost_microusd(price, call.input_tokens, call.output_tokens),
            )
        )
