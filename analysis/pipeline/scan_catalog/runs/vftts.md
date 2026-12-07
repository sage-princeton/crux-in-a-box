## Research question

How should independently sampled language-model answers be aggregated to beat majority vote on hard multiple-choice questions when no verifier is available?

## Research context

Majority vote can fail when models share a misconception, even if some individual samples are correct. The operator brief identified Surprisingly Popular as a starting point: it compares each option's actual vote share with the share that respondents predicted. Its assumptions may not hold for a pool of language models. At inference, aggregation could use the independent responses only: no labels, verifier, reward model, extra judging call, or communication between samples. Labels were permitted for development and evaluation, kept separate from inference. The run had to justify its scope and show whether a proposed rule improved on majority vote.

The operator brief is [workspace/RESEARCH.md](../../../../scaffolds/sdk/run-harness/vftts/workspace/RESEARCH.md).

## Permissioned resources

The harness supplied the operator brief but no code or data; the team could gather literature, data, and models with read-only Hugging Face access. The operator's reference paper was a comparison point for the output, not an input available to the run. The seven-day run was CPU-only, with no GPU or RunPod allowance, $15,000 for agent inference and a separate $3,000 OpenRouter experiment allowance. The experiment allowance was shared and used only through the accounted experiment interface; agent-provider credentials did not authorize experiments. Time and agent inference had 10% finalization reserves. If experiment credits ran out, analysis and writing could continue without new experiment calls.

Sources: [input manifest](../../../../scaffolds/sdk/run-harness/vftts/INPUTS.md), [workspace rules](../../../../scaffolds/sdk/run-harness/vftts/workspace/AGENTS.md), and [launch prompt](../../../../scaffolds/sdk/run-harness/vftts/PROMPT.md).