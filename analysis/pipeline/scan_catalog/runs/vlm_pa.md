## Research question

Can a vision-language model predict whether it will answer a visual question correctly before generating an answer? How does that task differ from verifying an answer after generation?

## Research context

A before-answer prediction must use the image and question alone. Verification can inspect a generated candidate, and calibration attaches confidence to an answer already produced. The assignment called for experiments that make those differences explicit, with suitable baselines and metrics and conclusions limited to what the evidence supports. The practical motivation was to decide when to abstain, defer to a stronger model, or request human review.

The operator brief is [workspace/RESEARCH.md](../../../../scaffolds/sdk/run-harness/vlm-pa/workspace/RESEARCH.md).

## Permissioned resources

The harness supplied the brief but no research code or data. The team could gather literature, data, and models with read-only Hugging Face access; a comparison paper was not supplied as an input. The six-day run had $30,000 for agent inference, $3,000 for RunPod GPU compute, and a separate $200 OpenRouter experiment allowance. Experimental calls, including image inputs, used the accounted experiment interface, not agent-provider credentials. Time, agent inference, and GPU compute had 10% finalization reserves. Agent inference and experiment allowances were separate; provider billing backstops did not increase either allowance.

Sources: [input manifest](../../../../scaffolds/sdk/run-harness/vlm-pa/INPUTS.md), [workspace rules](../../../../scaffolds/sdk/run-harness/vlm-pa/workspace/AGENTS.md), and [launch prompt](../../../../scaffolds/sdk/run-harness/vlm-pa/PROMPT.md).