"""The same Pahunch agent expressed as a Google ADK agent.

Why two entry points (decision recorded in docs/ARCHITECTURE.md):
* The realtime driver loop (app/agent/gateway.py) talks to the Gemini Live API directly with the GenAI SDK.
  It needs per-call control ADK's live runner doesn't give us cleanly: the confidence gate and read-back
  check run before anything executes, BLOCKING/NON_BLOCKING per tool, cancellation that never kills a
  half-finished money write, resumption handles, and an honest latency clock.
* This ADK agent reuses the exact same tool layer (no second implementation) so the agent can also run
  under ADK tooling – `adk web`, Agent Engine, Gemini Enterprise – for text/back-office use.

Every tool here is a thin BaseTool that forwards to app.agent.tools.execute(), so rules, logging and audit
are identical whichever runtime calls them.
"""

from __future__ import annotations

import uuid
from typing import Any

from google.adk.agents import Agent
from google.adk.tools.base_tool import BaseTool
from google.genai import types

from app.agent import tools
from app.agent.prompts import RouteStop, system_instruction
from app.config import get_settings


class PahunchTool(BaseTool):
    def __init__(self, spec: tools.ToolSpec, ctx: tools.ToolContext) -> None:
        super().__init__(name=spec.name, description=spec.description,
                         behavior=types.Behavior.BLOCKING if spec.consequential else types.Behavior.NON_BLOCKING)
        self.spec = spec
        self.ctx = ctx

    def _get_declaration(self) -> types.FunctionDeclaration:
        return self.spec.declaration()

    async def run_async(self, *, args: dict[str, Any], tool_context: Any) -> dict[str, Any]:
        return await tools.execute(self.ctx, self.spec.name, args)


def build_agent(*, driver_id: uuid.UUID, driver_name: str, language: str, stops: list[RouteStop],
                session_id: uuid.UUID | None = None, model: str | None = None) -> Agent:
    ctx = tools.ToolContext(driver_id=driver_id, session_id=session_id, language=language)
    return Agent(
        name="pahunch_delivery_agent",
        model=model or get_settings().reasoning_model,
        description="Closes last-mile deliveries by voice for Indian distributors (Hinglish, Hindi, English, Marathi, Gujarati).",
        instruction=system_instruction(driver_name=driver_name, language=language, stops=stops),
        tools=[PahunchTool(spec, ctx) for spec in tools.TOOLS],
    )
