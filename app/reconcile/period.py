"""The period a reconciliation checks: one WIB day, as the UTC times the provider uses.

The books close by the Jakarta calendar, while Xendit's report and its `created` filter
are in UTC (02, §5). A WIB day starts at 17:00 UTC the day before, so a payout sent at
06:00 WIB on the 28th is created at 23:00 UTC on the 27th, and belongs to the 28th.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

# Indonesia has no daylight saving time, so this is always UTC+7.
JAKARTA = ZoneInfo("Asia/Jakarta")
ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class ReportPeriod:
    """The span a report covers: from `starts_at` up to, but not including, `ends_before`."""

    starts_at: datetime  # Included.
    ends_before: datetime  # Not included.

    def includes(self, moment: datetime) -> bool:
        return self.starts_at <= moment < self.ends_before


def wib_day(day: date) -> ReportPeriod:
    """Midnight to midnight in Jakarta on `day`."""
    starts_at = datetime.combine(day, time(0), tzinfo=JAKARTA)
    return ReportPeriod(starts_at=starts_at, ends_before=starts_at + ONE_DAY)


def day_before_in_wib(moment: datetime) -> date:
    """The WIB date of the day before `moment`: what a run just after midnight checks."""
    return moment.astimezone(JAKARTA).date() - ONE_DAY
