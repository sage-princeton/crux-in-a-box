# Writing the CRUX wiki

## Give readers a route through the repository

Use [the table of contents](../utilities/openwiki/contents.json) for the minimum set of pages and their reading order. Each string is an article path under `openwiki/`, without the Markdown suffix. A group with `$page` also has a readable introduction.

- **Overview** helps someone choose where to go. Getting Started walks through one working local SDK check, from prerequisites to the output that proves it worked. Repository Layout and Key Files connects a change someone wants to make to the first file they should open.
- **Architecture** follows one Run from setup to completion, with a separate route for the SDK and for the Agent Client Protocol (ACP). Explain who makes a decision, where it is recorded and what happens next. Use the SDK agent topics for costs, delegation, context, tools, inference, phases and gates, steering, telemetry and service restarts. Explain how each ACP agent produces its traces.
- **Operational Tasks** takes an operator through configuring a drop-in, deploying a Box, managing a running task and preserving results before teardown. Say where to run a command, which inputs it needs, how to recognize success, and what to inspect if it fails. Keep essential operator decisions beside the setting they govern, such as the [shared controller backup](../devops/ec2-control/placeholders-control.txt.example).
- **Contributing** starts with a working example. Show how to change the smoke-test gate and check the result. Point someone implementing a new type to its contract and behavior tests.

## Choose the depth and structure for the question

Open with the task a reader can accomplish or the behavior they need to understand. Introduce the everyday idea before its implementation name. For example, describe a gate as the check that decides whether a phase can finish. Keep exact names for commands, settings, trace fields and interfaces readers must find in code. Explain abbreviations on first use on each independently readable page.

Use headings that tell a reader where to look, such as “Choose a history strategy” or “Recover after an interrupted turn.” Give a sequence numbered steps. Use a comparison table when the reader is choosing between options. Show one real configuration, command or observed result where it resolves ambiguity. Length follows the question. A short answer can stand alone. A longer procedure deserves enough space for prerequisites, decisions and recovery. Cut repeated introductions, file inventories, generic conclusions and paragraphs that merely narrate a diagram.

Create a child page when a reader has a distinct follow-up task, a different audience needs implementation detail, or an important failure path would interrupt the parent. For example, Configure a Run can introduce the drop-in and link to a child on software manifests. Context management can help readers choose a strategy and link to how compaction preserves a recoverable history. Teardown can link to verifying an archive before releasing a Box. Keep enough on the parent to orient the reader. Link to the child at the point of need, and link the child back to its parent.

Put a child of `architecture/sdk/context-management.md`, for example, in `architecture/sdk/context-management/compaction.md`. Give it a descriptive title in frontmatter. The reader discovers children in the matching directory. Reserve edits to the table of contents for changes to the shared navigation outline. Reuse an existing page when another guide needs the same explanation.

## Generate and review against the source

In each OpenWiki page job, identify the reader, the question, the source files and a behavior test. Inspect the implementation at the revision the wiki describes. Use commit-pinned GitHub links for source and relative Markdown links between pages. Separate shipped interfaces from proposals. Keep private inputs out of examples.

Let OpenWiki generate a diagram when it clarifies a sequence or a relationship. Check every actor, arrow and failure branch against that revision. Review the rendered headings, examples and navigation, and reconcile each page’s claims with what it actually says.
