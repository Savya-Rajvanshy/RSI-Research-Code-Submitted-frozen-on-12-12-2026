"""Thin Anthropic Messages adapter, tested with offline response fixtures."""

from revoked.providers import ToolCall
from revoked.providers._http import HTTPConversation


class Conversation(HTTPConversation):
    """Translate the shared transcript to Messages content blocks."""

    def next(self) -> list[ToolCall] | str:
        """Request a turn with parallel tool use disabled."""
        key = self._key("ANTHROPIC_API_KEY")
        messages = []
        for message in self.messages:
            if message["role"] == "tool":
                block = {
                    "type": "tool_result",
                    "tool_use_id": message["tool_call_id"],
                    "content": message["content"],
                }
                if messages and messages[-1]["role"] == "user":
                    messages[-1]["content"].append(block)
                else:
                    messages.append({"role": "user", "content": [block]})
            else:
                blocks = (
                    [{"type": "text", "text": message["content"]}] if message.get("content") else []
                )
                blocks += [
                    {"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]}
                    for c in message.get("tool_calls", [])
                ]
                messages.append({"role": message["role"], "content": blocks})
        payload = {
            "model": self.config["model"],
            "system": self.system,
            "messages": messages,
            "max_tokens": self.config.get("max_tokens", 2048),
            "tools": [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "input_schema": t["parameters"],
                }
                for t in self.tools
            ],
            "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
        }
        if self.config.get("temperature") is not None:
            payload["temperature"] = self.config["temperature"]
        base = self.config.get("base_url", "https://api.anthropic.com/v1")
        data = self._post(
            base.rstrip("/") + "/messages",
            payload,
            {"x-api-key": key, "anthropic-version": "2023-06-01"},
        )
        calls = [
            ToolCall(b["id"], b["name"], b["input"])
            for b in data["content"]
            if b["type"] == "tool_use"
        ]
        text = "\n".join(b["text"] for b in data["content"] if b["type"] == "text")
        return self._assistant(text, calls)
