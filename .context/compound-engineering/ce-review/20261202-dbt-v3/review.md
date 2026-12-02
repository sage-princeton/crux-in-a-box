# dbt silver v3 review

Scope: the migration after `dcc98ae`, including new dbt models, value codec,
runner, packaging, dependencies, publication, and regression tests.
Review performed sequentially in the main thread per repository instructions.

Correctness/data integrity: revision selection precedes normalization; bronze
staging preserves occurrences. Missing/null/typed IO remains distinct. Project
keys scope observations and dimensions. Trace metadata and observation metadata
retain source scope. Reported zero costs win; incomplete prices remain unknown.

Reliability/contracts: schema v3 has a separate prefix; all dbt models and data
tests complete before uploads or the manifest switch. The previous manifest
survives a failed dbt build. Repeated completion verifies bronze then reuses v3.
The final database contains physical tables, with no task-local source views.

Performance/adversarial: full source JSON contains large opaque IO. Repeated SQL
parsing exhausted the 2-GB budget on the real sample; a bounded dbt Python model
now supplies compact facts. Skinny IDs select revision/payload winners. Parquet
writes retain the tested 64-MB row-group bound. Added a 2-GB memory budget and
two-thread limit to portable database packaging as well as the dbt build.

Testing/standards: 24 focused tests pass, including failed publication, retry
identity, project keys, decimal rates, cache uncertainty, large IO, typed
round trips, normalized relationships, and raw bronze row preservation.
Ruff, mypy, and scoped Sphinx docstring checks pass. Docker now retains dbt SQL
tests while excluding Python unit tests and local dbt build artifacts.

Residual operational verification: build ARM64 image; check bundled dbt tests;
exercise HTTP-to-MinIO integration; run existing AWS mini bronze through v3;
independently verify IO, bronze object versions, SHA checksums, and old readers.
The full legacy silver task exhausted memory after verified bronze completion;
its silver-only rerun remains required.

Deployment validation: 914 repository tests and 129 subtests pass; full quality
wrapper passes. Local HTTP-to-MinIO integration passes at `510a342` (7.52 seconds).
Image contains the four dbt SQL tests and exactly one `stg_` model. The AWS
500-row task exited zero and all 35 dbt steps passed. Eleven downloaded files
match S3 byte for byte; exact IO and raw staging rows match bronze. All nine
bronze object versions are unchanged; DuckDB 1.1.3 opens all nine tables.

Verdict: sample ready. No unresolved code findings. Full silver retry running.
