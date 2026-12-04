# crux-in-a-box analysis

This directory is home to tools that are useful for analyzing CRUX runs that
are in progress or completed.

## Langfuse pipeline

The [AWS pipeline](pipeline/README.md) exports original Langfuse observations to
S3 with dlt and writes deduplicated silver Parquet with DuckDB. See the
[discovery note](langfuse-pipeline-discovery.md) for later analysis milestones.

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
