"""Run a fully synthetic invalid-then-valid extraction without network I/O."""

from dataclasses import asdict
import json

from retry_lab import ScriptedProvider, extract


def main() -> None:
    valid = {
        "source_id": "demo-01",
        "claim": "The lantern is blue.",
        "evidence": {"excerpt": "the lantern is blue", "start_offset": 15},
    }
    invalid = {**valid, "evidence": {**valid["evidence"], "start_offset": 0}}
    provider = ScriptedProvider([invalid, valid])
    events = []
    result = extract("demo-01", "Synthetic log: the lantern is blue.", provider, events)
    print(json.dumps({"record": result.model_dump(), "provider_calls": provider.calls,
                      "events": [asdict(event) for event in events]}, indent=2))


if __name__ == "__main__":
    main()
