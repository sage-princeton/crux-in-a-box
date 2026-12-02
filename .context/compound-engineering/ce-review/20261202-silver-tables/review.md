# Silver v2 table review

Mode: autofix, performed sequentially under the repository tool mapping.
Scope: silver projection, linked-table verification, regression tests, and guide.
Unrelated `ciab-devenv/` and `uv.lock` are excluded.

## Requirements and coverage

- Four physical tables: observations, selected-observation trace context, tool
  calls, and content-addressed original input/output values.
- Existing bronze is read only. Every observation retains its exact S3 object,
  source occurrence, and original source checksum.
- Original non-IO fields remain in `source_fields_json`; presence flags and typed
  payload bodies distinguish absent, null, opaque strings, and structured values.
- Parquet and an explicitly compatible DuckDB database are published together.
- A new `silver/v2/` generation leaves v1 files intact; the completion manifest
  switches after all artifacts pass validation and upload. Repeated completed v2
  transforms reuse their artifacts after verifying bronze.

## Findings and resolutions

| Severity | Area | Resolution |
| --- | --- | --- |
| P1 | Data integrity | Payload projection roundtrips large integers, Unicode, nested values, missing fields, and JSON-looking strings without parsing opaque contents. Golden tests reconstruct complete original observations. |
| P2 | Publication | A separate schema generation prevents partial migration from overwriting files referenced by the existing v1 completion manifest. |
| P2 | References | Validate payload hashes/types/lengths/uniqueness, complete observation row hashes, payload/trace/tool references, and trace coverage counts before publication. |
| P2 | Client compatibility | Materialize four physical tables and write the DuckDB v1.1 storage format; no persisted views reference task-local files. |

## Validation

Passed: 21 focused tests, Ruff, mypy, pydoclint. Actual existing 500-row bronze
preview produces 500 observations, two traces, 89 tool calls, and 554 payloads.
No source fields or bronze files are changed by the transformation.

Passed: local MinIO integration, all repository quality checks, 911 tests and
129 subtests. AWS silver-only task exited zero: 500 observations, two traces,
89 tools, 554 payloads. Downloaded all 16 snapshot files with zero S3 differences;
independently reconstructed every source record and checked every artifact SHA.
All nine original bronze object versions remain identical. DuckDB 1.1.3 opened
the downloaded database and queried all four physical tables successfully.
Full-run export continues on its original task.

Residual limits: one writer per snapshot; traces cover selected observations;
tools represent calls, not a distinct tool-definition catalog. Analysis tagging,
inferred phases, and generated descriptions remain later milestones.
