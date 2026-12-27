"""A request the business rules refuse, raised by the service modules.

It carries the HTTP status and the problem text, so a route turns it into
`application/problem+json` as it is, and a test can check the rule without HTTP.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Refusal(Exception):
    """What was refused (title) and what to do instead (detail), with its HTTP status."""

    status: int
    title: str
    detail: str
