"""The cost cap's arithmetic: a call's price, the WIB spend day and today's slice (D14)."""

from datetime import UTC, date, datetime

import pytest

from app.spend.budget import BudgetToday, days_left_in_month, spend_day
from app.spend.prices import ModelPrice, UnknownModelPriceError, call_cost_microusd, price_for

NANO = ModelPrice(
    input=0.05, cache_read=0.005, output=0.40, source="test", checked=date(2026, 1, 1)
)


def test_a_call_costs_its_tokens_at_the_price_per_million() -> None:
    # 2,000 input tokens at $0.05/M and 150 output at $0.40/M: $0.0001 + $0.00006.
    assert call_cost_microusd(NANO, 2_000, 150) == 160


def test_a_part_of_a_micro_dollar_is_rounded_up() -> None:
    assert call_cost_microusd(NANO, 1, 0) == 1


def test_every_shipped_model_has_a_price_with_its_source() -> None:
    price = price_for("openai-api/sumopod/gpt-5-nano")
    assert (price.input, price.output) == (0.05, 0.40)
    assert price.source


def test_a_model_with_no_price_is_refused_by_name() -> None:
    with pytest.raises(UnknownModelPriceError, match="MODEL_PRICE_ID 'someone/else'"):
        price_for("someone/else")


def test_spend_counts_towards_the_wib_day() -> None:
    # 17:30 UTC on the 27th is 00:30 WIB on the 28th.
    assert spend_day(datetime(2026, 12, 27, 17, 30, tzinfo=UTC)) == date(2026, 12, 28)


def test_days_left_include_today() -> None:
    assert days_left_in_month(date(2026, 12, 1)) == 31
    assert days_left_in_month(date(2026, 12, 31)) == 1
    assert days_left_in_month(date(2028, 2, 28)) == 2  # A leap year.


def test_todays_slice_is_whats_left_over_the_days_left() -> None:
    today = BudgetToday(
        month_budget=2_000_000, spent_before_today=500_000, spent_today=0, days_left=10
    )
    assert today.slice == 150_000
    assert not today.is_used_up


def test_slice_is_used_up_once_today_spends_it() -> None:
    today = BudgetToday(
        month_budget=2_000_000, spent_before_today=500_000, spent_today=150_000, days_left=10
    )
    assert today.is_used_up


def test_an_overspent_month_leaves_a_slice_of_nothing() -> None:
    today = BudgetToday(
        month_budget=2_000_000, spent_before_today=2_500_000, spent_today=0, days_left=3
    )
    assert today.slice == 0
    assert today.is_used_up
