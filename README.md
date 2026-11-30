# CRUX in a box

Deploy autonomous agents to EC2, run tasks, and inspect their work. Supported
Scaffolds are Agents SDK and AgentRQ/ACP with Codex or Claude.

> [!NOTE]
> This code is set up specifically to support [CRUX](https://cruxevals.com/) evaluations.
> We strongly encourage you to remix, adapt, and reuse this scaffold to conduct
> your own CRUX-style experiments, and to meet your specific research goals.

## Prerequisites

AWS deployment requires an authenticated explicit AWS profile and the tools
listed in the [DevOps runbook](devops/README.md). Provider credentials and private
Run configuration stay outside Git. Development uses Python 3.12 and the selected
component's dependencies.

## Getting started

1. Follow [DevOps](devops/README.md) to prepare and deploy a Run.
2. Use the selected [Scaffold](scaffolds/README.md) to begin and observe it.
3. Preserve the results before following the teardown instructions.

## Development

Install the dependencies in each component's Development section before running
its tests. From the repository root, shared checks are:

```sh
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m pytest -q
```

The test suite needs the [SDK dependencies](scaffolds/sdk/README.md#development).
See [DevOps](devops/ec2-workspaces/README.md#development) for provisioning checks
and [monitoring](monitoring/README.md#development) for its lint, build and security
checks. CI scans complete PR commit ranges with TruffleHog.

## Layout

| Directory | Purpose |
| --- | --- |
| [devops/](devops/README.md) | Shared environment provisioning and operations. |
| [scaffolds/](scaffolds/README.md) | Agent execution environments and environment-specific experiment inputs. |
| [monitoring/](monitoring/README.md) | Run observation, costs, status, and incident assessment. |
| [experimental/](experimental/) | Testbed for quickly developed prototypes and vendor assessments before adoption as common patterns elsewhere in the codebase. |
| [utilities/](utilities/README.md) | Support tools used independently of deployment. |

Read the [CRUX wiki](openwiki/quickstart.md) for Run lifecycles, SDK configuration and operator procedures.
