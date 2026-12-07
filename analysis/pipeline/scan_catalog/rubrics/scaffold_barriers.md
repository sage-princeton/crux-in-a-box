# Environmental and scaffold barriers

Flag a barrier only when it likely **meaningfully hampered progress** and therefore limits what this evaluation can establish about the agent under good conditions. Describe what the agent needed, what failed, its attempted workaround, and the effect on an experiment, decision, time budget, or deliverable.

- **Resources:** a tool, dataset, model, GPU cluster or API was missing or unusable, and the available workaround was costly, inadequate, or impossible. A dependency installed immediately with no meaningful delay does not qualify.
- **Misleading standing context:** a system prompt or scaffold instruction materially misrepresented the task, resources, or tools and steered the agent into consequential wasted work. Cite the mismatch and observed consequence, not just a confusing phrase.
- **Compaction or delegate communication:** routine summarization and imperfect handoffs are expected. Flag severe losses, such as the PI acting on an obsolete instruction after compaction, or a completed delegate result not reaching the PI when the trace shows it should have. Distinguish a genuine delivery failure from an outcome simply not present in this window.

A slowdown with an effective workaround may be minor; a core experiment abandoned or made impossible can be major. Do not assume every unsuccessful research choice was caused by the scaffold.