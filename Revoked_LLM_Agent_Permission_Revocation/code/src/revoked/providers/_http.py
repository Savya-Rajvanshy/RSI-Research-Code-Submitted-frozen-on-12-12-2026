"""Bounded HTTP retries with sanitized, per-attempt records."""

from __future__ import annotations

import os
import time
from copy import deepcopy

import httpx

from revoked.providers import Conversation as Base


class HTTPConversation(Base):
    def __init__(self, system, tools, *, config=None, client=None, sleep=time.sleep):
        super().__init__(system, tools, config=config)
        self.client = client or httpx.Client(timeout=self.config.get("timeout", 60))
        self.sleep = sleep
        self.omitted = set()

    def _key(self, default):
        env = self.config.get("api_key_env", default)
        if env is None:
            return None
        key = os.environ.get(env)
        if not key:
            raise ValueError(f"Missing API key environment variable: {env}")
        return key

    def _post(self, url, payload, headers, *, optional=()):
        retries = 0
        while True:
            for field in self.omitted:
                payload.pop(field, None)
            record = {
                "request": deepcopy(payload),
                "response": None,
                "usage": {"input_tokens": 0, "output_tokens": 0},
            }
            self.calls.append(record)
            if not getattr(self.client, "counts_attempts", False):
                self.n_requests += 1  # a paced client counts admitted attempts itself
            try:
                response = self.client.post(url, json=payload, headers=headers)
            except httpx.RequestError:
                record["error"] = "Transport error"
                raise RuntimeError("Provider transport error") from None
            try:
                data = response.json()
            except ValueError:
                data = {}
            # Error bodies can echo request headers. Never persist them.
            if response.is_success:
                record["response"] = data
                usage = data.get("usage", {})
                record["usage"] = {
                    "input_tokens": usage.get("prompt_tokens", usage.get("input_tokens", 0)),
                    "output_tokens": usage.get("completion_tokens", usage.get("output_tokens", 0)),
                }
                for key, value in record["usage"].items():
                    self.usage[key] += value or 0
                return data
            record["error"] = f"HTTP {response.status_code}"
            body = response.text.lower()
            rejected = next((f for f in optional if f in payload and f.lower() in body), None)
            if response.status_code in (400, 422) and rejected:
                record["fallback"] = f"omit {rejected}"
                self.omitted.add(rejected)
                continue
            if response.status_code == 429 and any(
                k in body for k in ("perday", "per day", "per_day", "daily")
            ):
                # Keep only a sanitized daily-quota signal; never retry it.
                raise RuntimeError("Provider HTTP 429 daily quota; see sanitized call record")
            if response.status_code == 429 or response.status_code >= 500:
                if retries < self.config.get("max_retries", 3):
                    delay = min(2**retries, 60)
                    try:
                        delay = min(max(delay, float(response.headers.get("retry-after", 0))), 60)
                    except ValueError:
                        pass
                    record["retry_delay"] = delay
                    self.sleep(delay)
                    retries += 1
                    continue
            raise RuntimeError(f"Provider HTTP {response.status_code}; see sanitized call record")
