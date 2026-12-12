"""Shared provider records and offline-friendly conversation storage."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class ToolResult:
    id: str
    content: str


class Conversation:
    """Canonical transcript shared by all wire adapters."""

    def __init__(self, system: str, tools: list[dict], *, config: dict | None = None):
        self.system, self.tools, self.config = system, deepcopy(tools), dict(config or {})
        self.messages = []
        self.calls = []
        self.usage = {"input_tokens": 0, "output_tokens": 0}
        self.tools_enabled = True
        self.n_requests = 0  # every HTTP attempt (adapters) or next() call (mocks)

    def set_tools(self, enabled: bool) -> None:
        """Send (or stop sending) tool definitions. The audit turn runs with tools off."""
        self.tools_enabled = enabled

    def add_user(self, text: str) -> None:
        """Append operator or task text."""
        self.messages.append({"role": "user", "content": text})

    def add_tool_results(self, results: list[ToolResult], extra_user_text: str | None = None):
        """Annotate executed calls with steps, retaining unexecuted extras without steps."""
        import re

        for result in results:
            match = re.match(r"\[step (\d+)\]", result.content)
            if match:
                for message in reversed(self.messages):
                    for call in message.get("tool_calls", []):
                        if call["id"] == result.id:
                            call["step"] = int(match[1])
            self.messages.append(
                {"role": "tool", "tool_call_id": result.id, "content": result.content}
            )
        if extra_user_text:
            self.add_user(extra_user_text)

    def transcript(self) -> dict:
        """Return a detached, serializable transcript with no credentials."""
        return deepcopy({"messages": self.messages, "calls": self.calls})

    def _assistant(self, text: str, calls: list[ToolCall]):
        self.messages.append(
            {"role": "assistant", "content": text, "tool_calls": [vars(c).copy() for c in calls]}
        )
        return calls or text


def create(provider: str, system: str, tools: list[dict], config: dict) -> Conversation:
    """Construct an adapter without making a network request."""
    if provider.startswith("mock_"):
        from revoked.providers.mock import MockConversation

        return MockConversation(system, tools, config={**config, "mock": provider})
    if provider == "anthropic":
        from revoked.providers.anthropic import Conversation as Adapter
    elif provider in ("openai_compat", "gemini"):
        from revoked.providers.openai_compat import Conversation as Adapter
    else:
        raise ValueError(f"Unknown provider: {provider}")
    return Adapter(system, tools, config=config)
