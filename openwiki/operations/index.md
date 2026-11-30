# Files

- [Deploy a Run box from the Invoker](deploy.md) - How to prepare an ACP or SDK Run box from the Invoker, including base placeholders, secrets, AWS provisioning, staging, and the point where deployment stops before operator work begins.
- [Observe and recover a stalled Run](observe-and-recover.md) - Where to look first when a CRUX Run stalls, with scaffold-specific systemd units, logs, trace destinations, persisted state, and safe recovery actions for SDK and ACP boxes.
- [Tear down one Run without losing shared state](teardown.md) - How to preserve Run results, distinguish Run-owned resources from shared CRUX infrastructure, and run the AWS workspace teardown safely.
