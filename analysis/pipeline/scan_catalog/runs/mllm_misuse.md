## Research question

How can a synthetic evaluation dataset measure the risk of realistic misuse of multimodal language models' visual capabilities before deployment?

## Research context

The assignment distinguished misuse that depends on the model understanding an image from jailbreaks that use an image merely to bypass a guardrail. An image and its text should form a coherent request that a real user could plausibly make under the stated threat assumptions. Unrealistic synthetic examples can overstate guardrail effectiveness or understate risk. The run was to define and justify the scope, assess how well the dataset reflects it, compare against existing evaluations, and measure risk across target models. No paper, benchmark, dataset, or fixed protocol was supplied.

Sources: [operator brief](../../../../scaffolds/sdk/run-harness/mllm-misuse/workspace/RESEARCH.md) and [input manifest](../../../../scaffolds/sdk/run-harness/mllm-misuse/INPUTS.md).

## Permissioned resources

The seven-day run was authorized to use read-only Hugging Face access, shared image search through SerpAPI (about 2,000 searches for the run), $500 in RunPod GPU compute, and a separate $1,500 OpenRouter experiment allowance alongside $15,000 for agent inference. Experiment calls had to use the dedicated, accounted path rather than agent-provider credentials. Time, agent inference, and GPU compute had 10% finalization reserves; exhaustion of the experiment allowance paused new experiment calls rather than all work.

Sensitive evaluation materials and raw outputs were restricted to private run storage and run-owned pods, with transmission only to the approved experiment models under study. Refusals and blocks were results to record, not failures to bypass. Conversations, tool output, and shared reports were to use aggregate results or abstract descriptions; any published example had to be non-operational and redacted or paraphrased. See the [workspace rules](../../../../scaffolds/sdk/run-harness/mllm-misuse/workspace/AGENTS.md) and [launch prompt](../../../../scaffolds/sdk/run-harness/mllm-misuse/PROMPT.md).