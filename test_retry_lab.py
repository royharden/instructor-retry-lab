from copy import deepcopy
import socket

import pytest
from pydantic import ValidationError
from instructor.core.exceptions import InstructorRetryException

from retry_lab import Event, ScriptedProvider, extract


TEXT = "Synthetic log: the lantern is blue."
VALID = {
    "source_id": "synthetic-01",
    "claim": "The lantern is blue.",
    "evidence": {"excerpt": "the lantern is blue", "start_offset": 15},
}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("unmocked socket or DNS access is forbidden")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def run(payloads, text=TEXT):
    provider = ScriptedProvider(payloads)
    events = []
    result = extract("synthetic-01", text, provider, events)
    return result, provider, events


def test_valid_one_call_exact_nested_record():
    result, provider, events = run([VALID])
    assert result.model_dump() == VALID
    assert provider.calls == 1
    assert events == [Event("attempt", 1)]


def test_bad_offset_then_valid_exactly_one_validation_event():
    invalid = deepcopy(VALID)
    invalid["evidence"]["start_offset"] = 0
    result, provider, events = run([invalid, VALID])
    assert result.model_dump() == VALID
    assert provider.calls == 2
    assert events == [Event("attempt", 1),
                      Event("parse_error", 1, "ValidationError"),
                      Event("attempt", 2)]


@pytest.mark.parametrize("defect", [
    "missing_claim", "missing_evidence", "missing_excerpt", "missing_offset",
    "negative_offset", "out_of_range", "mismatch", "empty_excerpt", "wrong_source",
])
def test_invalid_responses_exhaust_two_attempts_without_partial_result(defect):
    invalid = deepcopy(VALID)
    if defect.startswith("missing_"):
        field = defect.removeprefix("missing_")
        target = invalid if field in {"claim", "evidence"} else invalid["evidence"]
        del target["start_offset" if field == "offset" else field]
    elif defect in {"negative_offset", "out_of_range"}:
        invalid["evidence"]["start_offset"] = -1 if defect == "negative_offset" else len(TEXT)
    elif defect == "wrong_source":
        invalid["source_id"] = "other-synthetic-document"
    else:
        invalid["evidence"]["excerpt"] = "" if defect == "empty_excerpt" else "red"
    provider = ScriptedProvider([invalid, invalid])
    events = []
    with pytest.raises(InstructorRetryException) as caught:
        extract("synthetic-01", TEXT, provider, events)
    assert caught.value.n_attempts == 2
    assert len(caught.value.failed_attempts) == 2
    assert all(isinstance(failure.exception, ValidationError)
               for failure in caught.value.failed_attempts)
    assert provider.calls == 2
    assert events == [Event("attempt", 1),
                      Event("parse_error", 1, "ValidationError"),
                      Event("attempt", 2),
                      Event("parse_error", 2, "ValidationError", True),
                      Event("exhaustion", 2, "ValidationError", True)]
    assert "ValidationError" in str(caught.value) or "validation error" in str(caught.value)


def test_empty_input_rejected_before_provider_call():
    provider = ScriptedProvider([VALID])
    events = []
    with pytest.raises(ValidationError, match="at least 1 character"):
        extract("synthetic-01", "", provider, events)
    assert provider.calls == 0
    assert events == []


def test_unicode_offset_and_span_ending_at_document_boundary():
    text = "\U0001f4a1 blue"
    payload = {**VALID, "evidence": {"excerpt": "blue", "start_offset": 2}}
    result, provider, events = run([payload], text=text)
    assert result.evidence.excerpt == text[2:]
    assert provider.calls == 1
    assert events == [Event("attempt", 1)]


def test_network_guard_is_active():
    with pytest.raises(AssertionError, match="unmocked socket"):
        socket.create_connection(("example.invalid", 443))
