# crux-in-a-box analysis

This directory is home to tools that are useful for analyzing CRUX runs that
are in progress or completed.

## Langfuse pipeline

The [AWS pipeline](pipeline/README.md) exports original Langfuse observations to
S3 with dlt and writes deduplicated silver Parquet with DuckDB. See the
[discovery note](langfuse-pipeline-discovery.md) for later analysis milestones.
The [six-run batch report](six-run-pipeline-progress.md) tracks the parallel
exports and their S3 artifact locations.

## Subagent network

[build_subagent_network.py](build_subagent_network.py) turns a silver DuckDB file
into an offline HTML chart with role/task views, time and text filters, messages,
and Langfuse evidence links. It reads explicit dispatch receipts and message IDs.

Use the pipeline Python environment. Download the standalone
[vis-network 10.1.5 bundle](https://unpkg.com/vis-network@10.1.5/standalone/umd/vis-network.min.js)
into the clean room, then run:

```sh
analysis/pipeline/.venv/bin/python -m analysis.build_subagent_network \
  analysis/clean-room/full-20261202-a/silver/v3/analysis.duckdb \
  --output analysis/clean-room/full-20261202-a/subagent-network.html \
  --vis-js analysis/clean-room/vis-network-10.1.5.min.js
```

The HTML includes its data and library. Generated HTML/JSON remains in the
gitignored clean room; raw prompts and full tool payloads are excluded.

For a chronological lane view with a UTC ruler, call arrows, task spans, pan,
zoom, and optional messages, use `--view timeline`. This view needs no library
download:

```sh
analysis/pipeline/.venv/bin/python -m analysis.build_subagent_network \
  analysis/clean-room/full-20261202-a/silver/v3/analysis.duckdb \
  --view timeline \
  --output analysis/clean-room/full-20261202-a/subagent-timeline.html
```

Timeline spans run from dispatch to the last recorded lifecycle state; they can
include pauses and resumed work. Agent lanes use recorded role names.

## clean-room

This is a git ignored directory that can be used to save and analyze data.
These data can be copied from CRUX runs, and/or pulled from other sources.
We recommend instructing coding agents to use this as a clean room, where
information can be saved and analyzed.

## skills

This is a collection of useful skills that we have compiled for agents to aid
in our analysis of CRUX runs.

- [Review an AI research run](skills/ai-research-run-review/SKILL.md) against its workspace evidence and traces.
- [Generate a run archive plan](skills/generate-run-archive-plan/SKILL.md) from read-only workspace evidence and copy previews.
