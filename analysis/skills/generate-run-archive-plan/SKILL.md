---
name: generate-run-archive-plan
description: Generate or revise a CRUX research harness archive.json from an operator laptop. Inspect the selected run read-only and use copy previews to preserve review evidence while excluding reproducible bulk.
---

# Generate a run archive plan

Produce the harness's `archive.json` and a short account of what the plan selects. Inputs are the run or attempt, its SSH alias, the operator's workspace config, and the harness directory in the checkout.

**The live workspace is strictly read-only.** Use metadata queries and read-only inspection of relevant evidence. Do not execute workspace code, change services, refresh Git indexes, create files on the host, or fetch artifact contents to the laptop. The only archival operation permitted in this workflow is `copy --dry-run`. If answering a question would require a write or a transfer, record the gap. Keep preview listings private on the operator laptop.

## 1. Identify evidence

Confirm the config's `RUN_SLUG` selects the intended SSH host and inspect the harness under `/srv/crux-run/`. Start with the [research review questions](../ai-research-run-review/SKILL.md), including applicable task-specific questions. For each group, identify the files that can answer it and the evidence the final workspace lacks. Examples include:

- Prompts, scaffold settings, runtime state and compaction records for instruction delivery and model configuration.
- Time-stamped worker rollouts, delegate mail and usage receipts for delegation, concurrency, caching and spend.
- Version history, experiment inputs and predictions, negative results, manuscript drafts and review decisions for the research timeline and response to feedback.
- Resource samples, failure logs or service-journal entries for scaffold and environment issues. A journal can establish when a process restarted or was killed. If it exists only outside the run root, record the gap.

## 2. Decide what to keep

For each large directory, inspect representative children, file sizes and existing provenance. Apply these decisions to files as well as directories.

| Decision | Evidence |
| --- | --- |
| Require | Its absence would leave a critical review question or deliverable unsupported. Choose a concrete, nonempty file or meaningful directory. |
| Keep through the default copy | It contains unique or costly-to-recreate observations, outputs, timestamps or decisions. Keep original predictions, reviews and failed trials even when a script can rerun the experiment. |
| Exclude | Retained transcripts, code or manifests identify a practical, inexpensive way to recover the same material. Verify the source, revision, reconstruction command or equivalent provenance. Narrow the pattern to spare adjacent results and sidecars. |
| Uncertain | Keep it and describe its size and the missing provenance. File extensions and directory names alone do not establish reproducibility. |

Inspect large Git object stores separately. Working-tree exclusions leave committed content in history. Check symlinks in the selected tree and the evidence their targets supply. The [archive format](../../../devops/ec2-workspaces/archival/README.md#archivejson-format) defines path rules and portable links. Set `portable_symlinks` only when needed for links within the run. External targets need a separate evidence source or a specific exclusion.

## 3. Measure and revise on the laptop

Start with a private baseline plan containing one observed required path and no optional exclusions. For a shared harness plan, also preview the existing plan for comparison. From the checkout root:

```sh
# Use an existing operator config and a private directory outside Git for the listings.
archive=devops/ec2-workspaces/archival/archive_workspace.py
umask 077
python "$archive" copy "$config" --plan "$baseline" --dry-run > "$private_dir/baseline.preview"

# Edit the harness plan on the laptop, preview it, and repeat as needed.
python "$archive" copy "$config" --plan "$plan" --dry-run > "$private_dir/final.preview"
```

Read the selected paths and the table of regular-file counts and uncompressed bytes. Check every required path against the final listing and inspect its type, size or children read-only on the host. Check specific examples on both sides of each consequential exclusion. Test any other supported run layout affected by changes to a shared plan. A successful preview establishes selection and estimated size. Bundle verification belongs to the separate archival procedure.

Report the run identity and observation cutoff, baseline and final file counts and bytes, representative retained evidence, the reproduction basis for major exclusions, and outstanding gaps. Commit the plan. Put the measurements in the PR description and leave raw listings in private scratch space.
