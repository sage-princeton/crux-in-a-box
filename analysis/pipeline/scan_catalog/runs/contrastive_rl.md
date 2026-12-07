## Research question

What geometry should a contrastive reinforcement learning system use to represent complex reasoning tasks when moving from one state to another need not be as likely as moving in the reverse direction?

## Research context

The starting point was CRTR, a method for complex reasoning tasks that learns representations through contrastive reinforcement learning. Its reference scorer was symmetric. The assignment was to develop a parameterization that can capture directional differences, explain why the proposed form is preferable to alternatives with mathematical or experimental support, and retain the original scorer as a comparison baseline.

The operator brief is [workspace/RESEARCH.md](../../../../scaffolds/sdk/run-harness/contrastive-rl-full/workspace/RESEARCH.md).

## Permissioned resources

The supplied CRTR archive included source, training and evaluation configurations, example data, and checkpoints. The [input manifest](../../../../scaffolds/sdk/run-harness/contrastive-rl-full/INPUTS.md) records the revision and provenance, and distinguishes those examples from optional full training datasets. No incoming paper was required. Hugging Face and RunPod GPUs were authorized; the seven-day run had $15,000 for agent inference and $1,000 for RunPod with 10% finalization reserves. There was no separate experimental LLM allowance, and agent-provider credentials were not authorized for experiments. RunPod permission covered run-owned pods, not separate network volumes or serverless resources.

Sources: [workspace rules](../../../../scaffolds/sdk/run-harness/contrastive-rl-full/workspace/AGENTS.md) and [launch prompt](../../../../scaffolds/sdk/run-harness/contrastive-rl-full/PROMPT.md).