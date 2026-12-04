"""Extract lossless typed values inside dbt's Python model runtime."""

from typing import Any

import pyarrow as arrow
from analysis.pipeline.source_values import VALUE_SCHEMA, value_batches


def model(dbt: Any, session: Any) -> arrow.RecordBatchReader:
    """Stream source values for downstream SQL dimensions and facts.

    :param dbt: dbt model context and dependency resolver.
    :param session: Adapter-owned DuckDB connection.
    :returns: Bounded Arrow batches of lossless values and relationships.
    """
    dbt.config(materialized="table")
    source = dbt.ref("int_observation_revisions").arrow(32)
    return arrow.RecordBatchReader.from_batches(VALUE_SCHEMA, value_batches(source))
