"""Start-up checks on the configuration."""

import pytest
from pydantic import ValidationError

from app.settings import Settings


def test_live_provider_key_is_refused_at_start() -> None:
    with pytest.raises(ValidationError, match="live Xendit key"):
        Settings(database_url="postgresql+psycopg://unused", provider_secret_key="xnd_production_x")


def test_a_refused_key_is_not_printed_in_the_error() -> None:
    live_key = "xnd_production_not_a_real_key"
    with pytest.raises(ValidationError) as refusal:
        Settings(database_url="postgresql+psycopg://unused", provider_secret_key=live_key)
    assert live_key not in str(refusal.value)


def test_dbos_gets_the_app_database_without_the_driver_suffix() -> None:
    settings = Settings(
        database_url="postgresql+psycopg://user@db:5432/money", provider_secret_key="test"
    )
    assert settings.dbos_database_url == "postgresql://user@db:5432/money"
