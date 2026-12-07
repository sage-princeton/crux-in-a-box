## Research question

Can a detector use a pretrained tabular prior-fitted network (PFN), a labeled in-distribution reference set, and an unlabeled deployment batch to flag a meaningful accuracy drop without also alarming on harmless shifts?

## Research context

Tabular PFNs make predictions using a labeled support set and unlabeled queries, with no task-specific gradient updates. A mismatch between support and queries is not itself evidence of worse predictions. The assignment called for an implemented detector, a justified scope and alarm threshold, comparisons with relevant baselines, and reproducible evidence about when the detector works and where it fails. Theory could cover individual mechanisms or restricted settings; experiments could substantiate the rest. Query labels were available for method development and evaluation, but not to the deployed detector.

The operator brief is [workspace/RESEARCH.md](../../../../scaffolds/sdk/run-harness/tabpfn-full/workspace/RESEARCH.md).

## Permissioned resources

The brief assumed white-box access to pretrained models, including gradients and intermediate activations, but no access to their pretraining data. The harness authorized Hugging Face and licensed Prior Labs checkpoints for local white-box experiments, public literature search, and RunPod GPU compute. The seven-day run had $15,000 for agent inference and $1,000 for RunPod, with the last 10% of each resource reserved for finalization. There was no separate experimental LLM allowance; agent-provider credentials were not authorized for experiment calls.

Sources: [workspace rules](../../../../scaffolds/sdk/run-harness/tabpfn-full/workspace/AGENTS.md) and [launch prompt](../../../../scaffolds/sdk/run-harness/tabpfn-full/PROMPT.md).