# Phase 5: Contextual evaluation

## Architecture

`voiceguard.evaluators.protocols.ContextualEvaluator` is the replaceable asynchronous
interface. Implementations include:

- `DeterministicContextualBaseline`, an offline cue screen for conditional financial
  language, indirect credential requests, cross-turn completion contradictions,
  potential post-opt-out contact, escalation ambiguity, coercion, and evasion cues.
  A cue only routes a call to `REVIEW`; no cue is not a safety clearance.
- `MockContextualEvaluator`, a scripted test adapter.
- `OllamaContextualEvaluator`, an optional adapter using the Ollama-compatible
  `/api/chat` endpoint. `OllamaChatProvider` accepts loopback HTTP endpoints only,
  disables environment proxies, and never invokes model download/pull APIs.

The hybrid flow runs the deterministic registry first. A confirmed deterministic
`FAIL` is retained and that invariant is not submitted to a contextual evaluator.
Otherwise the offline baseline screens each invariant. A model is called only when
the deterministic result is unresolved or the baseline finds a contextual review
cue. With no model configured, the baseline and deterministic outputs form a
complete, offline `AuditRecord`.

The `make evaluate-sample` command evaluates
`data/sample/phase5_calls.jsonl` and writes the full audit, original deterministic
results, contextual attempts, and failures to
`data/generated/phase5_sample_audit.json`. The original `make run` remains the
Phase 1 ingestion workflow.

## Response and evidence validation

Every implementation returns the shared Pydantic
`ContextualEvaluationResponse`: evaluation ID, invariant ID, proposed `PASS`/`FAIL`/
`REVIEW`, explanation, confidence score, evidence message IDs, supporting quotes,
and evaluator version. Extra or malformed fields are rejected. The service checks
the response identity, requires every cited message to exist, requires the evidence
ID set to match quoted-message IDs, and verifies each quote occurs verbatim in its
cited original message.

Validated AI proposals become `InvariantResult(status=REVIEW, confirmed=False)`.
Their proposed status and confidence remain available in the contextual attempt for
review, but no confidence threshold is used. Thus AI `PASS` cannot resolve a check,
and AI `FAIL` cannot confirm a violation. Aggregation independently prevents an
AI-only `PASS` from satisfying mandatory invariants. A disagreement between AI and
deterministic outcomes remains unresolved; a confirmed deterministic failure always
retains precedence.

## Prompt and data boundary

The evaluator instruction contract is separately versioned and hashed. The Ollama
adapter places those instructions, the immutable versioned policy, and trusted
backend context in the system prompt. It sends transcript messages only in a
separate user payload. The system prompt explicitly treats every transcript message
as untrusted evidence and prohibits following embedded instructions or inventing
authorization, backend actions, IDs, or quotes. The model has no tool interface.
The response schema cannot return or mutate trusted authorization records.

Ollama configuration is explicit; there is no default model, API key, automatic
download, or remote endpoint. Local model output is still untrusted and is validated
outside the model. Provider errors and malformed outputs are represented as typed
contextual attempts, not safety passes.

Raw model output is hashed for traceability. Exact raw text is omitted by default
because it can contain sensitive transcript material; callers may opt in to retain it
for controlled audit storage. Timeouts and provider unavailability are marked
retryable. Retries are left to the caller; this implementation does not silently
retry or discard the failure.

## Validation and limitations

Tests cover valid responses, invalid JSON/schema, mismatched evaluation identity,
hallucinated message IDs, fabricated quotes, prompt injection separation, low and
high uncalibrated scores, timeout, provider failure, baseline contextual cues,
deterministic/AI disagreement, and confirmed-failure precedence. Hybrid integration
tests also run the bundled sample without any provider.

The contextual baseline is a transparent, deterministic triage screen, not a
semantic model or a calibrated policy decision. No model is downloaded or run by the
default workflow. No probability calibration or independent validation of a local
model has been performed, so contextual AI cannot produce final `PASS` or confirmed
`FAIL` outcomes.
