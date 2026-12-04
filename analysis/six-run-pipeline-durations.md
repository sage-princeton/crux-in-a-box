# Six-run pipeline durations

Checked: 2026-12-04T15:36:45.068805+00:00. Five runs independently verified; VLM-PA silver retry running.

| Run | Observations | Bronze | Silver: successful attempt | Measured failed silver attempts | Status |
| --- | ---: | --- | --- | --- | --- |
| `vftts-v2` | 187,413 | 1h 41m | 21m | — | verified |
| `mllm-misuse-full-v3` | 187,381 | 2h 24m | 21m | — | verified |
| `tabpfn-sdk-full-v2` | 397,421 | 4h 35m | 1h 01m | — | verified |
| `contrastive-rl-sdk-full-v2` | 352,672 | 3h 59m | 31m | 35m | verified |
| `forecasting-full-v4` | 723,282 | 6h 13m | 1h 02m | 45m | verified |
| `vlm-pa-full-v1` | 788,343 | 6h 54m | In progress | — | silver retry running |

Durations are rounded to the nearest minute. Bronze runs from task submission through verified bronze publication, including startup, inventory, export, and validation. Silver includes input verification, dbt, packaging, and S3 publication. For retries, silver starts at the retry submission. Waiting between attempts and independent post-publication readback are excluded. Failed-attempt durations are additional; a dash means no separately measured duration, not proof of no earlier failure.

VFTTS uses its original Dec 2 build timings, anchored by CloudTrail RunTask events; this batch reused and revalidated that snapshot. Other submission times come from saved ECS launch receipts. Stage finishes come from CloudWatch completion logs, cross-checked against S3 completion manifests.

Evidence remains ignored under `analysis/clean-room/six-runs-20261203-a/`: `duration-evidence.json`, `vftts-original-duration-evidence.json`, `vftts-submission-evidence.json`, and `vlm-failure-evidence.json`.
