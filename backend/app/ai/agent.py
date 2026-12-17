"""Conversational agent: plans with the LLM, acts with real tools."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.app.ai.llm import LLMProvider, OfflineRuleProvider, get_llm_provider
from backend.app.ai.prompts import build_system_prompt
from backend.app.ai.tools import ToolContext, ToolRegistry
from backend.app.config import Settings
from backend.app.exceptions import LLMUnavailableError

logger = logging.getLogger(__name__)


@dataclass
class ToolTraceEntry:
    name: str
    arguments: Dict[str, Any]
    ok: bool
    summary: str


@dataclass
class AgentRunResult:
    content: str
    provider_name: str
    tool_trace: List[ToolTraceEntry] = field(default_factory=list)


class HospitalAgent:
    """Runs one conversational turn: LLM <-> tool loop with hard safety rules."""

    def __init__(
        self,
        settings: Settings,
        tool_registry: ToolRegistry,
        provider: Optional[LLMProvider] = None,
    ):
        self.settings = settings
        self.tools = tool_registry
        self.provider = provider or get_llm_provider(settings)

    # ------------------------------------------------------------------ #
    def run(
        self,
        user_message: str,
        history: List[Dict[str, str]],
        ctx: ToolContext,
    ) -> AgentRunResult:
        system_prompt = self._build_system_prompt(ctx)
        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        # Trim history to the most recent exchanges to bound token usage.
        for msg in history[-12:]:
            if msg.get("role") in ("user", "assistant") and msg.get("content"):
                messages.append({"role": msg["role"], "content": msg["content"]})
        messages.append({"role": "user", "content": user_message})

        openai_tools = self.tools.openai_tools()
        trace: List[ToolTraceEntry] = []
        provider_used = self.provider.name
        reply: Optional[str] = None

        for step in range(self.settings.agent_max_steps):
            try:
                result = self.provider.complete(messages, openai_tools)
            except LLMUnavailableError as exc:
                if isinstance(self.provider, OfflineRuleProvider):
                    raise
                logger.warning(
                    "LLM provider '%s' failed (%s); falling back to offline provider",
                    self.provider.name,
                    exc.message,
                )
                self.provider = OfflineRuleProvider()
                provider_used = self.provider.name
                result = self.provider.complete(messages, openai_tools)

            if not result.tool_calls:
                reply = (result.content or "").strip()
                break

            # Record the assistant turn (required shape for tool results).
            messages.append(
                {
                    "role": "assistant",
                    "content": result.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments),
                            },
                        }
                        for tc in result.tool_calls
                    ],
                }
            )

            for tc in result.tool_calls:
                raw = self.tools.execute_json(tc.name, tc.arguments, ctx)
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError:  # pragma: no cover
                    parsed = {}
                ok = parsed.get("ok") is True
                summary = _summarise(tc.name, parsed)
                trace.append(
                    ToolTraceEntry(
                        name=tc.name,
                        arguments=tc.arguments,
                        ok=ok,
                        summary=summary,
                    )
                )
                logger.info("Tool %s -> %s", tc.name, "ok" if ok else "error")
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": raw,
                    }
                )
        else:
            # Step budget exhausted — ask for a direct answer without tools.
            messages.append(
                {
                    "role": "user",
                    "content": "Please answer now using only the information from "
                    "the tool results above. Do not call more tools.",
                }
            )
            try:
                result = self.provider.complete(messages, [])
                reply = (result.content or "").strip()
            except LLMUnavailableError:
                reply = ""

        if not reply:
            reply = (
                "I'm sorry — I couldn't complete that request. "
                "Please try again or rephrase your question."
            )
        return AgentRunResult(content=reply, provider_name=provider_used, tool_trace=trace)

    # ------------------------------------------------------------------ #
    def _build_system_prompt(self, ctx: ToolContext) -> str:
        prompt = build_system_prompt(self.settings.hospital_name)
        if ctx.has_user:
            prompt += (
                "\n## Current user context\n"
                f"- logged_in: true\n- user_id: {ctx.user_id}\n- role: {ctx.user_role}\n"
                "You may book/reschedule/cancel appointments for this user."
            )
        else:
            prompt += (
                "\n## Current user context\n- logged_in: false\n"
                "Tools that require a user (book/reschedule/cancel/list) will fail "
                "with auth_required — ask the visitor to log in via the sidebar."
            )
        prompt += (
            "\n\nAll times are UTC (24h HH:MM) and dates are YYYY-MM-DD."
        )
        return prompt


def _summarise(name: str, parsed: Dict[str, Any]) -> str:
    """Short human-readable trace line for the UI."""
    if not parsed.get("ok"):
        err = (parsed.get("error") or {}).get("message", "failed")
        return f"{name} failed: {err}"
    if name == "list_departments":
        return f"{len(parsed.get('departments', []))} departments"
    if name == "search_doctors":
        return f"{len(parsed.get('doctors', []))} doctors found"
    if name == "check_availability":
        total = sum(r.get("available_count", 0) for r in parsed.get("results", []))
        return f"{total} open slot(s) on {parsed.get('date')}"
    if name == "book_appointment":
        appt = parsed.get("appointment", {})
        return f"booked {appt.get('booking_id')}"
    if name == "list_appointments":
        return f"{len(parsed.get('appointments', []))} appointment(s)"
    if name in ("reschedule_appointment", "cancel_appointment"):
        appt = parsed.get("appointment", {})
        return f"{name.replace('_appointment', '')} {appt.get('booking_id')}"
    if name == "search_hospital_info":
        return f"{len(parsed.get('hits', []))} knowledge hit(s)"
    return f"{name} ok"
