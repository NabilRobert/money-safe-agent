"""The webhook token check, which must fail closed."""

from app.providers.webhooks import is_valid_callback_token


def test_unset_callback_token_refuses_every_webhook() -> None:
    assert not is_valid_callback_token("", "")


def test_matching_callback_token_is_accepted() -> None:
    assert is_valid_callback_token("same-token", "same-token")
