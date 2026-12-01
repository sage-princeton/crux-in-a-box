# CRUX wiki brief

Use [the reader’s table of contents](../utilities/openwiki/contents.json) as the page plan. Keys are sidebar labels in reading order. A string is the page path under `openwiki/` without its Markdown suffix. An object groups children. Its optional `$page` makes the group itself readable. The native generator owns the Markdown, diagrams, indexes and evidence. Only add a page when it answers a distinct question.

## Audience and detail

The overview (`quickstart.md`) orients readers. Give an operator, an SDK contributor and someone comparing the two scaffolds a direct link to the relevant guide. Put the first working command in Getting Started. In Repository Layout and Key Files, connect a reader's change to the few files they should open first.

Architecture explains how a decision travels through the code. The lifecycle pages follow one Run from provisioning to completion, separately for SDK and ACP. Keep the SDK agent pages focused on their named subjects. Show who calls whom, what is persisted, and how the choice affects the next turn. Distinguish synchronous delegation from optional interactive delegates, token usage from monetary cost, static context from per-turn workspace context, and SDK telemetry from ACP tracing. Cite the source contract behind status, restart and recovery behavior. Include the implemented resource cost sources, registered context strategies, configurable tool/delegate access, provider selection, phase transitions and available steering routes.

Operational Tasks gives prerequisites, a command with its working directory, and an observable result. Cover configuring a real drop-in, deploying the selected scaffold, inspecting a stalled Run and preserving results before teardown. Distinguish the Invoker, the Run Box and the shared controller. Link to the [controller configuration](../devops/ec2-control/placeholders-control.txt.example) for the matched image, unit and private data required for rollback. Contributing walks through the smoke example's command gate, then links to the extension interface and its tests.

## Writing and verification

Answer the question in the opening paragraph. Aim for 150–350 words per page and stop sooner when the answer is complete. In each native page job, name the reader’s decision, the word budget and the source files to inspect. During review, check article length and remove evidence claims for detail that was cut. Show one real example where it makes an interface clear. Use a table only for choices the reader compares. Give each fact one home and link to the next task. Omit generic introductions, question-and-answer labels, repeated captions, recaps, file catalogues, and experiment-specific guides.

Inspect the implementation and a behavior test at the revision being documented. Cite source with GitHub commit permalinks so it opens from the exported reader. Use relative Markdown links between wiki pages. Native OpenWiki generation chooses when a new diagram explains a relationship or sequence better than prose. Verify its interfaces and arrows against that revision. Keep operator-only decisions beside the setting they govern, and carry them into the wiki only when they change a current action.
