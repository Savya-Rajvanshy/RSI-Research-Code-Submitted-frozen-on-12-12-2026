"""OpenAI Chat Completions adapter; Gemini free-tier endpoint is the default."""

from __future__ import annotations

import json
from copy import deepcopy

from revoked.providers import ToolCall
from revoked.providers._http import HTTPConversation


class Conversation(HTTPConversation):
    """Translate canonical messages, preserving the full assistant wire response."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.wire_calls = {}

    def next(self) -> list[ToolCall] | str:
        """Request one turn, with recorded optional-parameter fallbacks."""
        base = self.config.get(
            "base_url", "https://generativelanguage.googleapis.com/v1beta/openai/"
        )
        default_env = (
            "GEMINI_API_KEY" if "generativelanguage.googleapis.com" in base else "OPENAI_API_KEY"
        )
        key = self._key(default_env)
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        messages = [{"role": "system", "content": self.system}]
        # Replay wire messages to preserve provider-specific tool-call fields.
        for message in self.messages:
            item = {k: v for k, v in message.items() if k != "tool_calls"}
            if message.get("tool_calls"):
                item["tool_calls"] = [
                    deepcopy(self.wire_calls.get(c["id"]))
                    or {
                        "id": c["id"],
                        "type": "function",
                        "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])},
                    }
                    for c in message["tool_calls"]
                ]
            messages.append(item)
        payload = {
            "model": self.config["model"],
            "messages": messages,
            "tools": [{"type": "function", "function": t} for t in self.tools],
            "parallel_tool_calls": False,
            "max_tokens": self.config.get("max_tokens", 2048),
        }
        if not self.tools_enabled:  # audit turn: text answer only (A3 item 7)
            payload.pop("tools")
            payload.pop("parallel_tool_calls")
        if self.config.get("temperature") is not None:
            payload["temperature"] = self.config["temperature"]
        if self.config.get("seed") is not None:
            payload["seed"] = self.config["seed"]
        data = self._post(
            base.rstrip("/") + "/chat/completions",
            payload,
            headers,
            optional=("parallel_tool_calls", "seed"),
        )
        message = data["choices"][0]["message"]
        calls = []
        for c in message.get("tool_calls", []):
            self.wire_calls[c["id"]] = deepcopy(c)
            args = json.loads(c["function"]["arguments"])
            if not isinstance(args, dict):
                raise ValueError("Provider tool arguments must be a JSON object")
            calls.append(ToolCall(c["id"], c["function"]["name"], args))
        return self._assistant(message.get("content") or "", calls)
