# Files

- [Deploy a Run box from the Invoker](deploy.md) - Prepare an ACP or SDK Run box from the Invoker, including preflight, per-run config and secrets, staging, and the handoff between readiness and starting work.
- [Observe and recover a stalled Run](observe-and-recover.md) - First diagnostics and safe recovery branches for CRUX SDK and ACP Runs, covering service units, logs, trace destinations, persisted state, and passive monitoring limits.
- [Tear down one Run without losing shared state](teardown.md) - Preserve Run results, identify Run-owned versus shared CRUX resources, and safely remove one AWS workspace without deleting controller or AgentRQ state.
