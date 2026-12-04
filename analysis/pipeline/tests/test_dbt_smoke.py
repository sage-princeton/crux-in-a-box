"""Exercise each published dbt table against one small local bronze fixture."""

import json
from pathlib import Path

import pyarrow as arrow
import pytest
from analysis.pipeline.bronze_export import SCHEMA
from analysis.pipeline.dbt_runner import TABLES, DbtRunner
from analysis.pipeline.records import PROJECT_ID, Record, bronze_row
from pyarrow import parquet


def smoke_records() -> list[Record]:
    """Return two generation revisions and one tool call with shared dimensions.

    :returns: Synthetic source observations covering all nine published tables.
    """
    common: Record = {
        "projectId": PROJECT_ID,
        "traceId": "trace",
        "traceName": "Smoke trace",
        "sessionId": "smoke-run",
        "environment": "smoke-run",
        "startTime": "2026-12-01T00:00:00Z",
        "endTime": "2026-12-01T00:00:02Z",
        "tags": ["smoke"],
    }
    generation = {
        **common,
        "id": "generation",
        "name": "response",
        "type": "GENERATION",
        "model": "smoke-model",
        "input": {"prompt": "question"},
        "inputUsage": 3,
        "outputUsage": 2,
        "totalUsage": 5,
        "metadata": {"phase": "analysis"},
    }
    return [
        {**generation, "updatedAt": "2026-12-01T00:00:02Z", "output": {"answer": "old"}},
        {**generation, "updatedAt": "2026-12-01T00:00:03Z", "output": {"answer": "new"}},
        {
            **common,
            "id": "tool",
            "parentObservationId": "generation",
            "name": "search",
            "type": "TOOL",
            "updatedAt": "2026-12-01T00:00:04Z",
            "input": {"query": "lookup"},
            "output": {"answer": "result"},
            "metadata": {"attributes.tool.name": "search", "attributes.tool.parameters": {"type": "object"}},
        },
    ]


@pytest.fixture(scope="module")
def dbt_smoke_results(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """Build the real dbt graph once and return its fixture-only test outcomes.

    :param tmp_path_factory: Isolated temporary directories for this test module.
    :returns: Smoke test names mapped to their dbt result status.
    """
    directory = tmp_path_factory.mktemp("dbt-smoke")
    source = directory / "bronze.parquet"
    rows = [bronze_row(record, ordinal) for ordinal, record in enumerate(smoke_records())]
    parquet.write_table(arrow.Table.from_pylist(rows, schema=SCHEMA), source)
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("CRUX_DBT_SMOKE_TESTS", "true")
        report = DbtRunner(directory / "dbt", {str(source): "runs/smoke/bronze/observations.parquet"}).build()
    manifest = json.loads(Path(report["files"]["dbt_manifest"]["path"]).read_text())["nodes"]
    results = json.loads(Path(report["files"]["dbt_run_results"]["path"]).read_text())
    return {
        manifest[entry["unique_id"]]["name"]: entry["status"]
        for entry in results["results"]
        if "smoke" in manifest[entry["unique_id"]]["config"]["tags"]
    }


@pytest.mark.parametrize("table", ("stg_langfuse", *TABLES))
def test_dbt_table_smoke(table: str, dbt_smoke_results: dict[str, str]) -> None:
    """Require one passing dbt smoke check for every published table.

    :param table: Bronze or final silver table whose SQL check must execute.
    :param dbt_smoke_results: Outcomes of the shared real dbt build.
    """
    assert dbt_smoke_results[f"smoke_{table}"] == "pass"
