"""Synthetic nested extraction through Instructor's real retry and parsing path."""

from dataclasses import dataclass
import json
from typing import Any, Self

import httpx
import instructor
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator


class Document(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    source_id: str = Field(min_length=1)
    text: str = Field(min_length=1)


class Evidence(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    excerpt: str = Field(min_length=1)
    start_offset: int = Field(ge=0)

    @model_validator(mode="after")
    def exact_span(self, info: ValidationInfo) -> Self:
        context = info.context or {}
        text = context.get("text")
        if not isinstance(text, str) or not text:
            raise ValueError("nonempty source text is required in validation context")
        end = self.start_offset + len(self.excerpt)
        if end > len(text):
            raise ValueError("evidence span is out of range")
        if text[self.start_offset:end] != self.excerpt:
            raise ValueError("excerpt must equal the exact source slice")
        return self


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    source_id: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    evidence: Evidence

    @model_validator(mode="after")
    def same_source(self, info: ValidationInfo) -> Self:
        if self.source_id != (info.context or {}).get("source_id"):
            raise ValueError("source_id must identify the input document")
        return self


@dataclass(frozen=True)
class Event:
    """Only metadata: never retain hook arguments, responses or exception text."""

    kind: str
    attempt_number: int
    category: str | None = None
    is_last_attempt: bool = False


class ScriptedProvider:
    """An HTTP transport fixture, not a replacement Instructor client."""

    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        self.payloads = payloads
        self.calls = 0

    def respond(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) != "https://instructor.invalid/v1/chat/completions":
            raise AssertionError("unexpected provider route")
        if request.method != "POST":
            raise AssertionError("unexpected provider method")
        index = self.calls
        self.calls += 1
        if index >= len(self.payloads):
            raise AssertionError("scripted response budget exhausted")
        return httpx.Response(200, json={
            "id": f"synthetic-{self.calls}",
            "object": "chat.completion",
            "created": 0,
            "model": "synthetic-model",
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": None,
                "tool_calls": [{"id": f"call-{self.calls}", "type": "function",
                                "function": {"name": "EvidenceRecord",
                                             "arguments": json.dumps(self.payloads[index])}}],
            }}],
        })


def extract(
    source_id: str,
    text: str,
    provider: ScriptedProvider,
    events: list[Event],
) -> EvidenceRecord:
    """Extract with a fixed two-attempt budget and a mandatory fake transport.

    Pinned Instructor interprets max_retries as retries AFTER the initial call.
    Errors propagate; no partial record is returned on exhaustion.
    """
    document = Document(source_id=source_id, text=text)
    attempt = 0

    def on_attempt(**_: Any) -> None:
        nonlocal attempt
        attempt += 1
        events.append(Event("attempt", attempt))

    def on_parse(error: Exception, **metadata: Any) -> None:
        events.append(Event("parse_error", metadata["attempt_number"],
                            type(error).__name__, metadata["is_last_attempt"]))

    def on_exhaustion(error: Exception, **metadata: Any) -> None:
        events.append(Event("exhaustion", metadata["attempt_number"],
                            type(error).__name__, metadata["is_last_attempt"]))

    with httpx.Client(transport=httpx.MockTransport(provider.respond),
                      trust_env=False) as http_client:
        # Nonempty public fixture sentinel required by the SDK; no credential lookup.
        with OpenAI(api_key="synthetic-placeholder", max_retries=0,
                    base_url="https://instructor.invalid/v1", http_client=http_client) as sdk:
            client = instructor.from_openai(sdk, mode=instructor.Mode.TOOLS)
            client.on("completion:kwargs", on_attempt)
            client.on("parse:error", on_parse)
            client.on("completion:last_attempt", on_exhaustion)
            return client.chat.completions.create(
                model="synthetic-model",
                response_model=EvidenceRecord,
                max_retries=1,
                context=document.model_dump(),
                messages=[{"role": "user", "content": (
                    f"Extract a claim with exact evidence from {document.source_id}: "
                    f"{document.text}"
                )}],
            )
