# Instructor nested evidence retry lab

A synthetic example of an application contract built on Instructor's existing
validation, reasking and hooks. This is not a replacement retry framework or a
new Instructor feature. No model, account or credential is needed.

## Pinned dependency and setup

Use Python 3.11. The tested Instructor build came from commit
`6cd771c5254a69f6a6cf9cdf357fb2f9523f0b85` of `567-labs/instructor`.
That source declares version 1.18.0. The v1.18.0 release tag was published
later from a different commit. Install from the verified checkout to
reproduce the tested build. `requirements.lock.txt` pins the other
dependencies. Provisioning uses the public package index. The tests use a
synthetic transport and run offline.

Run these commands from the lab directory in PowerShell. They create the
Instructor checkout in a sibling directory.

```powershell
$pin = '6cd771c5254a69f6a6cf9cdf357fb2f9523f0b85'
git clone --no-checkout https://github.com/567-labs/instructor.git ../instructor-pinned
if ($LASTEXITCODE -ne 0) { throw 'Clone failed' }
git -C ../instructor-pinned checkout --detach $pin
if ($LASTEXITCODE -ne 0) { throw 'Checkout failed' }
if ((git -C ../instructor-pinned rev-parse HEAD) -ne $pin) { throw 'Instructor pin mismatch' }
uv venv .venv --python 3.11
uv pip install --python .venv/Scripts/python.exe -r requirements.lock.txt ../instructor-pinned
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:OTEL_SDK_DISABLED='true'
$env:DO_NOT_TRACK='1'
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe demo.py
```

The environment variables affect only this shell/process and its children.
No global configuration, server or listener is used. The supplied socket guard
is active for every test and rejects socket connections and DNS resolution.
The suite also tests the guard itself. This is application-level offline evidence,
not an operating-system firewall or a security sandbox for arbitrary dependencies.

## Contract and API boundary

`extract(source_id, text, provider, events)` invokes the public
`instructor.from_openai(..., mode=instructor.Mode.TOOLS)` factory, then
`client.chat.completions.create(response_model=EvidenceRecord, context=...)`.
The nested `Evidence` validator receives the original document through Pydantic
validation context. The returned record must have a matching source ID, nonempty
claim and excerpt, and a nonnegative integer offset. Extra fields are rejected.
The excerpt must equal `text[start_offset:start_offset + len(excerpt)]`, with the
whole span in range. Offsets count Python Unicode code points, not UTF-8 bytes.
Empty input fails before any provider request. Whitespace is preserved exactly.

`ScriptedProvider` supplies OpenAI-shaped HTTP response payloads through a mandatory
`httpx.MockTransport`. The real SDK serializes the requests and parses the fake
responses; Instructor performs schema parsing, validation and reasking. SDK
retries are disabled (`max_retries=0`). The SDK uses an explicit public fixture
sentinel instead of reading a credential; `.invalid` is the fake endpoint and
`trust_env=False` prevents proxy configuration from affecting the transport.
The synthetic model identifier is never submitted to a model service.

## Attempt budget and instrumentation

The pinned `instructor/v2/core/retry.py` documents integer `max_retries` as retries
**after** the initial attempt and implements `stop_after_attempt(max(retries, 0)+1)`.
Therefore this example explicitly sets `max_retries=1` for two total attempts.
The SDK's separate retry setting is zero. There is no application retry loop.

Hooks append immutable `Event` metadata containing only event kind, attempt
number, exception class category and last-attempt flag. They discard content,
request arguments, response bodies and exception messages. Expected sequences:

| Script | HTTP calls | Parse failures | Exhaustion events |
| --- | ---: | ---: | ---: |
| valid | 1 | 0 | 0 |
| invalid offset, valid | 2 | 1 (`ValidationError`, attempt 1) | 0 |
| invalid, invalid | 2 | 2 (`ValidationError`, attempts 1 and 2) | 1 (attempt 2) |

On exhaustion, `InstructorRetryException` propagates with `n_attempts=2` and
two failed attempts; no partial record is returned. Instructor's exception and
internal error logging can contain source content. The metadata event list is
the intended instrumentation output; do not log raw exceptions or responses
when adapting this example to private documents.

## Interpretation and scope

Exact evidence matching checks a syntactic relationship to the supplied text.
It does not prove that the document is true, that the claim follows from the
excerpt, or that the evidence is complete. Even a perfectly matched excerpt can
support a misleading claim. This lab uses synthetic documents exclusively.

The tests cover exact nested output, recovery and exhaustion, missing fields,
negative/out-of-range offsets, mismatched/empty excerpts, wrong source IDs and
empty input. They inspect transport call counts and exact hook sequences.

The lab uses Instructor, which Jason Liu and contributors distribute under the
[MIT license at the pinned commit](https://github.com/567-labs/instructor/blob/6cd771c5254a69f6a6cf9cdf357fb2f9523f0b85/LICENSE).
Instructor and the other dependencies are installed separately.
