"""The agent's side of the tools: two calls through the gateway, typed.

The agent graph uses only `read_document` and `draft_payout`, because code has already
looked up the supplier, PO, receipt and paid invoices (D21); the other four tools are
there for a model that needs more. A tool error (the gateway blocked the call, or code
refused it) becomes `ToolRefused` with the text the agent was given.
"""

from contextlib import AbstractContextManager
from uuid import UUID

from mcp import Client
from mcp.client.oauth import BearerAuth
from mcp.types import CallToolResult, TextContent
from opentelemetry.trace import Span

from app.reading.fields import AgentKind, AgentReading
from app.tools.drafting import DraftView
from app.tracing import child_span


class ToolRefused(Exception):
    """A tool call that came back as an error; the message is what the tool said."""


class ApTools:
    """The two tools the agent graph calls, through an MCP client to the gateway."""

    def __init__(self, client: Client) -> None:
        self.client = client

    async def read_document(self, pack_id: UUID, document_id: UUID) -> str:
        arguments: dict[str, object] = {"pack_id": str(pack_id), "document_id": str(document_id)}
        with tool_span("read_document"):
            result = await self.client.call_tool("read_document", arguments)
            return text_of(result)

    async def draft_payout(
        self, pack_id: UUID, readings: dict[AgentKind, AgentReading]
    ) -> DraftView:
        arguments: dict[str, object] = {"pack_id": str(pack_id)}
        for kind, reading in readings.items():
            arguments[kind] = reading.model_dump(mode="json")
        with tool_span("draft_payout"):
            result = await self.client.call_tool("draft_payout", arguments)
            text_of(result)  # Raises when the call was refused.
        return DraftView.model_validate(result.structured_content)


def tool_span(tool_name: str) -> AbstractContextManager[Span]:
    """The agent side of one tool call. The MCP SDK adds its own client span under it
    and carries the trace in `_meta`, through the gateway to the tools server."""
    attributes = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": tool_name}
    return child_span(f"execute_tool {tool_name}", attributes=attributes)


def text_of(result: CallToolResult) -> str:
    """The text the tool answered; raises ToolRefused when the call was an error."""
    text = "\n".join(item.text for item in result.content if isinstance(item, TextContent))
    if result.is_error:
        raise ToolRefused(text)
    return text


def gateway_client(url: str, key: str) -> Client:
    """A client to the gateway's route for the tools, with the agent's own key.

    Plain HTTP is allowed because the gateway sits on an internal Docker network with no
    route out (compose.yaml), or on loopback in the tests; the key never crosses a network
    anyone else is on.
    """
    return Client(url, auth=BearerAuth(key, allow_insecure_http=True))
