# Six-run bronze/silver progress

Last confirmed AWS status: 2026-12-04T15:36:39.966581+00:00
Monitor updated: 2026-12-04T15:36:39.966601+00:00

| Run slug | Source rows | Archived | Stage | Bronze | Silver |
| --- | ---: | ---: | --- | --- | --- |
| `tabpfn-sdk-full-v2` | 397,421 | 397,421 | completed | 397421 | 397421 |
| `contrastive-rl-sdk-full-v2` | 352,672 | 352,672 | completed | 352672 | 352672 |
| `vftts-v2` | 187,413 | 187,413 | completed | 187413 | 187413 |
| `mllm-misuse-full-v3` | 187,381 | 187,381 | completed | 187381 | 187381 |
| `forecasting-full-v4` | 723,282 | 723,282 | completed | 723282 | 723282 |
| `vlm-pa-full-v1` | 788,343 | 788,343 | building/testing silver | 788343 | — |

Source window for new snapshots: 2020-01-01 → 2026-12-03 17:00 UTC (exclusive).
Full metadata/IO preserved 1:1 in bronze; silver v3 uses dbt/DuckDB.
VFTTS reuses its prior verified snapshot only after its current source inventory matches.

Private S3 tracking: `s3://crux-analysis-881004720495-us-east-1/runs/_batches/six-runs-20261203-a/`

## Artifacts

- `mllm-misuse-full-v3`: `s3://crux-analysis-881004720495-us-east-1/runs/mllm-misuse-full-v3/full-20261203-a/`
- `vlm-pa-full-v1`: `s3://crux-analysis-881004720495-us-east-1/runs/vlm-pa-full-v1/full-20261203-a/`
- `tabpfn-sdk-full-v2`: `s3://crux-analysis-881004720495-us-east-1/runs/tabpfn-sdk-full-v2/full-20261203-a/`
- `contrastive-rl-sdk-full-v2`: `s3://crux-analysis-881004720495-us-east-1/runs/contrastive-rl-sdk-full-v2/full-20261203-a/`
- `forecasting-full-v4`: `s3://crux-analysis-881004720495-us-east-1/runs/forecasting-full-v4/full-20261203-a/`
- `vftts-v2`: `s3://crux-analysis-881004720495-us-east-1/runs/vftts-v2/full-20261202-a/`

## Recovery

- `vlm-pa-full-v1`: Silver-only retry with 8-GB DuckDB budget and 30-GiB ECS memory; original bronze reused unchanged.
- `contrastive-rl-sdk-full-v2`: Silver-only retry with 8-GB DuckDB budget and 30-GiB ECS memory; original bronze reused unchanged.
- `forecasting-full-v4`: Silver-only retry with 8-GB DuckDB budget and 30-GiB ECS memory; original bronze reused unchanged.
