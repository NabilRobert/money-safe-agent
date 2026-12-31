"""Configuration read from the environment (or `.env`), checked once at start-up.

Every process (API, worker, CLI, migrations) reads the same settings, so one `.env`
configures the whole stack. `.env.example` lists every name with a placeholder.
"""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Xendit starts a test-mode secret key like this and a live one "xnd_production_". Only
# the test prefix starts the app, so a key of any other shape is refused too (D36).
TEST_KEY_PREFIX = "xnd_development_"

# The first poll waits 10 seconds; each wait doubles up to 15 minutes. Webhooks usually
# end the wait long before that.
DEFAULT_POLL_INTERVAL_SECONDS = 10.0
DEFAULT_MAX_POLL_INTERVAL_SECONDS = 900.0
# An RTGS payout sent after the 14:00 WIB cut-off before a long weekend and a holiday
# waits about four days (02, §4). Past that, a person checks it (manual_review).
DEFAULT_MAX_WAIT_SECONDS = 4 * 24 * 3600.0
# Xendit's advice for TEMPORARY_TRANSFER_ERROR is to retry in 1-3 hours (02, §5).
DEFAULT_RETRY_DELAY_SECONDS = 3600.0
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_PROVIDER_TIMEOUT_SECONDS = 30.0
# Xendit test mode charged Rp2.500 per settled payout, plus 11% VAT (D33).
DEFAULT_PROVIDER_PAYOUT_FEE = 2_500
DEFAULT_PROVIDER_FEE_VAT_PERCENT = 11


class Settings(BaseSettings):
    # hide_input_in_errors: a refused or malformed value is a secret as often as not (a live
    # key, a database URL with its password), and the error is printed at start-up.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    # The application tables (ledger, payouts). A SQLAlchemy URL: postgresql+psycopg://...
    database_url: str
    # Where DBOS keeps its workflow checkpoints. Empty means the same database as the app,
    # in DBOS's own `dbos` schema.
    dbos_system_database_url: str = ""
    # The payout provider: the fake bank, or Xendit in test mode (slice 6).
    provider_base_url: str = "http://fakebank:8100"
    provider_secret_key: str = Field(min_length=1)
    # The webhook's x-callback-token, from the provider's dashboard. Empty refuses every
    # webhook, so a missing setting never leaves the endpoint open.
    provider_callback_token: str = ""
    provider_timeout_seconds: float = Field(default=DEFAULT_PROVIDER_TIMEOUT_SECONDS, gt=0)
    payout_poll_interval_seconds: float = Field(default=DEFAULT_POLL_INTERVAL_SECONDS, gt=0)
    payout_max_poll_interval_seconds: float = Field(default=DEFAULT_MAX_POLL_INTERVAL_SECONDS, gt=0)
    payout_max_wait_seconds: float = Field(default=DEFAULT_MAX_WAIT_SECONDS, gt=0)
    payout_retry_delay_seconds: float = Field(default=DEFAULT_RETRY_DELAY_SECONDS, ge=0)
    payout_max_attempts: int = Field(default=DEFAULT_MAX_ATTEMPTS, ge=1)
    # The fee agreed with the provider per payout, before VAT, and the VAT rate on it. The
    # nightly reconciliation reports any fee charged that differs (D33).
    provider_payout_fee: int = Field(default=DEFAULT_PROVIDER_PAYOUT_FEE, ge=0)
    provider_fee_vat_percent: int = Field(default=DEFAULT_PROVIDER_FEE_VAT_PERCENT, ge=0, le=100)
    # DBOS resumes an unfinished workflow only under the version that started it. Pinned
    # here instead of DBOS's default (a hash of the code), so a deploy that doesn't change
    # the workflows' steps still resumes them. Bump it only when the steps change, after
    # draining (docs/deploy.md).
    workflow_version: str = Field(default="1", min_length=1)
    # The agent tools server's key, held by the gateway alone (its upstream `auth_env`).
    # Empty refuses to start the tools server.
    tools_key: str = ""
    # The Host headers the tools server answers; in Docker, the gateway calls it by name.
    tools_allowed_hosts: list[str] = Field(default=["127.0.0.1:*", "localhost:*"])
    # The gateway route the agent calls, and the agent's own key to it. Empty turns the
    # agent off: a pack code can't read waits in `needs_agent` for a person.
    gateway_url: str = ""
    gateway_key: str = ""
    # The model, through any OpenAI-compatible endpoint (D5). Each paid run is approved
    # first (D18); CI and the tests use a scripted reader and never call a model.
    model_base_url: str = ""
    model_api_key: str = ""
    model_id: str = "gpt-5-nano"
    # The model's entry in app/spend/prices.yaml, provider included, which prices each
    # call for the cost cap (D14). A model with no entry gets no call.
    model_price_id: str = "openai-api/sumopod/gpt-5-nano"
    # The cost cap: this much a month in US dollars, spent as a daily slice (D14). The
    # project's whole live budget is $2 (D18).
    model_monthly_budget_usd: float = Field(default=2.0, ge=0)
    # Where spans go, over OTLP/HTTP: agent-observability's Jaeger takes them at
    # http://127.0.0.1:4318/v1/traces. Empty turns tracing off (app/tracing.py).
    otel_exporter_otlp_traces_endpoint: str = ""

    @field_validator("provider_secret_key")
    @classmethod
    def require_test_key(cls, key: str) -> str:
        if not key.startswith(TEST_KEY_PREFIX):
            raise ValueError(
                f"PROVIDER_SECRET_KEY must start with {TEST_KEY_PREFIX}: this project runs on "
                "test-mode money only. Put a Xendit Development key in .env, or for the fake "
                "bank any value with that start."
            )
        return key

    @property
    def agent_enabled(self) -> bool:
        return bool(self.gateway_url and self.gateway_key and self.model_api_key)

    @property
    def dbos_database_url(self) -> str:
        """DBOS takes a plain postgresql:// URL, without SQLAlchemy's driver suffix."""
        url = self.dbos_system_database_url or self.database_url
        return url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    # pyright can't see that BaseSettings fills required fields from the environment.
    return Settings()  # pyright: ignore[reportCallIssue]
