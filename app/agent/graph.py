"""The agent as a LangGraph graph (D5): read the documents, read their fields, draft.

    read_documents -> read_fields -> draft_payout

Any step can stop the run with a reason (the gateway blocked a document, the model gave
no answer, code refused the draft); the pack then waits for a person, with that reason.
Code chose which documents to read before the graph starts, and code checks whatever the
model hands back, so the graph holds no business rules of its own.
"""

# Two pyright rules are off for this file only, both about LangGraph rather than this code:
# - its signatures leave some generic parameters unfilled (`CachePolicy[Unknown]`,
#   `BaseCheckpointSaver[Unknown]`), so `add_node` and `compile` read as partially unknown;
# - it is a namespace package (no `langgraph/__init__.py`), so pyright doesn't see its
#   `py.typed` and asks for stubs, though it reads the inline types all the same.
# Every type written here is still checked.
# pyright: reportUnknownMemberType=false, reportMissingTypeStubs=false

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent.reader import FieldReader
from app.agent.tools_client import ApTools, ToolRefused
from app.reading.fields import AgentKind, AgentReading
from app.spend.budget import TokenUsage
from app.tools.drafting import DraftView


@dataclass(frozen=True)
class DocumentToRead:
    """One document code couldn't read, which the agent reads."""

    document_id: UUID
    kind: AgentKind
    filename: str


class AgentState(TypedDict):
    """Everything the graph carries from one step to the next."""

    pack_id: UUID
    to_read: list[DocumentToRead]
    texts: dict[AgentKind, str]
    readings: dict[AgentKind, AgentReading]
    calls: list[TokenUsage]  # One per model call so far.
    drafted: DraftView | None  # None until draft_payout answers.
    stopped: str | None  # Why the run stopped early; None while it goes on.


class AgentUpdate(TypedDict, total=False):
    """The keys of `AgentState` one step changes."""

    texts: dict[AgentKind, str]
    readings: dict[AgentKind, AgentReading]
    calls: list[TokenUsage]
    drafted: DraftView
    stopped: str


class AgentSteps:
    """The graph's nodes. Each returns only the keys it changes."""

    def __init__(self, tools: ApTools, reader: FieldReader) -> None:
        self.tools = tools
        self.reader = reader

    async def read_documents(self, state: AgentState) -> AgentUpdate:
        texts: dict[AgentKind, str] = {}
        for document in state["to_read"]:
            try:
                text = await self.tools.read_document(state["pack_id"], document.document_id)
                texts[document.kind] = text
            except ToolRefused as refused:
                return {"stopped": f"Reading {document.filename} was refused: {refused}"}
        return {"texts": texts}

    async def read_fields(self, state: AgentState) -> AgentUpdate:
        readings: dict[AgentKind, AgentReading] = {}
        calls = list(state["calls"])
        for document in state["to_read"]:
            answer = await self.reader.read(document.kind, state["texts"][document.kind])
            calls.append(answer.usage)
            if answer.reading is None:
                stopped = f"The model gave no reading of {document.filename}."
                return {"calls": calls, "stopped": stopped}
            readings[document.kind] = answer.reading
        return {"calls": calls, "readings": readings}

    async def draft_payout(self, state: AgentState) -> AgentUpdate:
        try:
            drafted = await self.tools.draft_payout(state["pack_id"], state["readings"])
        except ToolRefused as refused:
            return {"stopped": f"Drafting was refused: {refused}"}
        return {"drafted": drafted}


def go_on_unless_stopped(next_step: str) -> Callable[[AgentState], str]:
    """A router for the graph: on to `next_step`, or to the end once a step has stopped."""

    def route(state: AgentState) -> str:
        return END if state["stopped"] else next_step

    return route


def build_graph(
    tools: ApTools, reader: FieldReader
) -> CompiledStateGraph[AgentState, None, AgentState, AgentState]:
    steps = AgentSteps(tools, reader)
    graph = StateGraph(AgentState)
    graph.add_node("read_documents", steps.read_documents)
    graph.add_node("read_fields", steps.read_fields)
    graph.add_node("draft_payout", steps.draft_payout)
    graph.add_edge(START, "read_documents")
    graph.add_conditional_edges("read_documents", go_on_unless_stopped("read_fields"))
    graph.add_conditional_edges("read_fields", go_on_unless_stopped("draft_payout"))
    graph.add_edge("draft_payout", END)
    return graph.compile()


async def run_graph(tools: ApTools, reader: FieldReader, start: AgentState) -> AgentState:
    output = await build_graph(tools, reader).ainvoke(start, version="v2")
    return output.value


def first_state(pack_id: UUID, to_read: list[DocumentToRead]) -> AgentState:
    """The state a run starts from: nothing read, no model calls yet."""
    return AgentState(
        pack_id=pack_id,
        to_read=to_read,
        texts={},
        readings={},
        calls=[],
        drafted=None,
        stopped=None,
    )
