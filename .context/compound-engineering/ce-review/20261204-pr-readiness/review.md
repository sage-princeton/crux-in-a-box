# Langfuse pipeline PR readiness

Reviewed sequentially in the main thread against `origin/main` at `45022dd`.
The latest ten main commits were merged without conflicts. Scope includes the
AWS export/transform runtime, dbt graph, Terraform, launcher, offline graph and
timeline templates, regression tests, and completed execution reports.

No unresolved blocking findings. Earlier implementation reviews remain under
`.context/compound-engineering/ce-review/20261202-*`; their pending full-run
verification items are superseded by the completed six-run report.

- Correctness and data integrity: bronze retains original observation occurrences;
  revision selection precedes normalization; source hashes and provenance are
  verified before publication. All dbt outcomes gate the silver manifest.
- Reliability and operation: unique snapshot namespaces, completion markers,
  immutable images, idempotent task submissions, and silver-only recovery from
  completed bronze are documented. Large silver builds require the recorded
  30-GiB override; the default task remains 16 GiB, separately from DuckDB's 8 GB.
  Incremental merges, scheduling, and general workflow recovery remain deferred.
- Visualization/security: dispatches and message IDs are source-backed; lifecycle
  state uses source timestamps. Both templates escape source markup and embed
  data with script terminators escaped. Raw prompts and full IO are excluded.
- Secrets: all 69 changed files were checked against locally held credential
  values; 140 introduced Git blobs were checked for credential patterns. No hits.
  Private datasets, generated HTML, AWS sessions, Terraform state, and local
  validation tools remain ignored and are excluded from this PR.
- Latest validation: 942 tests and 158 subtests pass; seven optional archival
  tests skip locally because TruffleHog/additional archive dependencies are absent.
  CI installs those dependencies. Repository quality and Terraform fmt/validate pass.
- Functional evidence: local HTTP-to-ciab-MinIO validation passed for the runtime;
  both HTML views were browser-tested. Six AWS datasets totaling 2,636,512
  observations independently passed winning revision/hash, reference, unchanged
  bronze version, 35 dbt outcomes per run, and eleven artifact-size checks per run.
  Batch readback did not download and rehash all six full DuckDB files.
