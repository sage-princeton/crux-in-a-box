## clean up

- [ ] clean up pipeline structure, numbering each stage and using dbt / python in a standard way throughout
- [ ] migrate analysis to crux-analysis
- [ ] migrate analysis aws resources to new analytics aws account
- [ ] maybe remove `stg_langfuse` and/or the `int_payloads` tables from downstream work; they're 10gb and other data is hundreds of gb
- [ ] keep and maintain a flowchart showing how the data pipeline works

## product

- [ ] build windows view
- [ ] build batches view
