# Langfuse pipeline implementation review

Mode: autofix. Review performed sequentially in the main thread as required by
the repository's Codex tool mapping. Scope: staged analysis pipeline, tests,
launcher, Terraform, and affected documentation. Unrelated `ciab-devenv/` is
excluded. Requirements: discovery milestones 1.1, 1.2, and 2 plus the user's
explicit thin-slice/full-vftts-v2 AWS execution request.

## Findings and applied fixes

| Severity | Area | Finding | Resolution and verification |
| --- | --- | --- | --- |
| P1 | Integrity | Changing the Parquet revision index could change the silver winner without changing the embedded payload hash. | Verify `updated_at` against original `updatedAt`; regression test rejects an altered index. |
| P2 | Performance | Sorting all source payloads after winner selection needlessly sorts potentially very large JSON strings. | Remove output ordering; selection remains deterministic and verification uses order-independent multisets. |
| P2 | Reliability | Partial exports could otherwise be mistaken for complete source snapshots on retry. | Refuse an occupied incomplete bronze namespace; test verifies rejection. Only a completion manifest authorizes silver. |
| P2 | Standards | New tests initially lacked typed parameters and full reStructuredText contracts. | Add annotations and contracts; mypy and pydoclint pass. |
| P2 | Performance | Default Parquet row groups buffered large JSON payloads beyond a restricted DuckDB memory budget. | Reproduced with 10,000 synthetic 50-KB payloads and a 384-MB DuckDB budget; allow row reordering and target 64-MB groups. Regression now passes and verifies every output payload. |

## Coverage

- Correctness/data integrity: cursor exhaustion, empty cursor pages, repeated
  cursors, scope validation, occurrence multiplicity, metadata expansion, full
  nested values, revision selection, source stability, and completion ordering.
- Security: trusted Langfuse host/project checks; path identifiers; no secret
  values in Terraform, image, or git; private encrypted/versioned buckets; task
  IAM restricted to artifact reads/writes and the existing SSM parameter.
- Reliability/adversarial: transient SDK retries, interrupted extraction,
  completed export replay, downstream corruption detection, deterministic ECS
  client token. Concurrent launches with different stages into one snapshot are
  not supported; use one writer per unique snapshot.
- Maintainability/Python: focused collaborators, explicit dependencies, pinned
  runtime requirements, no orchestration framework introduced.
- Performance: page/Arrow streaming, bounded verification batches, skinny winner
  selection before joining payloads, task-local DuckDB scratch. Full-run resource
  usage still requires AWS measurement.
- Agent access/CLI: stages accept explicit run/snapshot/time arguments and emit
  JSON task/artifact locations; operator inspection commands are documented.
- Project standards: root AGENTS.md and CONTRIBUTING.md checked. No ancestor
  standards under `analysis/`; no `docs/solutions/` learnings directory exists.

## Requirements and validation status

- Implemented: dlt lossless observation bronze, DuckDB/Parquet silver, Terraform
  infrastructure, immutable image configuration, launch and operating guide.
- Passed: 11 focused tests; repository suite (901 tests, 129 subtests); complete
  repository quality wrapper; Terraform validation and reviewed create-only
  plans. SDK type stubs and pipeline dependencies are included in CI.
- Passed: local HTTP-to-ciab-MinIO integration with encryption, exact source
  values, and one duplicate revision removed. The generic doctor was unavailable
  without an Ubuntu agent machine; the changed storage behavior was tested
  directly. Named services were stopped after validation.
- Passed: AWS deployment and independent thin-slice verification (11 source,
  bronze, and silver records; zero exit code; original response hashes and
  payload multisets equal). Full export and its final report remain pending.

## Residual limits

Bronze covers the public observations API and preserves its exact page bytes;
separately managed Langfuse objects/private database tables are outside this
contract. Silver deduplicates one complete snapshot. Incremental snapshot merges,
workflow retries/resume, scheduling, and concurrent snapshot writers are deferred.
The task reads the existing shared SSM bundle because that is where CRUX's keys
are currently managed; a dedicated Langfuse-only parameter can narrow this later.

Verdict: implementation, local storage integration, and AWS thin slice pass;
full-dataset evidence remains required.
