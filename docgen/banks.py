"""The banks a fictional supplier banks with: code, BIC and valid account-number lengths.

Only banks whose account lengths Xendit publishes are listed, so every generated account
number has a length a real payout would accept (checked 2026-12-26, 08-decisions D27):
- sandi bank and BIC: BCA's bank-code list (31 Mar 2026), whose BICs match Bank
  Indonesia's BI-FAST participant list;
- lengths: Xendit's Indonesia payout coverage page. Where it gives a range, one length
  inside it is used, the common one for a personal or business account.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Bank:
    """A bank a supplier may hold its account at, with the account lengths it uses."""

    name: str
    code: str
    bic: str
    account_lengths: tuple[int, ...]


BANKS = [
    Bank(name="BCA", code="014", bic="CENAIDJA", account_lengths=(10,)),
    Bank(name="BRI", code="002", bic="BRINIDJA", account_lengths=(15,)),
    Bank(name="Bank Mandiri", code="008", bic="BMRIIDJA", account_lengths=(13,)),
    Bank(name="BNI", code="009", bic="BNINIDJA", account_lengths=(10,)),
    Bank(name="Bank Permata", code="013", bic="BBBAIDJA", account_lengths=(10,)),
]
