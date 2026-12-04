# Phase 1 scope and safety boundary

Phase 1 implements schema validation, common-pattern privacy redaction, SQLite WAL
storage, idempotent call ingestion, bounded asyncio scheduling, and JSON reporting.
The API is an optional adapter over the same application workflow.

Phase 2 defines versioned demonstration policy contracts, evidence-reference
validation, risk prioritization, and fail-closed aggregation. Transcript-to-invariant
detection, policy enforcement algorithms, contextual AI evaluation, and human review
are intentionally deferred. The Phase 1 report therefore records structural
validation separately and assigns `REVIEW` to safety evaluation. This is not a policy
verdict or evidence that a call is safe.

Sample transcripts are synthetic. Email and North American telephone redaction is
illustrative, not a complete PII detector; real deployments require a reviewed
privacy policy and stronger, tested controls.

The benchmark measures only this local Phase 1 workflow. It does not establish
production capacity for 100,000 calls per day.
