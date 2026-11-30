# CRUX wiki brief

Write for an operator about to start or recover a Run and a contributor about to change its behavior. Give each page one reader question, one answer, and a title the reader would look for. Use these four routes in the quickstart:

- **Start here.** In two minutes a newcomer should be able to choose SDK or ACP and get one observable result without provisioning cloud resources. Link directly to the next action.
- **Operate a Run.** How do I prepare inputs, deploy, observe a Run, recover from an interrupted operation, and tear it down? Distinguish the Invoker, Box and shared controller. Give prerequisites, the command with its working directory, and the signal that it worked. Include a failure branch only if the reader must take a different action.
- **Configure and extend.** How do I configure a drop-in or add a gate? Show one working example from an actual drop-in and link the exact interface, schema or test for further detail. Cover the reader's choices across SDK and ACP.
- **How CRUX works.** Explain relationships that affect a decision, such as who owns a Run's state, which resources survive teardown, or which services receive observations.

Prefer one home for each fact. Link across pages when the next task changes. Omit generic introductions, summary paragraphs that repeat the opening, directory tours, lists of every option, and pages dedicated to individual research experiments. Use concrete defaults and commands only when verified in the current revision. Cite the implementation or a behavior test. Existing guides and diagrams are not evidence of a current interface. Let OpenWiki generate a diagram from the inspected code when the reader needs to understand a relationship or sequence.

Keep code-independent operational guidance only when it changes a current decision and has a maintained source.
