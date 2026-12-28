"""The real mcp-security-gateway, pinned, in front of the tools server, for the tests.

The gateway's own dependencies conflict with this app's pins, so it runs as its own
process, installed by uvx from the pinned commit (the same commit compose.yaml builds).
Its config is `ops/gateway/gateway.example.yaml` with only the test's addresses, key hash
and paths filled in, so the tests run the policy that ships. Written as JSON, which the
gateway's YAML loader reads too.

Without uvx or network the gateway can't start and its tests skip, unless
MONEY_SAFE_REQUIRE_GATEWAY is set, as in CI, where a skip would hide a failure.
"""

import hashlib
import json
import os
import shlex
import subprocess
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import httpx
import pytest
import yaml
from pydantic import BaseModel, TypeAdapter

from app.checks.accounts import RULES_FILE
from app.db import get_sessionmaker
from app.tools.http import create_tools_app
from tests.servers import free_port, serve_in_thread

GATEWAY_COMMIT: Final = "642e16fa1c7d6da330aaaa601f5c53ae44eb1115"
GATEWAY_COMMAND: Final = (
    "uvx --from git+https://github.com/NabilRobert/mcp-security-gateway@"
    f"{GATEWAY_COMMIT} mcp-gateway"
)
EXAMPLE_CONFIG: Final = Path(__file__).parents[1] / "ops" / "gateway" / "gateway.example.yaml"
ROUTE: Final = "ap-tools"
CALLER: Final = "drafting-agent"
TEST_TOOLS_KEY: Final = "test-tools-key-not-a-secret"
TEST_AGENT_KEY: Final = "test-agent-key-not-a-secret"
# The first start installs the gateway into uv's cache; later ones take about a second.
START_TIMEOUT_SECONDS: Final = 120.0


class AuditLine(BaseModel):
    """The audit-log fields these tests read; the gateway writes more."""

    kind: str
    decision: str | None = None  # None on lines that decide nothing, e.g. the start line.
    tool: str | None = None  # None on lines that aren't about one tool call.
    suspicious: bool | None = None  # None on lines with no scan.
    matched: list[str] = []


@dataclass(frozen=True)
class RunningGateway:
    """A gateway started for one test: where to call it, with what key, and its log."""

    url: str  # The tools' route, as the agent calls it.
    key: str  # The agent's key to the gateway.
    audit_path: Path

    def audit_lines(self) -> list[AuditLine]:
        """Every line the gateway has written to its audit log so far."""
        lines = self.audit_path.read_text(encoding="utf-8").splitlines()
        return [AuditLine.model_validate_json(line) for line in lines if line.strip()]


ConfigChange = Callable[[dict[str, object]], None]


class ShippedPolicy(BaseModel):
    """The parts of a gateway policy the tests check."""

    on_suspicious: str
    routes: dict[str, dict[str, dict[str, object]]]  # route -> "tools" -> tool -> rules


class ShippedConfig(BaseModel):
    """The shipped gateway config, read only as far as its policies."""

    policies: dict[str, ShippedPolicy]


def example_config() -> dict[str, object]:
    """The gateway config that ships, as loaded from its YAML file."""
    loaded = yaml.safe_load(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    return TypeAdapter(dict[str, object]).validate_python(loaded)


def config_for_test(
    tools_url: str, audit_path: Path, change: ConfigChange | None
) -> dict[str, object]:
    """The shipped config with this test's addresses, key hash and audit path filled in."""
    config = example_config()
    config["upstreams"] = {
        ROUTE: {"transport": "http", "url": f"{tools_url}/mcp", "auth_env": "MONEY_SAFE_TOOLS_KEY"}
    }
    agent_hash = hashlib.sha256(TEST_AGENT_KEY.encode()).hexdigest()
    config["callers"] = {CALLER: {"key_sha256": agent_hash, "policy": "drafting"}}
    config["detector"] = {"rules": True, "extra_rules": str(RULES_FILE), "model": None}
    config["audit"] = {"path": str(audit_path), "fsync": False}
    del config["allowed_hosts"]  # The gateway's default: loopback only.
    if change is not None:
        change(config)
    return config


def wait_until_healthy(process: subprocess.Popen[bytes], port: int) -> None:
    """Return once the gateway answers /healthz; fail or skip the test if it never does."""
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        try:
            if httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1).status_code == 200:
                return
        except httpx.TransportError:
            time.sleep(0.2)
    message = f"The gateway didn't start (exit code {process.poll()})."
    if os.environ.get("MONEY_SAFE_REQUIRE_GATEWAY"):
        pytest.fail(message)
    pytest.skip(f"{message} Set MONEY_SAFE_GATEWAY_COMMAND, or check uvx and the network.")


@contextmanager
def running_gateway(folder: Path, change: ConfigChange | None = None) -> Generator[RunningGateway]:
    """The tools server on a thread and the gateway in front of it, both on loopback."""
    tools = create_tools_app(get_sessionmaker(), TEST_TOOLS_KEY, ["127.0.0.1:*"])
    with serve_in_thread(tools) as tools_url:
        audit_path = folder / "audit.jsonl"
        config_path = folder / "gateway.json"
        config_path.write_text(json.dumps(config_for_test(tools_url, audit_path, change)))
        port = free_port()
        command = shlex.split(os.environ.get("MONEY_SAFE_GATEWAY_COMMAND", GATEWAY_COMMAND))
        environment = os.environ | {"MONEY_SAFE_TOOLS_KEY": TEST_TOOLS_KEY}
        arguments = ["serve", "--config", str(config_path), "--port", str(port)]
        # The command is this module's constant, or one the person running the tests set.
        gateway = [*command, *arguments]
        with subprocess.Popen(gateway, env=environment) as process:  # noqa: S603
            try:
                wait_until_healthy(process, port)
                yield RunningGateway(
                    url=f"http://127.0.0.1:{port}/mcp/{ROUTE}/",
                    key=TEST_AGENT_KEY,
                    audit_path=audit_path,
                )
            finally:
                process.terminate()
                process.wait(timeout=10)
