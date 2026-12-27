"""A request the business rules refuse, raised by the service modules.

It carries the HTTP status and the problem text, so a route turns it into
`application/problem+json` as it is, and a test can check the rule without HTTP.
Not a frozen dataclass: Python sets `__traceback__` on an exception as it propagates.
"""


class Refusal(Exception):
    """What was refused (title) and what to do instead (detail), with its HTTP status."""

    def __init__(self, status: int, title: str, detail: str) -> None:
        super().__init__(f"{status} {title}: {detail}")
        self.status = status
        self.title = title
        self.detail = detail
