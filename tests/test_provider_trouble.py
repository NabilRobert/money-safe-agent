"""Which provider errors a payout waits out, and which send it to manual_review (D34)."""

import httpx
import pytest

from app.payouts.provider_trouble import trouble_of

REQUEST = httpx.Request("POST", "http://provider.invalid/v3/payouts")


def status_error(code: int) -> httpx.HTTPStatusError:
    return httpx.HTTPStatusError(
        str(code), request=REQUEST, response=httpx.Response(code, request=REQUEST)
    )


@pytest.mark.parametrize("code", [429, 500, 502, 503])
def test_a_busy_or_failing_provider_is_waited_out(code: int) -> None:
    trouble = trouble_of(status_error(code))
    assert trouble.is_transient
    assert trouble.reason == f"the provider answered HTTP {code}"


@pytest.mark.parametrize("code", [400, 401, 404, 409])
def test_a_refusal_is_not_waited_out(code: int) -> None:
    assert not trouble_of(status_error(code)).is_transient


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("refused", request=REQUEST), httpx.ReadTimeout("slow")]
)
def test_no_answer_at_all_is_waited_out(error: httpx.HTTPError) -> None:
    trouble = trouble_of(error)
    assert trouble.is_transient
    assert "provider.invalid" not in trouble.reason  # No URL in what is stored.
