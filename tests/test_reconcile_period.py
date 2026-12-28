"""The WIB day a reconciliation checks, as the UTC times the provider reports in."""

from datetime import UTC, date, datetime

from app.reconcile.period import day_before_in_wib, wib_day


def test_wib_day_starts_at_five_pm_utc_the_day_before() -> None:
    period = wib_day(date(2026, 12, 28))
    assert period.starts_at == datetime(2026, 12, 27, 17, 0, tzinfo=UTC)
    assert period.ends_before == datetime(2026, 12, 28, 17, 0, tzinfo=UTC)


def test_payout_created_late_on_the_utc_day_before_belongs_to_the_wib_day() -> None:
    six_am_wib = datetime(2026, 12, 27, 23, 0, tzinfo=UTC)
    assert wib_day(date(2026, 12, 28)).includes(six_am_wib)
    assert not wib_day(date(2026, 12, 27)).includes(six_am_wib)


def test_run_just_after_midnight_wib_checks_the_day_before() -> None:
    half_past_midnight_wib = datetime(2026, 12, 28, 17, 30, tzinfo=UTC)
    assert day_before_in_wib(half_past_midnight_wib) == date(2026, 12, 28)
