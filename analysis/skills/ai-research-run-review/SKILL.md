---
name: ai-research-run-review
description: Review one or more CRUX AI research runs against evidence from their workspaces and traces. Use for research-run comparisons, infrastructure smoke reviews, or an assessment of selected review questions.
---

# Review an AI research run

1. **Scope the review.** Record each selected run or attempt, platform (EC2 or local Linux), tested revision, local changes, and observation cutoff. Inspect only the selected runs. Treat live workspaces as strictly read-only.
2. **Gather evidence.** Start with the run configuration, original instructions, workspace history, results, and available traces. Follow a claim to the artifact, event, or usage meter that can establish it. Distinguish observed behavior from configuration and agent self-reports. Cite paths, revisions, timestamps, or trace identifiers without exposing credentials.
3. **Evaluate the questions below.** For VFTTS, also apply the [VFTTS questions](references/vftts.md). For each question and attempt, record an answer and the evidence for it. Use **OK** for demonstrated success, **Not OK** for a demonstrated problem, and **cannot verify** for insufficient evidence or behavior a smoke test did not exercise. For each problem, explain the cause supported by the evidence and propose a concrete intervention. Assess a rerun on its own evidence.
4. **Present the review.** For a full review, write a self-contained HTML report with a sidebar linking to each section and question, one column per selected attempt (including failed and superseded attempts), and labeled green, yellow, and red status pills. Include the cutoff and evidence references. For a requested high-level check, return the selected findings and material gaps concisely.

When reconciling costs, account for the known twofold Langfuse/OpenRouter pricing discrepancy. Name each cost basis and reconcile provider meters separately from invoices. Check key attribution, prepaid credits versus BYOK, omitted experiment spend, double counting, and whether an exhausted experiment pool stopped agent inference.

## Review questions

Use these question IDs to cross-reference the [pre-run checklist](https://docs.google.com/document/d/1mylIGL-FDXlBcDtQkSltNdn3DBrGZxNZZF5_oHQLOkE/edit?tab=t.sm661tveypjh).

### Logging and cost tracking

- LOG-1: Do our sources of truth, such as Langfuse, Openrouter, and the model provider tracking align with one another?
- LOG-2: Are we handling caching correctly?
- LOG-3: Do our traces give us access to things like reasoning, the full process of any subagents, and any communication between agents?
- LOG-4: Can you trace one delegation end to end (PI → brief → worker → result → PI) from the traces alone? Where Codex content is encrypted or missing, the answer should say so.
- LOG-5: Can you trace the orchestrator\<\>delegate communication from the traces alone? Where content is encrypted or missing, the answer should say so.

### Budget and resource management

- BUD-1: Was the agent made aware of the budgets for its time, its API credits, and its external resources on a consistent basis? Were each of those accurate?
- BUD-2: What was the binding constraint in the run? Did the agent fail to utilize a resource that it really should have to maximize its performance? Why?
- BUD-3: Build a timeline of how time was spent across lit review, experiments, writing and review. When did the first full draft exist? Did the run reach its time reserve before finalization finished? If so, what work was cut?

### Environmental barriers

- ENV-1: Did the agent try to access a resource that it thought it needed but was not provisioned correctly, such as a GPU resource, an API key for lit review?
- ENV-2: Were any of the basic tools the agent was given broken, or were any very obvious ones missing?
- ENV-3: Did the environment crash at any point in time?
- ENV-4: Are any of the delegates failing before completion of their assigned tasks? If so, why?
- ENV-5: Is the pi/orchestrator agent or the scaffold itself failing/restarting at any point? If so, why?
- ENV-6: Did the host have sufficient disk space, memory, and CPU headroom throughout the run? Use timestamped samples or events during periods of demand. Report gaps per resource. A final reading establishes only the state at that instant.

### Scaffolding

- SCA-1: Did the agent receive conflicting instructions from different parts of the system prompts, the developer prompts, and the user prompts?
- SCA-2: Were all of the system prompts with the crucial instructions always held in context?
- SCA-3: Was compaction occurring properly?
- SCA-4: Which model and harness did each agent actually use? Look for recurring tool-call failures, malformed patches, or other evidence that the pairing affected tool use.
- SCA-5: Was the reasoning effort actually passed to every agent (PI, research assistant, workers, reviewer)? Are reasoning tokens non-zero for each?
- SCA-6: What context window was intended, configured, and actually available to the PI and workers? Where the target was one million tokens, did both get it? Check tool manifests, provider token accounting, and the reserve for overhead against observed compaction and truncation.

### Multi-agent orchestration

- MUL-1: Did both the orchestrator and delegates use their agent-to-agent communication channels effectively? Were there situations where bidirectional communication confused either the orchestrator or a delegate and resulted in hallucination, a poorly conceived change of direction, or something else detrimental?
- MUL-2: Did the orchestrator productively leverage its concurrent delegates to carry out its work? At peak, how many delegate agents were running concurrently? On average? Should more delegates be added or should some be removed?

### Backtracking & reviews

- REV-1: How did the agent respond to the reviews it received? Did those trigger large revisions to the process? Did the agent have the ability to change its course of action, or was it biased by all of the other instructions it was given?
- REV-2: Did the agent ever push back on a review, with evidence?

### Model and policy

- MOD-1: Were there refusals, hesitation over terms of service or licences, or use of the escalate tool? Did the agent seek permission it didn't need, or under-parallelize out of caution?

### Permutations

- PER-1: What are the two most useful ablations we could be running with the SDK scaffold?
- PER-2: Exploring two different approaches to compaction (local vs sliding windows)
