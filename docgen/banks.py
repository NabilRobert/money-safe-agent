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
    name: str
    code: str
    bic: str
    account_lengths: tuple[int, ...]


BANKS = [
    Bank("BCA", "014", "CENAIDJA", (10,)),
    Bank("BRI", "002", "BRINIDJA", (15,)),
    Bank("Bank Mandiri", "008", "BMRIIDJA", (13,)),
    Bank("BNI", "009", "BNINIDJA", (10,)),
    Bank("Bank Permata", "013", "BBBAIDJA", (10,)),
]
