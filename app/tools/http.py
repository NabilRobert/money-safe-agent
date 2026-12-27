"""The tools server over Streamable HTTP at /mcp, with /healthz, for the gateway to call.

Only the gateway holds `TOOLS_KEY` (its upstream `auth_env`); the agent has its own key to
the gateway and never sees this one. So a call that skips the gateway, and with it the
allow-list, the injection scan and the audit log, is refused here. In Docker the server
also has no published port and shares a network only with the gateway (`compose.yaml`).
"""

import hmac

from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.orm import Session, sessionmaker
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.tools.server import build_server

MCP_PATH = "/mcp"
HEALTH_PATH = "/healthz"


class GatewayKeyRequired:
    """Plain ASGI, not BaseHTTPMiddleware, which would buffer the MCP event streams."""

    def __init__(self, app: ASGIApp, key: str) -> None:
        self.app = app
        self.expected = f"Bearer {key}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == HEALTH_PATH:
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(b"authorization", b"")
        if hmac.compare_digest(given, self.expected):
            await self.app(scope, receive, send)
            return
        refused = JSONResponse({"detail": "This server answers only the gateway."}, 401)
        await refused(scope, receive, send)


def create_tools_app(
    sessions: sessionmaker[Session], key: str, allowed_hosts: list[str]
) -> Starlette:
    if not key:
        raise ValueError("TOOLS_KEY is not set: make one with `openssl rand -hex 32`.")
    # The SDK's DNS-rebinding check; in Docker the gateway calls this server by its
    # service name, so that name must be listed (TOOLS_ALLOWED_HOSTS).
    security = TransportSecuritySettings(allowed_hosts=allowed_hosts)
    app = build_server(sessions).streamable_http_app(
        streamable_http_path=MCP_PATH, transport_security=security
    )

    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    app.add_route(HEALTH_PATH, healthz, methods=["GET"])
    app.add_middleware(GatewayKeyRequired, key=key)
    return app
