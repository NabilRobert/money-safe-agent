"""One reconciliation run: the provider's report for a period checked against the books.

1. List the transactions the provider created in the period
   (`XenditClient.list_transactions`). Money in, such as a top-up, isn't a payout and is
   left out; any other money out is compared.
2. Read the attempts those transactions name, the attempts sent in the period that
   the books show as paid, and the attempts of recently retried payouts (`books.py`).
3. Look up each such paid attempt that the report doesn't list. It may sit in the next
   day's report: a payout sent at 23:59:59 WIB is created at the provider after
   midnight. If the provider has no record of it at all, it is missing. Look up each
   retried payout's other attempts too: one paid on an earlier day is a second payment
   that this period's report alone can't show (D38).
4. Compare the two sides (`matching.py`).
5. Book each fee the provider charged, total both sides for the balance check, and
   write the run and its mismatches, all in one transaction.

A run that fails before step 5 commits writes nothing, so it can just be run again. A
fee already booked is never booked twice, so a second run of the same period is safe.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from app.checks.flags import rupiah
from app.ledger.posting import post_fee_entry
from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import Transaction
from app.reconcile.books import (
    attempts_named,
    attempts_of_retried_payouts,
    attempts_paid_in,
    books_money_out,
)
from app.reconcile.findings import AttemptBooks, Finding
from app.reconcile.matching import Comparison, FeeTariff, compare, provider_money_out
from app.reconcile.period import ReportPeriod
from app.reconcile.tables import ReconciliationMismatch, ReconciliationRun
from app.settings import Settings


@dataclass(frozen=True)
class RunResult:
    """What one run found and booked, as stored in its run row."""

    run_id: int
    provider_transactions: int
    provider_money_out: int  # Whole rupiah.
    books_money_out: int
    fees_booked: int
    findings: list[Finding]


def tariff_from(settings: Settings) -> FeeTariff:
    """The fee tariff the settings agree with the provider."""
    return FeeTariff(
        payout_fee=settings.provider_payout_fee, vat_percent=settings.provider_fee_vat_percent
    )


@dataclass(frozen=True)
class BooksRead:
    """What the books, and the lookups they lead to, add to the period's report."""

    named: dict[str, AttemptBooks]  # The attempts the report names.
    unreported: list[AttemptBooks]  # Paid in the period, unknown to the provider.
    retried: dict[str, AttemptBooks]  # Retried payouts' attempts outside the report.
    earlier_payments: list[Transaction]  # The provider's transactions for those.


def reconcile_period(
    sessions: sessionmaker[Session],
    client: XenditClient,
    period: ReportPeriod,
    tariff: FeeTariff,
) -> RunResult:
    """Check the period and record what was found. Calls the provider, then commits once."""
    report = client.list_transactions(period.starts_at, period.ends_before)
    money_out = [transaction for transaction in report if transaction.cashflow == "MONEY_OUT"]
    books = read_books(sessions, client, period, money_out)
    comparison = compare(
        money_out,
        books.named | books.retried,
        books.unreported,
        tariff,
        books.earlier_payments,
    )
    with sessions.begin() as session:
        fees_booked = book_fees(session, comparison)
        run = ReconciliationRun(
            period_starts_at=period.starts_at,
            period_ends_before=period.ends_before,
            provider_transactions=len(report),
            provider_money_out=provider_money_out(money_out),
            # After the fees above, which this transaction can already see.
            books_money_out=books_money_out(session, books.named.values()),
            fees_booked=fees_booked,
        )
        session.add(run)
        session.flush()  # Gives the run its id, for the mismatch rows.
        session.add_all(mismatch_row(run.id, found) for found in comparison.findings)
        return RunResult(
            run_id=run.id,
            provider_transactions=run.provider_transactions,
            provider_money_out=run.provider_money_out,
            books_money_out=run.books_money_out,
            fees_booked=fees_booked,
            findings=comparison.findings,
        )


def read_books(
    sessions: sessionmaker[Session],
    client: XenditClient,
    period: ReportPeriod,
    money_out: list[Transaction],
) -> BooksRead:
    """Steps 2 and 3: read the books, then look up what the report doesn't list."""
    reported = {transaction.reference_id for transaction in money_out}
    with sessions() as session:
        named = attempts_named(session, reported)
        paid_in_period = attempts_paid_in(session, period)
        of_retried = attempts_of_retried_payouts(session, period)
    # One provider call per attempt, outside the database session.
    unreported: list[AttemptBooks] = []
    for books in paid_in_period:
        if books.reference_id in reported:
            continue
        if client.find_transaction(books.reference_id) is None:
            unreported.append(books)
    retried = {a.reference_id: a for a in of_retried if a.reference_id not in reported}
    found = [client.find_transaction(reference_id) for reference_id in retried]
    earlier_payments = [transaction for transaction in found if transaction is not None]
    return BooksRead(named, unreported, retried, earlier_payments)


def book_fees(session: Session, comparison: Comparison) -> int:
    """Post each charged fee not yet in the books. Returns how many were posted."""
    posted = 0
    for fee in comparison.fees_to_book:
        if post_fee_entry(session, fee.payout_id, fee.attempt_number, fee.fee, fee.vat):
            posted += 1
    return posted


def mismatch_row(run_id: int, found: Finding) -> ReconciliationMismatch:
    return ReconciliationMismatch(
        run_id=run_id,
        kind=found.kind,
        reference_id=found.reference_id,
        payout_id=found.payout_id,
        provider_transaction_id=found.provider_transaction_id,
        detail=found.detail,
        overpaid=found.overpaid,
    )


def describe_run(result: RunResult) -> list[str]:
    """The run as lines of text, for the `reconcile` command."""
    difference = result.provider_money_out - result.books_money_out
    lines = [
        f"Run {result.run_id}: {result.provider_transactions} provider transactions, "
        f"{result.fees_booked} fees booked.",
        f"Balance check: the provider took {rupiah(result.provider_money_out)}; "
        f"the books show {rupiah(result.books_money_out)}; difference {rupiah(difference)}.",
    ]
    if not result.findings:
        lines.append("No mismatches.")
    lines.extend(f"{found.kind} {found.reference_id}: {found.detail}" for found in result.findings)
    return lines
