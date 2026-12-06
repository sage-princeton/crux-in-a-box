# Extending `crux_scaffold`

This guide is for contributors who are changing the scaffold. For terminology, the design overview and how to run a drop-in, see the [README](../README.md).

Every pluggable part of the scaffold is a **component**: an implementation of one interface, registered under a type name and configured by a table in `scaffold.toml`. Most new behavior is a new component, or no code at all. This guide describes each extension point: its contract, what it receives, and how to test it.

## Where a change goes

Prefer the first option that works:

1. **Declare it.** Use an existing type in `scaffold.toml`. A fixed check is a `command` tool or a `command` gate. A new steering channel or external system is an MCP server. Another step in the run is another phase.
2. **Implement an existing interface in the drop-in.** Behavior specific to one CRUX belongs in that drop-in's extension module, such as the demo's `site_preview` tool.
3. **Add a built-in implementation of an existing interface.** Do this when the behavior is general enough for other CRUXes.
4. **Widen an existing interface.** Add a method, a field on a context object or a result field only when an implementation cannot do its job without it. Update every implementation and test fake in the same change.
5. **Add a new interface.** This is the last resort. Follow the component pattern below, wire it in the composition root and give it a section in this guide.

| To change… | Extension point | Without code |
|---|---|---|
| What agents can do | [`Tool`](#tools-tool) | `command` tool; MCP servers |
| How the operator and agents reach each other, or another external system | [MCP servers](#mcp-servers-steering-and-external-systems) | `[mcp_servers]` |
| When a phase is done, and what to prompt next | [`Gate`](#gates-gate) | `command` gate; `continue_prompt` |
| How phases and iterations are sequenced | [`Loop`](#loops-loop) | `[[loop.phases]]` |
| What part of a conversation reaches the model | [`ContextStrategy`](#context-strategies-contextstrategy) | `[context]`; each agent's `context`, `workspace_context`, `context_max_chars` |
| Which coding-agent SDK implements a brief | [`CodingAgentAdapter`](#coding-agents-codingagentadapter) | `[coding_agents]` |
| Agent orchestration and model provider | [OpenAI Agents SDK integration](#openai-agents-sdk-integration) | `[runtime]` |
| Where traces go | [`Telemetry`](#telemetry-telemetry) | Langfuse environment variables |
| Hard resource limits | [`Budget`](#budget-and-usage), [OpenAI Agents SDK integration](#openai-agents-sdk-integration) | `[budget]`, `[delegation]` |
| External consumption and credits | [`ResourceProvider`](#resource-providers-resourceprovider) | `[resources.<name>]` |

## The component pattern

`components.py` defines the pattern every extension point follows:

- **`Component`** has a class-level `type_name` and an `Options` model. It is constructed as `cls(name, options, **dependencies)`. `name` is the declared name, such as `site_tests`. `type_name` is the implementation, such as `command`.
- **`Options`** is a frozen pydantic model with `extra="forbid"`, so a misspelled key in `scaffold.toml` fails at load time. A component with no configuration keeps the empty base `Options`.
- **`Registry`** maps type names to classes of one kind. `@REGISTRY.register` adds a class. Re-registering the same class is allowed, because a drop-in extension can be imported twice. Registering a different class under a taken name is a `InvalidDropInError`. `create(name, table)` looks up `table["type"]`, which defaults to the declared name, and validates the rest of the table against the class's `Options`.

Built-in components register themselves when their module is imported. `scaffold.py` imports every built-in module. A drop-in lists its own modules under `extensions`. `DropInDirectory.import_extensions` imports each one as `crux_drop_in.<stem>`, and its classes register themselves with the same registries.

**`scaffold.py` is the composition root.** It is the only place components are constructed and wired together. Dependencies between components are passed as constructor keywords; components do not build one another.

**Agent SDKs stay at the edges.** `config.py`, `drop_in.py`, `loop.py`, `gates.py`, `tools/`, `usage.py` and `workspace.py` never import an agent SDK. The OpenAI Agents SDK is confined to `openai_agents_sdk/` and `context_strategies.py`, and Codex to `coding_agents.py`. Loops and gates reference `OpenAIAgentsRuntime` only through type-checking imports.

**Error behavior:**

- **`ContextLimitExceededError`**: compaction cannot fit a complete exchange or the final request. Preserve history/checkpoints and stop for operator recovery; the CLI exits 2, excluded from production systemd restarts.
- **`InvalidDropInError`**: the drop-in cannot run as declared. Raise it while assembling, before any model call. The CLI exits 2 and prints the message.
- **`ToolError`**: a mistake the model should correct, such as a bad path. The runtime returns it to the model as `error: …` and the run continues.

### `RunContext`

Tools, gates and coding agents receive the run's `RunContext` (`workspace.py`):

| Field | Use |
|---|---|
| `workspace` | `read_file`, `read_bytes`, `write_file` and `list_files` are confined to the workspace and raise `ToolError` outside it. `run_shell(command, timeout)` starts in the workspace but is not sandboxed. Its output is capped and prefixed with `exit_code=`. `run_background(command)` starts a detached job and returns its PID and log path at once. |
| `state_dir` | The run's own state, from `--state-dir`. It sits outside the workspace and persists across restarts. Each component creates what it writes there. |
| `model`, `reasoning_effort` | The run's model and effort, for every agent and coding agent. `CRUX_MODEL` and `CRUX_REASONING_EFFORT` are the only place they are set; `model` raises `InvalidDropInError` when `CRUX_MODEL` is unset. |
| `env` | The scaffold's environment. Read configuration from here, not from `os.environ`, so tests can inject it. |
| `usage`, `budget` | The token ledger, persisted start time, and budget limits. See [Budget and usage](#budget-and-usage). |
| `resources` | Optional `ResourceMonitor` assembled from declared providers. `await budget_status()` refreshes and formats all usage; `budget_exhausted()` checks known limits. |
| `now` | UTC clock callable, replaceable in tests. |
| `telemetry` | See [Telemetry](#telemetry-telemetry). |
| `sleep` | Low-level sleep, replaceable in tests. |
| `wait(seconds)` | Returns seconds slept; polls steering and wakes early for pending messages. Use for cooperative waits. |
| `steering` | Optional durable `Steering` inbox/outbox assembled by `scaffold.py`; runtime binds its MCP connection. |

`workspace.run_shell_async(command, timeout)` is the cancellable counterpart to
`run_shell`. It yields during process execution and kills/reaps the shell process
group on timeout or cancellation. Both return the same bounded text format; on
timeout the output read so far follows `exit_code=timeout after <seconds>s` and a
`killed at the <seconds>s timeout` line closes it, so a check of the prefix and a
tail of the text both see the timeout. `ReviewWorkspace` rejects both, and
`run_background` too. Explicitly detached child sessions, including
`run_background` jobs, are outside that process group and need run-owned cleanup.

## Tools (`Tool`)

`tools/`, registry `TOOLS`. Built-ins: `read_file`, `write_file`, `list_files`, `read_pdf`, `run_shell`, `command`, `rest`, `budget_status`, `escalate`, `restart_context`. `restart_context(handoff)` is the orchestrator's deliberate context reset: it returns the handoff behind the `RESTARTED` marker, and the runtime then drops the orchestrator's conversation before that call (see Context below). Listing it for a delegate or a gate fails validation.

`run_shell(command, background)` lets the agent supply a Bash command. Its `timeout_seconds` option defaults to 600,
and its description states the configured value.
It delegates to `ctx.workspace.run_shell_async`, starting in the workspace root without an additional sandbox.
The result contains the exit code and combined stdout/stderr, retaining the last 20,000 output characters.
On timeout, the workspace kills the process group and returns `exit_code=timeout after <seconds>s`, the output read so
far (bounded the same way) and a closing `killed at the <seconds>s timeout` line.
With `background` true it calls `ctx.workspace.run_background` instead: the command starts in its own session with
stdin closed and returns at once with its PID, its log path and the commands to check or stop it. Stdout and stderr
are appended to `.jobs/<UTC timestamp>.log` in the workspace, which starts with `$ <command>` and ends with
`exit_code=<n>` when the job finishes. `.jobs/` holds a `.gitignore` of `*`, so logs stay out of the run's git
history. The timeout does not apply and the job outlives the call and the scaffold process. The scaffold reaps the job
when it ends, so `kill -0 <pid>` stops succeeding. Nothing stops a background job but the agent or the operator.
The existing `command` tool instead runs a fixed command declared by the drop-in.

`read_pdf(path, page)` reads one 1-based PDF page from `ctx.workspace.read_bytes`. It returns the page count,
extracted text (capped at 20,000 characters), and a 256-colour palette PNG rendering (at most 1,600 pixels on its
longest side), about a quarter of an RGB PNG's size, since page images accumulate in a conversation and providers
cap request size.
Figures reach the model as image content. It reads no PDF metadata or embedded attachments and runs no artifact
code. Invalid PDFs and page numbers return `ToolError` with no source paths. PDFium and Pillow are pinned
dependencies; there is no shell command or external converter.

```python
class PreviewArguments(Arguments):
    page: str = Field(description="'index' for the events listing, or an event slug.")


@TOOLS.register
class SitePreview(Tool):
    type_name = "site_preview"
    description = "Build the site and return one page's HTML."
    Arguments = PreviewArguments

    async def invoke(self, ctx: RunContext, args: PreviewArguments) -> str: ...
```

- **`description`** is what the model reads. Make it a class attribute, or a property when an option sets it, as `command` does.
- **`Arguments`** is the model-facing schema. The runtime sends it in strict mode, so every field is required and should have a `description`. A tool with no arguments keeps the empty base `Arguments`.
- **`invoke`** returns `ToolOutput`: text, or a list of text and SDK-neutral `ToolImage(png: bytes)` objects. The runtime translates images into native model image content. Raise `ToolError` for anything the model should fix; other exceptions are tool bugs.
- **`Options`** is the drop-in's configuration of the tool, from `[tools.<name>]`, such as `rest`'s bounds. Policy that limits the agent belongs here, not in `Arguments`.
- **One instance per declared name** is shared by every agent that lists it. State on the instance, such as `rest`'s time used, is shared too.
- **Declare** it in an agent's `tools` list. A `[tools.<name>]` table is needed only for options or for a `type` other than the name. For example, `[tools.site_tests]` with `type = "command"`.

### Rest bounds and allowance

`rest` takes agent-selected `seconds` (an integer) and `reason`. Its `RestOptions` are `min_seconds` (default 10), `max_seconds` (300) and `total_seconds` (3600). Each call grants `min(max(seconds, min_seconds), max_seconds, remaining)`, then awaits `ctx.sleep(granted)`. Declare sensible bounds with `min_seconds <= max_seconds`; increasing `max_seconds` permits waits longer than the default five minutes. The remainder can shorten the final wait below the minimum. Exhausted allowance returns feedback immediately without sleeping.

The return value reports the granted duration and remaining allowance; the tool-call input preserves the requested duration. Waiting itself requires no model calls. Rest does not wake on coding completion; configured operator steering can wake it early. The PI chooses its estimate and can change it between calls; see the [configuration and calling example](../README.md#rest-while-coding-delegates-work).

Allowance is mutable state on the shared tool instance, not persisted run state. Reassembling the scaffold resets it. Usage is added after sleeping, so simultaneous calls can overcommit the remaining allowance; use sequential calls when the cumulative allowance must hold. `total_seconds` limits this tool's explicit sleeps, not coding execution time or the native completion wait of a delegate.

## MCP servers (steering and external systems)

`[mcp_servers.<name>]` in `scaffold.toml`, with `McpServerConfig` in `config.py`. These are not components. Any stdio MCP server becomes a set of tools for the agents whose `mcp_servers` list names it. A channel such as the demo's Slack integration normally needs no scaffold code. Automatic delivery additionally uses `[runtime.steering]`; exposing read tools alone does not ingest messages.

- `command`, `args` and `timeout_seconds` start the server.
- The stdio transport supplies a minimal process environment including `PATH` and `HOME`. Use `inherit_env` to list additional variables to copy from the run when present. Explicit `env` entries take precedence. Their `${VAR}` references require a nonempty run variable and raise `InvalidDropInError` if it is missing. Errors report variable names only.
- Restrict a server with its own settings, as the demo does with `SLACK_MCP_ADD_MESSAGE_TOOL`, rather than trusting the persona to stay within limits.

## Gates (`Gate`)

`gates.py`, registry `GATES`. Built-ins: `command`, `llm_judge`.

- **`evaluate(ctx: GateContext) -> GateResult`** decides whether the phase may end. Don't override `check`: it calls `evaluate` and records the result as an `evaluator` observation.
- **`GateContext`** carries:
  - `run`, the `RunContext`;
  - `drop_in`;
  - `reviewer`, the SDK-neutral `GateReviewer` providing `judge` for gates that ask a model;
  - `phase` and `iteration`;
  - `last_output`, the orchestrator's final output for the iteration.
- **`GateResult`** has:
  - `passed`;
  - `feedback`, which is inserted into the continue prompt when the gate fails;
  - an optional `next_prompt`, which replaces the continue prompt.

  Cap long feedback, as `command` does with `MAX_FEEDBACK_CHARS`.
- **A judgment gate uses an isolated reviewer.** `llm_judge` calls `ctx.reviewer.judge(...)`, which is the run’s `IsolatedReviewer`. Each review runs a fresh `CustomAgent` with no session. It sees the rubric and the evidence the gate assembles, and checks the work with the scaffold tools the gate names. A new judgment gate also calls `judge`, rather than an SDK, so gates stay SDK-neutral.
- **`tools`** lists the scaffold tools a gate's checks call, by declared name. The scaffold builds them along with the agents' tools. The default is none; `llm_judge` returns its `tools` option (`read_file` and `list_files` unless declared).
- **`validate_tools(tools)`** runs in the composition root after tools are built and before the runtime is
  constructed. The default does nothing; `llm_judge` rejects unsafe tools in blind mode at assembly time.
- **A gate's definition comes from the drop-in,** never from files the agents can edit. That is what lets a gate judge the agents' work.
- **Declare** it under `[gates.<name>]` and list it in a phase's `gates`.

### Blind `llm_judge` evidence policy

### `llm_judge` panels

`models` (default empty) turns one judge into a panel: `LlmJudgeGate.review` calls `judge(..., model=m)` once per
listed model, concurrently and with identical rubric, evidence, tools and turn limit, through `judge_panel`. Names
must be distinct and non-empty. The panel passes when a strict majority of reviewers pass (2 of 3). Its feedback
states the count and then every review in full, numbered `Reviewer 1..n` in `models` order without model names; its
`next_prompt` is always `None`. A reviewer whose call raises counts against acceptance and is reported as not
completed; if every reviewer raises, the first error propagates as for one judge, and cancellation always
propagates. `review` returns the verdict's fields and one record per reviewer (`reviewer`, `model`, `completed`,
`passed`; empty for one judge), so a gate subclass can archive which model wrote which review. `crux_scaffold probe
--drop-in` probes every panel model named in the drop-in's gates as well as the run model.

Ordinary judging is unchanged: `rubric`, `inspect`, `tools` and `max_turns` work as before. `blind` defaults to
false. With `blind = true`, `artifacts` must be a nonempty alias-to-workspace-path mapping and `inspect` must be
empty. Artifact sources must be relative file paths without `..`; aliases must match
`[A-Za-z0-9][A-Za-z0-9_.-]*`. `artifacts` is rejected outside blind mode. Unknown options remain errors.

Each evaluation creates a new `ReviewWorkspace.snapshot` from those exact files, using descriptor-relative opens
with no symlink following at the workspace root or in any source component. Only regular files up to 32 MiB each
are accepted. Missing or
inaccessible submissions fail the gate with an alias-only error, without a model call. The snapshot holds bytes in
memory, so later source edits cannot change that review's evidence. No original path, timestamp or directory tree
is exposed. `read_file` and `read_bytes` accept exact aliases; `list_files(".")` returns only aliases. Other reads,
directory listings, path resolution, writes and shell commands fail. Errors do not echo physical paths.

The gate sends only the fixed rubric and sorted alias list to `reviewer.judge`, passing the snapshot as
`review_workspace`. Only exact built-in `read_file`, `list_files` and `read_pdf` implementations are allowed;
subclasses and custom commands cannot bypass the boundary. Those tools can have declared names, which must also
be neutral. A fresh reviewer agent uses no session, delegate, MCP server, standing context or context strategy.
It has the neutral agent name `judge`; the operator-facing workflow and ledger still identify `judge:<gate>`.
Each model call counts, including calls before turn exhaustion, and `Gate.check` records the reviewer-authored
structured result as an evaluator observation. Previous verdicts never return to the next reviewer.

The drop-in supplies the rubric, artifact selection and anonymized contents, including any acceptance threshold.
Do not permit author conversations, plans/logs, previous reviews, expected scores or revision cues. This policy
restricts evidence access; it does not remove identifying text or labels inside an explicitly permitted artifact.
Read-only verification compares permitted text/data and PDF text/figures; blind mode does not execute submitted
code or provide an unsandboxed command tool. Exercise the real runtime with the configured formats and rubric
before a research run; automated tests must stay offline.

## Loops (`Loop`)

`loop.py`, registry `LOOPS`. Built-in: `phased`.

First try adding phases, gates, continue prompts and `interval_seconds` to `phased` (`PhaseConfig` in `config.py`). A new loop is for a different control flow, not a different sequence of prompts.

A drop-in always declares its `[loop]`; there is no default. Every phase names its `continue_prompt`, a `string.Template` with `$phase`, `$iteration` and `$feedback`.

`PhaseConfig.max_iterations` accepts a positive integer (default 1) or the string
`"unlimited"`. The latter skips iteration exhaustion while retaining budget checks.
`AgentConfig.max_turns` (default 30), `RuntimeConfig.max_turns` (default 50),
and `JudgeOptions.max_turns` (default 20) accept the same `CountLimit` type.
`count_limit` maps `"unlimited"` to `None` for the SDK's native unbounded runner.
`Agent.as_tool` treats `None` as its default 10 turns, so unlimited delegates receive
`sys.maxsize` instead.
Existing numeric defaults are preserved. These settings do not disable budget
checks or delegation policies. A resource-driven drop-in must additionally monitor
in-flight work if it disables turn limits; `phased` only checks between iterations.

- It is constructed with the declared `gates` as a dependency. `run(workflow, drop_in, ctx, state, store) -> LoopOutcome` receives the run’s `Workflow` as its first argument. `workflow.run(prompt, workflow=…)` admits the PI conversation, executes the orchestrator and returns an incomplete outcome while delegate results are uncollected, so gates wait for collection. A turn that fails or is cancelled stops delegated work before the error reaches the loop; a custom loop can cancel a turn and then start another phase in the same run. `workflow.reviewer` is the gate reviewer.
- **Resumable:**
  - keep progress in `RunState`;
  - call `store.save(state)` after every iteration, so a restarted scaffold resumes where it stopped;
  - an iteration interrupted by a stop reruns.
- **Bounded:**
  - `await ctx.refresh_resources()` then check `ctx.budget_exhausted()` before each iteration;
  - return `budget_exhausted` or `iterations_exhausted` instead of running on. The CLI exits 3 for both.
- **Traced:** wrap each iteration in `ctx.telemetry.trace(...)`, one trace per iteration.
- **Inspectable:** `describe()` returns the lines that `check` prints.

## Context strategies (`ContextStrategy`)

`context_strategies.py`, registry `CONTEXT_STRATEGIES`. Built-ins: `persistent`, `trim_recent`, `compaction`.

- **`session(session_id, ctx: RunContext)`** returns the orchestrator's durable conversation store. The default is SQLite in `ctx.state_dir`, which survives restarts.
- **`select(items)`** synchronously selects conversation history. **`async select_for_call(items, *, ctx, session_id, request_context, agent, model_provider, prepare_input, research_context, prepare_request=None)`** defaults to `select`; the runtime awaits it before each orchestrator and delegate model call, including tool continuations. It receives the run context, a session ID only for the orchestrator, the fixed/dynamic `request_context` for token estimation, the calling `agent` and configured `model_provider`, `prepare_input` for cache formatting, a `research_context` reader, and optional `prepare_request` to render candidate history exactly as ordinary inference will. The renderer must not mutate history; it reads the mutable request context so estimates include post-summary refreshes. The compaction strategy owns the ordinary model call, its telemetry/accounting, and refreshing research/resources in `request_context` before validating and saving a checkpoint. The strategy resolves string model names through that provider only when generating a summary. Isolated judges use their own evidence. Neither hook changes stored history.
- **`persistent`** sends the whole durable history; **`trim_recent`** (`max_items`, default 200) trims at user boundaries and preserves complete tool-call sequences even over the limit.
- **`compaction`** summarizes older PI history through the run's configured model, provider and reasoning effort using ordinary inference, with tools disabled. Delegates keep their independent brief/history. It triggers only at the estimated token threshold, regardless of item count. `context_window_tokens` (128,000) reserves 10% headroom; optional `trigger_tokens` lowers the trigger to `min(trigger_tokens, floor(0.9 * context_window_tokens))`. The estimate uses serialized UTF-8 bytes divided by four for text and a configurable `image_tokens` allowance (4,096) for each typed image, independent of base64/URL/file-reference size. It includes the rendered input (summary, retained history, refreshed research/resources, pinned steering and cache markers), fixed instructions and function/MCP schemas. This bounds the complete estimate, not provider tokenization; image costs and provider serialization vary. Set the window to the selected model's supported size. `keep_recent_items` (20) is a soft retention target: cuts preserve complete exchanges, including parallel tool calls/results and their reasoning. Oversized recent exchanges are summarized too, including the final completed batch when necessary. After each summary and context refresh, the entire request must fall strictly below the token trigger before the checkpoint is saved; otherwise the strategy advances to a later complete boundary. Each retry covers new original history, bounding the loop.
- Summary requests are independently bounded. Start with a combined budget of `floor(0.9 * context_window_tokens)`. The output ceiling is `summary_max_tokens` (32,768 by default) or a lower agent `max_tokens`; configure it within the selected model/route output limit, which is not discovered automatically. Reserve `min(output_ceiling, 8192, max(1, context_window_tokens // 10))` tokens when selecting complete exchanges. After formatting instructions, history, previous handoff and `COMPACTION_PROMPT`, give each chunk `min(output_ceiling, combined_budget - estimated_input_tokens)` output tokens, including reasoning. Smaller chunks can use more output capacity while preserving the 10% headroom. The ordinary trigger does not limit this separate budget. Large prefixes use a rolling handoff; each successful call is traced and metered with its actual settings. Recognized provider context overflows and local `RequestSizeExceededError` halve the rejected input estimate (strictly reducing the input budget) and reduce the combined budget to at most that new input budget plus the original output reserve. Both reductions persist for the remaining chunks in that fold. Unrelated errors propagate; a single exchange that cannot fit raises `ContextLimitExceededError`. The prompt requests concise summaries; output truncation is not detected or retried.
- A local compaction checkpoint stores a plain-text summary, covered-history count and prefix hash atomically outside the conversation table. Matching history resumes with the summary plus uncovered exchanges; a changed prefix invalidates the checkpoint. SQLite retains the original history. Provider failures, empty summaries and requests that cannot fit leave the previous checkpoint intact and stop the call. Irreducible instructions, tools, pinned input or an oversized final summary cannot silently bypass the threshold. Fixed instructions and fresh `PLAN.md`/resource context are assembled independently on the next request. The summary prompt is reused from [Codex rust-v0.159.2](https://github.com/openai/codex/blob/ff6aec96948b70d94983af2641a6b67c94faeff5/codex-rs/prompts/templates/compact/prompt.md). Summary calls reach telemetry and the usage ledger under `compaction:<agent>`, including cache/reasoning counts; they do not recursively invoke context selection.
- **Item options:** `max_items` belongs only to `trim_recent`. Compaction rejects both `max_items` and the obsolete `trigger_items`; remove these keys when migrating existing drop-ins.
- Context strategies no longer inject instructions or state. The former `inject_standing_context` hook is removed; custom strategies implement history selection/session behavior only.
- **Sources:** `StandingContextOptions.context` names required drop-in-relative static files; `workspace_context` names optional workspace-relative current summaries. `context_max_chars` (32,000) and `workspace_context_max_chars` (8,000) independently bound file text including labels/notices, minimum 200. `DropInDirectory.standing_context(spec)` reads static files; `research_context(spec)` reads bounded current files with source/mtime, missing/truncated notices and path confinement. `instructions(agent)` joins persona and static text. The composition root caches static instructions and refreshes research context. Existing sources are placeholder-checked at launch.
- **Selection telemetry** is emitted by the runtime as a `context:select` span after legacy snapshots are removed and newly delivered steering is placed in durable history order, before cache markers, pinned steering replay and temporary research/resource status. Its input contains `agent`, `strategy`, `max_items` (null when inapplicable) and `items_before`; output contains `items_selected`, `items_dropped`, `retained_positions`. Positions are zero-based indices into the pre-selection input in selected order; a newly constructed item has a null position. Dropped counts refer to original input objects not retained. This logs no message bodies, no estimated/billed tokens and no additional generation. No-op selections are recorded too. Parent traces provide the workflow identity; blind judges and coding harnesses do not use this selector. The current user task can subsequently be moved into the refreshed trailing message; this event describes strategy selection, not the fully assembled provider request. Static instructions and current research files are loaded outside conversation selection.
- **Strategies use the runtime's types.** Items and `Session` are OpenAI Agents SDK types today, so a strategy targets the `openai-agents` runtime. A second runtime decides whether to adapt them or to take strategies of its own.

## Coding agents (`CodingAgentAdapter`)

Register a subclass of `crux_scaffold.coding_agent_adapter.CodingAgentAdapter` to implement a backend. The existing extension import `crux_scaffold.coding_agents.CodingAgent` aliases this base. The configured participant `crux_scaffold.coding_agent.CodingAgent` binds an adapter to the run and implements `run(conversation)`.

`coding_agents.py`, registry `CODING_AGENTS`. Built-in: `codex`.

- **`Options`** subclasses `CodingAgentOptions`, whose base has `description`, `system_prompt`, `context`, `workspace_context`, `context_max_chars` and `workspace_context_max_chars`. The model and effort are not options: use `ctx.model` and `ctx.reasoning_effort`. `codex` requires `system_prompt`, gives Codex a 1M-token context window (`CONTEXT_WINDOW_TOKENS`) and turns off Codex's own loading of the workspace's `AGENTS.md`, since standing context arrives through `context`.
- **The constructor** accepts `developer_instructions: str | Callable[[], str]`, `research_context: Callable[[], str]` and `system_prompt: str` (all default empty). The composition root supplies fixed static instructions, a callback for this agent's dynamic state, and the text of the `system_prompt` file, read once at assembly. A non-empty `system_prompt` replaces the harness's built-in system prompt; `codex` passes it as `base_instructions`. Keep other dependencies optional for tests.
- **`execute(brief, ctx) -> CodingResult`** runs one fresh brief. Do not override `run`: it refreshes and prefixes research context and the run's resource status (`ctx.budget_status()`, as of dispatch) to the task, traces the actual instructions/brief, resets the brief's usage counters and calls `execute`. Its summary generation has zero usage so child increments are never priced twice. `run` also sets `last_activity` at the start; implementations update it as events arrive. The coding harness owns subsequent model context; the scaffold does not inject on its internal calls.
- **`report_usage(total, ctx, *, request=None)`** must be called as each internal model call finishes, with the brief's cumulative `TokenUsage` and optional request identifiers. It exports a finished `<worker>:usage` generation and adds only the increment to `ctx.usage` immediately, retaining cache read/write and reasoning details. It updates the execution's private cumulative checkpoint, ignores duplicate or stale counters, and resets for each new brief. Request counts track accepted usage increments. `run` reconciles a returned result or a failed/cancelled brief's `usage_so_far` at exit, exporting only usage not already reported. Single-call extensions that only return a result, or older extensions that set partial `usage_so_far`, remain accounted for. Multi-call implementations must report each call while running; waiting until the brief ends defeats live accounting.
- **Transient provider failures continue the brief.** `codex` always sets `request_max_retries = 10` and `stream_max_retries = 10` on the selected native provider (`model_providers.crux-openai.*` or `model_providers.crux-compatible.*`); these limits are hardcoded, not drop-in options. `stream_idle_timeout_ms` overrides the compatible provider only when declared; its default is 300 000 ms. When a turn still fails, `codex` classifies the failure by the turn's structured `codexErrorInfo`: rate limits, overload, internal server errors, connection and stream failures, and exhausted retries are transient when any HTTP status they carry is 408, 409, 429 or 5xx. Codex reports a stream it gave up retrying as `other`, so `other` counts as transient when Codex sent a will-retry error notification during the turn, and then takes that notification's kind. Auth, context-window, usage-limit, policy, sandbox and other request errors are never retried. A transient failure waits the next entry of `turn_retry_backoff_seconds` (default `[60, 300]`; the last entry repeats) through `ctx.sleep`, records a `codex:turn_retry` span, and starts another turn on the same thread with one factual continuation message, up to `turn_retries` (default 2) times. Usage stays the thread's latest cumulative total. A brief that still fails reports the error kind, the number of turn attempts, the last error message and Codex's last message, if any, in `final_response`.
- **Cancelling a brief stops the harness.** On cancellation `codex` asks the app-server to interrupt the turn and keeps consuming notifications until the turn stops (best effort, bounded together by `INTERRUPT_SECONDS`), then closes the client. Codex can emit completed-response usage only during interruption; those increments must be accounted for before closing the stream. The bounded stop and client close run to completion even if cancellation repeats. A cancellation during backoff skips the interrupt, since that turn has ended. It never signals process groups, which the app-server may share with the scaffold. Native sandbox helpers can outlive an interrupted turn; service-level cgroup cleanup remains necessary for those descendants.
- **`CodingResult`**:
  - Report `usage` as OpenAI counts it: cache reads and writes are included in `input_tokens`, and reasoning in `output_tokens`. Telemetry splits these into exclusive buckets.
  - Set `completed=False` when the brief failed. Put the error in `final_response` so the calling agent sees it and can tell a provider failure from a problem with the task.
- **Long turns stream progress.** Send each finished step as `ctx.telemetry.record(...)` while the turn runs, as `codex` does with each item.
- **Reasoning fields stay distinct.** `codex:reasoning` outputs the item `id`, returned `summary` and returned `content`. A content-only response must not disappear because its summary is empty; neither field is synthesized from encrypted state or treated as a token count.
- **Usage updates are cumulative snapshots.** Every native token-usage notification emits a non-generation `codex:usage` span. Input identifies `thread_id` and `turn_id`; output keeps the native SDK's `last` and cumulative `total` counters with their original camelCase field names. Input counts include cache reads/writes and output includes reasoning. These spans have no priced usage details. `codex` also passes the cumulative total to `report_usage`, which creates a priced child generation only when counters advance. The latest cumulative total spans retry turns on the same thread; neither retries nor repeated snapshots rebook earlier usage.
- **Sandboxing is the coding agent's own,** declared in its options, such as `codex`'s `sandbox`.
- **Codex provider selection** comes from `ctx.env`: `CRUX_CODEX_BASE_URL` enables a compatible Responses endpoint and `CRUX_CODEX_API_KEY_ENV` names its credential (default `OPENAI_API_KEY`). The client receives the run environment and uses command-based authentication; a compatible provider skips OpenAI login. Model and effort remain `ctx.model` and `ctx.reasoning_effort`. EC2 provisioning derives these variables from `[runtime.model_provider]`; CLI operators set them explicitly. Codex cannot forward `extra_body`; OpenRouter routing rules require a matching preset referenced in the run's model, such as `google/gemini-4-argon@preset/vertex-only`.
- **Hosted web search is disabled.** Codex receives `web_search = "disabled"` for both OpenAI and compatible providers, including provisioning probes. This avoids unsupported combinations of hosted search and function tools; shell and other function tools remain available.
- **Declare** it under `[coding_agents.<name>]` and list it in an agent's `delegates`. The runtime exposes it as a tool that takes one `brief` argument.
- **Background execution** is an option of the `openai-agents` runtime. `CodingAgentAdapter.run` and `execute` still run one brief to completion; the runtime owns the task and exposes result retrieval to callers.

- **Delegation limits apply at the runtime boundary.** One coding-worker brief occupies one slot and adds one depth edge. Native subagents inside its coding harness do not consume additional scaffold slots or depth. A coding-agent implementation does not acquire a second slot in `execute` or `run`.

## OpenAI Agents SDK integration

`OpenAIAgentsRuntime` in `openai_agents_sdk/openai_agents_runtime.py` runs agents directly on the OpenAI Agents SDK, without a runtime base class, registry or `Assembly` object. The composition root constructs its concrete dependencies:

| Class | Responsibility |
|---|---|
| `RuntimeConfig`, `ModelProvider` | Strict runtime and provider configuration. `[runtime].type` is removed; `[context].type` still selects persistent history, trimming or compaction. |
| `ModelConnection` | Provider clients, per-model overrides, request-size limits, reasoning settings and transient retries. |
| `ScaffoldConnectionManager` | Model client and MCP connection lifecycle, filtered Slack reads, steering startup and cleanup. |
| `SdkToolAdapter` | Convert scaffold tools and coding delegates into SDK tool definitions, validate calls and translate results. |
| `CodingAgent` | Implements `Agent.run` through the registered `CodingAgentAdapter`. The task mailbox identifies the native thread, usage checkpoint, and reply channel. |
| `CustomAgent` | Implements `Agent.run(conversation) -> AgentOutcome` for the configured orchestrator and research participants. Look up an executable participant with `runtime.inventory[name]`. The existing `inventory.agents` mapping exposes SDK bindings for inspection. |
| `AgentContext` | Select conversation history for inference and render the current task, tool permissions, pinned mail and fresh run state. Compaction sizes the same rendered request. |
| `ConversationHistory` | Read original typed SDK session items. Admit mailbox envelopes to that session before acknowledging delivery, including recovery after a failed receipt. |
| `Delegates` | Own interactive delegate mailboxes, scheduling, restart recovery and shutdown for the run. Bind the caller’s dispatch and reporting tools with `tools_for(name)`. |
| `AgentInventory` | Retain assembled SDK agents and bind their tools and delegates in dependency order. Its read-only `agent_configs` index distinguishes `CustomAgentConfig` and `CodingAgentConfig`. `permitted_tools(name)` returns that participant's ordered grants using the run's shared tool instances. Its static `create_agent` factory constructs an agent without registering it. |
| `DelegationLimiter` | Share capacity, suspend nested callers and reacquire slots before continuing. |
| `CodingTasks` | Run, inspect, collect, drain and cancel background coding work. |
| `IsolatedReviewer` | Run each gate review as a fresh `CustomAgent` with no session, charged to the run's usage. |
| `Workflow` | Bind the orchestrator, conversation admission, outstanding-result check, reviewer and shutdown for the loop. `Scaffold.workflow` is the instance passed to `Loop.run`. |
| `OpenAIAgentsRuntime` | Admit orchestrator conversations, refresh model input and bind participant sessions and mailboxes. |

Explore the [interactive architecture diagram](openai-agents-sdk.html) or [open the PNG](openai-agents-sdk.png).

The runtime exposes its assembled agents through `runtime.inventory.agents` and
their connection lifecycle through `runtime.inventory.connections`. The scaffold's
tool registry selects and constructs SDK-neutral tools; `SdkToolAdapter` translates
those tools for SDK invocation. These collaborators live in the matching
`agent_inventory.py`, `scaffold_connection_manager.py` and `sdk_tool_adapter.py`
modules under `openai_agents_sdk/`.

`scaffold.py` supplies stable `instructions(agent_name)` and refreshed `research_context(agent_name)` callbacks. Generated setup is scoped to each agent's capabilities. Current workflow, gate outcomes, remaining rest and bounded research files are refreshed at every model boundary, independently of conversation selection.

To drive turns directly, as tests and verification scripts do, open `async with scaffold.resources():` and call `scaffold.workflow.run(prompt, workflow=…)` or `scaffold.reviewer.judge(...)`. `runtime_overrides={"models": ...}` supplies scripted test models through `ModelConnection`. The module-level `probe_model(env, prompt, telemetry, *, model_provider)` makes a traced provisioning call using the same provider configuration, without assembling a runtime. Provisioning ignores steering and unresolved operator placeholders; `check` and `run` require prepared inputs.

| Runtime method | Contract |
|---|---|
| `conversation(prompt, workflow)` | Async context manager admitting one orchestrator turn: deduplicate the pending input after a restart, scope SDK tracing, and map a rejected provider request to `ModelRequestError`. |
| `describe()` | Build and describe the configured provider, agents and tools without model calls. |
| `coding_status()` | Report running, uncollected or unreported cancelled coding work for the orchestrator's dynamic context. |

**The behavior the rest of the scaffold relies on:**

- **Agents.**
  - Build one agent per `[agents.<name>]`, with instructions supplied by the constructor's `instructions(name)` callback on each model call.
  - Every agent uses `ctx.model` and `ctx.reasoning_effort`. A drop-in cannot set a model, so runs differ in model only by `CRUX_MODEL`.
- **Tools.**
  - Expose each `Tool` with its `Arguments` schema.
  - Validate the model's arguments and call `invoke`.
  - Return a `ToolError` or validation error to the model as text.
- **Delegates.**
  - A delegated agent or coding agent is a tool whose call starts from a fresh context holding only the caller's brief.
  - A coding agent is called through `CodingAgentAdapter.run`.
  - Wrap the entire delegated invocation in `async with delegation.slot()`, including SDK execution, coding-worker execution and error handling. `DelegationLimiter` owns the run's shared capacity and propagates nested call identity through task-local context. Blocking callers must await their children inside the scope. Independently scheduled background workers acquire `delegation.slot(background=True)` inside their task, covering the complete worker execution without suspending their continuing caller. Result waits use the same internal suspension context so a one-slot parent can await its worker. Own, drain and cancel background tasks through `CodingTasks` and the scaffold's run scope; do not suppress cancellation.
- **MCP servers.** Start each server an agent lists, with the environment from `McpServerConfig.resolved_env`.
- **Context.** The existing `_select_input` filter removes known legacy standing snapshots, cuts the orchestrator's history at its latest successful `restart_context` call (`context_strategies.since_restart`: the last exchange boundary at or before the call, keeping that response's tool pairs and every earlier operator steering envelope; a refused call cuts nothing), awaits `context_strategy.select_for_call`, then assembles a fresh user tail from the `research_context` callback, `ctx.budget_status()` and any transport warning. The first call moves the trailing user task into that tail once; tool continuations retain the raw task and complete exchanges, refreshing only the state. SDK sessions persist the original raw input and output, not filter additions. The SDK input sequence identifies the current task: a new run ends with a user message, while tool continuations end with tool results. Retried operator steering envelopes remain historical instructions, not a new task. A separate `pending-turn-<agent-hash>.json` input-admission record stores the phase, task hash and original history offset before the SDK writes a new task. On retry, an exact task at that offset is reused by passing empty new input; any stored tool progress remains available. The record survives exceptions/cancellation and clears on a normal runtime return, including a turn-limit outcome. This prevents duplicate input across interrupted runtime calls; it does not provide exactly-once tool execution or cover failures after the runtime returns to gates. Never infer duplicates merely from repeated text. Never reorder or drop tool pairs or real historical user messages to deduplicate text. Judges use a separate cache-only filter without shared run state.
- **Usage.** Add every model call's tokens to `ctx.usage` under the agent's name, so the budget holds.
- **Reasoning summaries.** The built-in runtime and Codex coding-agent turns set the reasoning-summary option to `auto`, selecting the most detailed summarizer available for the model. Returned summaries are present in the SDK response spans or `codex:reasoning` observations; these are summaries, not private chain-of-thought, and availability depends on the model/provider.
- **Tracing.** When `telemetry.sdk_tracing` is true, export SDK spans through OpenTelemetry. Use the native OpenInference input/output payloads, invocation parameters, tool schemas, usage and nesting; do not duplicate them with a scaffold trace processor. Responses instructions appear in invocation parameters and the response output; Chat Completions instructions appear in its input messages. Keep each span under OpenTelemetry's 128-attribute limit (see the README's Tracing section).

### Model providers in `openai-agents`

The runtime configuration’s `model_provider` field configures the SDK's `OpenAIProvider`; this is not another component registry. `ModelProvider` is a strict, frozen Pydantic model, independent of the generic component `Options` class. Keeping the provider inside the runtime preserves the SDK boundary and reuses the existing loop, tools, MCP, delegates and context strategy. Omitting `[runtime.model_provider]` uses direct OpenAI with the Responses API; declaring the table requires explicit `type` and `api` values.

| `[runtime.model_provider]` key | Contract |
|---|---|
| `type` | Required: `openai` or `openai-compatible`. OpenAI keeps the existing Responses behavior. |
| `api` | Required: `responses` or `chat-completions`; direct `openai` requires `responses`. |
| `base_url` | Required URL for a compatible provider. |
| `api_key_env` | Credential variable name, default `OPENAI_API_KEY`. Resolve from `RunContext.env`, never embed the value in TOML. |
| `extra_body` | Provider-specific request fields, such as OpenRouter's `provider.only` and `allow_fallbacks`. Cannot replace the run model, input, tools, reasoning, or session settings. Never put credentials here. |
| `max_request_bytes` | Optional positive integer. Reject serialized HTTP bodies larger than this many bytes before transport; equality is allowed. Omitted means no byte limit. Available for both provider types. |

All agents and judges share one configured provider/client, which closes when the runtime exits, including failed MCP startup. `CRUX_MODEL` and `CRUX_REASONING_EFFORT` remain the sole model and effort settings. The compatible Responses path disables server storage, requests encrypted reasoning for local replay, and preserves raw usage. The Chat Completions adapter sends reasoning effort without Responses-only summary/include options. Coding-agent SDK configuration remains the coding agent's responsibility.

For OpenRouter settings shared with native Codex workers, use a model preset in `CRUX_MODEL`. The Carbon research harnesses use `google/gemini-4-carbon@preset/ai-studio-priority`; OpenRouter supplies the provider route, output budget and service tier from that preset. Ordinary requests keep those parameters out of the request so they do not override the preset. Compaction deliberately supplies a per-chunk output allowance bounded by `summary_max_tokens`; configure that ceiling for the preset's provider route. See [configuration](../configuration.md#model-providers-and-gcp-hosted-argon) for its required settings.

When `max_request_bytes` is set, a request hook on the shared HTTP client measures the complete serialized body, including UTF-8 text, tool schemas/results, images, encrypted reasoning and `extra_body`. It covers PI, SDK delegates, judges, compaction and probes, independently of token-based context selection. A rejection raises `RequestSizeExceededError` with the actual and permitted byte counts, without request content or credentials. Neither the client nor the runner retries it. Background delegates use their existing failed-result reporting to the PI; a rejection in the PI or judge propagates through the existing error path. The compactor retries smaller complete prefixes and stops with `ContextLimitExceededError` when none fit. There is no automatic rewrite of ordinary PI or judge requests. Native Codex requests use a separate client and are unaffected.

The limit measures the body sent to the configured endpoint. A proxy such as OpenRouter can transform it before forwarding, so choose a conservative limit for the actual provider route; a downstream size rejection is still possible. Provider/model lookup will replace this temporary configuration under [AE-316](https://linear.app/agent-evals/issue/AE-316/move-model-specific-configurations-into-configuration-maps-queried-at).

For an `openai-compatible` provider at `openrouter.ai` and an `anthropic/` model (also `~anthropic/` aliases and `@preset/...` suffixes), the runtime normalizes retained user/developer/system text and textual function results into content blocks and adds `prompt_cache_breakpoint = {mode = "explicit"}`. OpenRouter converts this to Anthropic's five-minute `cache_control` on both supported APIs. The fixed instructions move from the top-level string into one request-only developer message, which can carry a marker on both APIs. Up to two markers cover that instruction block (even with no retained history) and the latest retained text block. This gives a reusable instruction prefix and a boundary that advances with conversation history before the replaced research/resource-status tail. Cache hits still require stable prefixes, sufficient tokens and a live cache entry.

Markers are applied after context selection on copies of the request items/content blocks; never mutate session or context-strategy items. The request-only instruction message and dynamic snapshots are never saved to the session or compaction; legacy detection accepts both string and typed-text content. Signed reasoning, tool-call IDs and non-text content are preserved. Empty text cannot be a breakpoint. If an extension supplies any explicit `prompt_cache_breakpoint`, its placement takes precedence and the runtime adds no markers, avoiding Anthropic's four-breakpoint limit. Isolated judges use a cache-only input filter, without context selection or run metadata. Probes and coding-agent SDKs are unaffected. Other models/endpoints receive no automatic markers. Top-level automatic `cache_control` is unnecessary for this layout and can write the volatile tail on every request.

The [Google Argon smoke test drop-in](../run-harness/google-argon-smoke-test/scaffold.toml) configures OpenRouter with a Vertex-only route. The operator must separately configure Vertex BYOK and disable shared-capacity fallback on that account, then verify the actual response's billing/provider evidence.

### Model-call retries

`openai-agents` sets the SDK's runner-managed retry (`ModelSettings.retry`) on every agent, judge and probe, because an exception from a model call ends the iteration and cancels its running coding agents. `TRANSIENT_FAILURES` retries 408, 409, 429 and 5xx responses, network errors and timeouts, provider retry advice, and responses the provider ends early, such as a content-filter cutoff. It does not retry other request errors or a response that ran out of output tokens. `MODEL_RETRIES` (8) sets the retries per call, backing off from 2 to 60 seconds; it is a constant rather than an option because it is rarely worth tuning. Retries resend the same request to the same provider route, which is safe because these requests are stateless (`store = false`, no `previous_response_id`).

### Optional background coding

`[runtime] background_coding = true` enables background coding delegates in `openai-agents`; the default is `false`, retaining the synchronous delegation contract. It does not change ordinary SDK-agent delegates.

- Calling a coding delegate, such as `engineer(brief)`, starts `CodingAgentAdapter.run` in an asynchronous task and returns its running status. The worker continues while the caller uses other tools, including `rest`.
- Every agent that can delegate to `engineer` also receives the generated `engineer_result` tool. Concurrent collectors claim a completed result once. Its required boolean `wait` selects an immediate status/result check (`false`) or an await of the result (`true`). A native wait needs no repeated model calls and does not use `rest` allowance. `[runtime] coding_result_wait_seconds` (default 1800, or `"unlimited"`) bounds each `wait=true`; when it elapses the tool returns a running status (start time, age, seconds since `last_activity`) and the brief keeps running. A wait never awaits the task itself, so cancelling the waiting call never cancels the brief.
- There is one outstanding task per declared coding-agent name across all callers. A second start is rejected until the first result is collected, including when the worker has already finished. The refusal says whether the worker is still running, and since when. The result is shared across callers and collection releases the slot for another brief.
- Generated result-tool names must not conflict with other tools or delegates. Declared-name conflicts are rejected while assembling; MCP tool-name conflicts are checked when connecting the servers. Both checks happen before any model call.
- Before `Workflow.invoke` returns normally or because `max_turns` was reached, it awaits every outstanding coding task, appends uncollected outputs to `AgentOutcome.final_output`, and records them in the existing PI session with the prefix `Scaffold coding completion report`, preserving completed results for the next iteration or restart. Thus phase gates and the loop's state/usage save run after the work finishes. Finishing the PI's response does not detach a worker; persisting completed results does not resume pending tasks.
- On exceptions or cancellation, the runtime cancels and awaits running tasks; finished results stay collectable. It remembers each cancelled brief's start and cancellation times: the next `<name>_result` reports that the brief was cancelled and its worker stopped, and that partial changes may be in the workspace; a new brief for that name reports it in its start status instead. `coding_status()` lists running, uncollected and unreported cancelled briefs for the orchestrator's research context, so a compacted conversation does not lose track of them. Background tasks are ephemeral: there is no durable job registry, restart attachment, or recovery contract.
- Coding usage and progress keep the existing `CodingAgentAdapter.run` telemetry/ledger path. Waiting imposes no cumulative coding wall-time limit; the loop still checks its token budget between iterations.

The one-task-per-name rule applies alongside the [delegation policy](#delegation-policy-delegation). Background workers share its run-wide capacity for their full execution, including when a caller leaves results uncollected. Completed, uncollected results occupy no execution capacity. Native subagents inside a coding harness are excluded. With `[runtime.steering]`, `rest` can wake for pending messages; native result waits still await the coding task without interrupting it. See the [runtime delivery contract](#runtime-delivery-contract).

### Delegation policy (`[delegation]`)

`DelegationConfig` in `config.py` extends the existing configuration and runtime contracts; it is not another registered component. Both options default to `None` (unlimited) and reject unknown keys, booleans, strings and floats:

| Option | Contract |
|---|---|
| `max_concurrent` | Positive integer limiting active delegated invocations across every caller in one scaffold runtime. The orchestrator is excluded. Calls queue in memory when full; queued calls occupy no slots. A delegated SDK parent is suspended while nested delegates run, then reacquires capacity before returning to its own work. Parallel children share this suspension; no child can resume the parent while another child is still pending. Slots are released on success, error, cancellation and timeout. |
| `max_depth` | Nonnegative integer bounding delegate edges: root depth 0, a direct delegate depth 1, its delegate depth 2. Coding workers are leaves; their native subagents are excluded. Zero forbids all declared delegation. |

Validation reuses `delegation_order` after reference and cycle checks. It computes the longest path through every declared agent, including disconnected agents and coding-worker leaves, and raises `InvalidDropInError` with an offending path before runtime construction or any model call. For the declared acyclic graph, this covers every permitted runtime path; the runtime must expose only declared delegates. An extension introducing paths outside that graph must enforce the numeric depth limit for those paths itself.

Capacity is shared for the lifetime of the runtime, across callers and loop iterations, and is not persisted across restarts or coordinated across separate scaffold processes. This policy limits scaffold delegation, not ordinary tools or the internal fan-out of a coding harness. Stalled-work diagnosis, durable jobs and recovery are separate capabilities.

## Telemetry (`Telemetry`)

`telemetry.py`. Implementations: `LangfuseTelemetry` and `NullTelemetry`. Telemetry is not a registry: `telemetry_from_env` chooses the backend from the environment. A new backend implements the ABC and is chosen there.

- **`trace(name, metadata)`** opens a new trace in the run's session. Observations made inside it nest under it.
- **`record(name, kind, input, output)`** sends a finished observation immediately.
- **`generation(name, model, input)`** wraps a long model call. Set `output` and `usage` on the outcome it yields before it ends.
- **`flush()`** is called when the run ends, whether it completed, failed or was stopped.
- **`sdk_tracing`** tells the runtime whether to export its SDK's spans.

Langfuse v4 stores each observation once, when it ends, so keep observations short and send progress as it happens. An observation still open when the scaffold is stopped is sent with level `WARNING`. Usage goes to Langfuse as exclusive buckets (`usage_details`) so that each token is priced once.

## Budget and usage

`usage.py`. `Budget` (`[budget]`) declares finite nonnegative `max_total_tokens`, `max_cost_usd` (model USD), and `max_wall_seconds`, all optional. `model_resource` defaults to `models` and identifies the provider with `cost_usd`/`USD` and `total_tokens`/`tokens` metrics. A configured dollar budget requires that resource to be declared. The token limit uses `max(local, reported)`, avoiding overlap. External spending is reported independently; use per-provider limits for it.

`UsageLedger` persists tokens per agent/coding agent and the timezone-aware `started_at`. The composition root saves the start before entering the runtime and saves again on exit, including interruption. On each launch it also sets `RunState.process_started_at` and, when the loaded state already has `started_at`, increments `RunState.restarts`. The phased loop rolls back an unfinished iteration's counter, so restarting reruns it without resetting time or tokens. New model-calling components must add tokens to `ctx.usage`.

`UsageLedger.add(source, input_tokens, output_tokens, *, cached_input_tokens=0, cache_write_input_tokens=0, reasoning_output_tokens=0)` accepts the SDK's inclusive input/output totals and their optional detail counts. Cache reads/writes remain part of input and reasoning remains part of output; none of the detail counts is added a second time to `total_tokens`. SDK PI, delegate and judge hooks preserve cache writes as well as cache reads and reasoning. Coding workers add each new usage increment immediately, preserving all three details; the metered compaction client preserves the cache-read/write and reasoning counts its API returns. Repeated cumulative snapshots do not call `add`.

`RunContext.budget_status(force=False)` refreshes the providers and formats local/remote usage, limits and remaining amounts. The runtime uses it before every model call; `budget_status` uses `force=True` to bypass cache intervals. `budget_exhausted()` checks the last known measurements. The loop enforces between iterations; delayed, missing and stale external data are visible, and outages alone do not stop a run. No provider totals are added together automatically.

## Resource providers (`ResourceProvider`)

`resources.py`, registry `RESOURCE_PROVIDERS`. Built-ins: `langfuse`; `aws-compute` and `runpod` in `external_resources.py`; `openrouter-experiments` in `experiment_api.py`.

Providers are separate from tools because they run deterministically without a model choosing to call them. They are separate from telemetry because they read external services, including non-model resources. They follow the same `Component`, `Options`, `Registry` pattern and are constructed only by `scaffold.py` from `[resources.<name>]`.

- **`Options`** subclasses `ResourceOptions`: `refresh_seconds` (0), `timeout_seconds` (10), `limits` (empty map). Unknown options fail assembly. Limits compare consumption to a maximum in the metric's unit; remaining-credit measurements are informative, not consumption limits.
- **`validate(env)`** rejects missing/invalid settings with `InvalidDropInError` during assembly. It must not query external services. Read settings from the supplied environment or `ctx.env`, never `os.environ`.
- **`async read(ctx) -> ResourceSnapshot`** fetches measurements scoped to this run. Return `as_of` (aware timestamp), a `metrics` mapping of names to `ResourceMetric(value, unit)`, and a concise `note` describing scope/lag. Values must be finite and nonnegative. Missing measurements stay absent; do not substitute zero. Metrics optionally carry an aware `as_of` (otherwise the snapshot timestamp applies) and `stale` (default false). The monitor sets these when retaining omitted measurements. Apply network timeouts and do not return raw provider payloads, credentials or prompts.
- **`ResourceMonitor`** refreshes providers concurrently with bounded timeouts, serializes overlapping refreshes, honors caching, and retains last successful measurements on failure. `snapshot(name)`, `status(name)`, `describe(now)` and `exhausted()` expose the results. A successful partial response publishes its fresh values, timestamp and note, retaining omitted metrics with `stale=true` and their original measurement timestamps. Repeated partial updates and caching do not advance those timestamps. Reports show stale metrics as current usage/remaining unknown, alongside last known values and their ages. Retained values remain available to budget and reserve checks. Provider `fresh`/`cached` status describes the read; individual retained metrics remain stale. Failed or entirely empty responses retain the previous snapshot as stale. Reports show observation age, cache/error state, units and configured limits; exceptions are sanitized.
- **`ResourceReadError`** carries a safe operator-facing recovery message. Build it only from fixed text or validated configuration, never a raw upstream exception, response body or credential. Other exceptions receive a generic unavailable message.
- **`langfuse`** uses `url_env` (`COST_TRACKER_URL`) and `token_env` (`COST_TRACKER_TOKEN`) plus `RUN_SLUG`. It posts the persisted start to AE-225's endpoint, validates the returned run/time window, and reports `cost_usd`, `input_tokens`, `output_tokens`, `total_tokens`. No observations means unknown measurements, with an explicit note.
- **`openrouter-experiments`** requires distinct `OPENROUTER_API_KEY` and `OPENROUTER_EXPERIMENT_API_KEY`, `OPENROUTER_EXPERIMENT_BUDGET_USD`, and `RUN_SLUG`. `refresh_seconds` defaults to 30. `OPENROUTER_EXPERIMENT_STATE_DIR` selects a shared private SQLite directory (default: `.experiment-api` under the workspace). The dedicated key's lifetime usage and deduplicated receipts are overlapping measurements; paced spend uses their maximum, never their sum. Metrics are `allocation_usd`, `spent_usd`, `remaining_usd`, `receipt_cost_usd`, `unattributed_usd`, all USD. Key rotation, changed run/allocation, missing status or unexpected BYOK usage pauses submissions. `limits` is rejected because experiment exhaustion must not stop inference. The CLI `python -m crux_scaffold.experiment_api status|call` is available to every shell-capable worker. It refreshes status on submission, pins the requested provider without fallback, and stores only usage metadata. Experimental calls intentionally bypass the **agent-inference** ledger and priced telemetry; their receipts and provider total account for them separately. A non-resetting provider key cap is required. Its default maximum is the run allocation; operators using smaller smoke allowances may explicitly set `OPENROUTER_EXPERIMENT_KEY_CAP_USD` to the larger provider backstop. Such allowances are cooperative, can overshoot with in-flight calls, and do not reserve account funds.
- **`aws-compute`** options: `profile_env` (`AWS_PROFILE`), `region` (`us-east-1`), `tag_key` (`Name`), `tag_value_env` (`RUN_SLUG`), `refresh_seconds` (3600), `timeout_seconds` (30). Requires the AWS CLI at assembly, then authenticates with STS before other calls. It filters Cost Explorer by account, region, EC2 compute service and exact tag, follows pagination, and groups by tag and usage type to verify scope. Metrics: `cost_usd`/`USD`, `usage_<AWS usage type>` in its original unit, `running_instances`/`instances`. Daily billing can lag more than 24 hours; an unactivated/missing cost-allocation tag yields unknown spend, not zero.
- **`runpod`** options: `api_key_env` (`RUNPOD_API_KEY`), `run_slug_env` (`RUN_SLUG`), `refresh_seconds` (60), `timeout_seconds` (30). Pages through API v2 pods, including cluster members, and adopts exact pod-environment matches `CRUX_RUN_SLUG=<run slug>`. No IDs are required in the drop-in. Inventory is stored atomically in `ctx.state_dir/resources/runpod-<provider-name hash>.json`, bound to slug/start time, before billing; it retains IDs after termination, restart or a failed billing refresh. A changed ownership marker, invalid inventory or scope mismatch fails the refresh. All remembered IDs receive hour-aligned billing queries; live counts/rate use the complete pod list. Metrics: `cost_usd`, `gpu_cost_usd`, `cpu_cost_usd`, `disk_cost_usd` (USD), `running_pods` (pods), `running_gpus` (GPUs), `current_hourly_usd` (USD/hour). No known pods after a complete discovery means zero; any known pod without billing rows makes aggregate cost unknown. Limits: 100 discovery pages, 1,000 tracked IDs per provider, 1 MiB per response/inventory, one overall read deadline. Use a unique slug and dedicated pods, and force `budget_status` after creating a short-lived pod before terminating it: pods never observed alive cannot be attributed. Credentials, environment maps and raw pod details never enter snapshots or inventory. The same synchronous reader is available to local controllers through `Runpod.collect(state_dir, env, started, now)`. It returns the snapshot and the sorted tracked pod IDs.

For `openrouter-experiments`, `OPENROUTER_EXPERIMENT_BILLING_MODE` explicitly selects `credits` (default) or `byok`. Credit mode rejects unexpected BYOK usage. BYOK mode requires `include_byok_in_limit`, meters credit charges plus upstream inference, and retains both receipt components. The mode is bound to persisted identity and printed in resource context. A returned route that differs from the declared mode fails; zero router charges never imply free upstream inference. A deliberate mode change needs a reconciled state binding, while lifetime provider usage continues to count.

`experiment_api.complete(..., image_files=())` accepts an ordered sequence of local
`Path` objects; the CLI exposes repeatable `call --image-file PATH`. PNG, JPEG,
WebP and GIF inputs are validated from their bytes and attached after the prompt
as `image_url` data-URL parts. Text-only content remains a string. Image input
uses the existing experiment accounting path without a new resource or telemetry
generation. Receipts add `image_count` (zero for text-only calls), with no input
paths or image bytes. The encoded request is limited to 20,000,000 bytes; file
reads are bounded and invalid inputs return fixed safe errors. Tests should
inspect the HTTP body using the existing transport double, never a live model.

To add refine.ink credits or another API, register a `ResourceProvider` in the drop-in's extension module and declare its type under `[resources.<name>]`. For example, report a `credits_used` metric with unit `credits`, then configure `limits = { credits_used = 100 }`. Its response automatically appears in every status block and participates in limit checks without changing the runtime or budget formatter. Tests should supply a fake provider, clock and HTTP/subprocess responses; never query a real account.

## Testing

Tests never call a model or the network. Use the existing doubles before writing new ones:

| Double | Where | Stands in for |
|---|---|---|
| `ScriptedModel`, `call`, `say`, `StoppedModel` | `tests/scripted.py` | A model, passed to `openai-agents` through `runtime_overrides={"models": …}` |
| `ScriptedCodingAgent` (`type = "scripted"`) | `tests/scripted.py` | A coding agent that writes declared files |
| `FakeRuntime`, `ScriptedGate` (`type = "scripted"`) | `tests/fakes.py` | A runtime and gates, for loop tests |
| Scripted HTTP transport | `tests/test_openrouter.py` | The real SDK's compatible provider adapter, including signed reasoning replay, tools, usage, and traces |
| `fake_slack_mcp.py` | `tests/` | A stdio MCP server |
| `BASE_FILES`, `write_tree`, `edit` | `tests/drop_ins.py` | A minimal drop-in directory |

A new component needs tests for:

- its declared options, including an invalid one;
- its behavior through the interface;
- for a tool or gate, one run through `main(["run", ...])` or the runtime with a scripted model.

## Durable Slack transport state

`steering.py` provides the SDK-neutral `Steering` inbox/outbox used by the runtime's
MCP integration. It receives an existing MCP connection and telemetry; it does not
start a server or build components. This extends the existing runtime/MCP and tool
contracts rather than adding a transport registry.

`SteeringOptions` declares a server, channel, optional fixed thread and explicit `after_ts` (Slack timestamp; `0` includes all
available history). `poll_interval_seconds` bounds waiting between polls;
`max_pages` bounds one scan. It targets the CSV contract of
[slack-mcp-server v1.3.0](https://github.com/korotovsky/slack-mcp-server/blob/v1.3.0/pkg/handler/conversations.go).
Channel history is newest first; thread replies are oldest first, so thread scans
must finish every page. Channel mode accepts top-level messages; thread mode
accepts replies in its configured thread. Any person in that source can steer.
Rows with a nonempty `BotName` or empty `UserID` are ignored; transport adapters
should preserve the upstream `BotName` marker to prevent bot posts becoming steering.
Edits/deletions of old messages are not new instructions: post a new correction.

`after_ts` also bounds what agents read. The runtime gives agents a steering server
whose results pass through `within_run(tool, text, after_ts)`: any CSV with a `MsgID`
column loses rows at or before `after_ts`, whichever tool returned it, and the
cursor on a removed last row goes with it (for an oldest-first thread page holding
only earlier messages, that is the cursor to later replies). Output without messages passes
unchanged; a `MESSAGE_TOOLS` result that cannot be parsed reaches the agent as the
`WITHHELD` error, and message listings reach agents as text only. `Steering` itself
receives an unfiltered transport, since thread scans need every page and cursor.

`steering.json` in the state directory atomically stores the source/policy, scanned
timestamp, ordered inbox, pending/delivered status and escalation outbox. A complete
scan commits its cursor together with messages; a failed, malformed or capped scan
leaves it unchanged. Pagination cursors are transient; each retry scans from the
head so cursor expiration cannot skip messages. Reusing state with another source
or recipient fails. The removed `operator_ids` configuration key is rejected; a
legacy saved allowlist is discarded when loading state, preserving cursor, inbox,
delivery markers and outbox. Already scanned messages are not replayed. Keep this
state with the conversation store when resuming.

`Escalation` requires a stable `request_id`, `failure`, `diagnosis`,
`requested_action` and `meanwhile`. `Steering.escalate` persists before posting and
returns without awaiting an operator reply. Identical IDs return the saved result;
changing an existing request raises `ToolError`. A timeout or restart during a post
has an **uncertain** outcome and is never resent automatically. Check the channel
before creating a new ID. The runtime disables MCP write retries because
the upstream posting tool has no idempotency key.

`Steering.event` records message IDs/authors, channel/thread, request IDs and delivery
outcomes, never message bodies, MCP environment values, responses or exception
strings. `steering.json` contains the actual instructions and escalation text; treat
it as private run state. Tests use an MCP call double and exercise paginated scans,
malformed responses, duplicate/restart recovery and uncertain posts without a network.


### Runtime delivery contract

`RuntimeConfig.steering` is an optional strict `SteeringOptions` table under
`[runtime.steering]` (see the README for all keys). `scaffold.py` validates its
server reference and constructs `RunContext.steering`. `openai-agents` starts that
MCP server even when no agent exposes its tools, verifies the required read/post
tools and binds the connection. Startup failures close opened servers and report
sanitized, actionable state before any model call. No additional environment
variables or transport credentials are introduced.

The recipient is the configured orchestrator, whose instructions include a
generated precedence/delivery contract. The asynchronous model-input filter polls
before each orchestrator call, writes each deterministic `operator_steering` user
envelope to the durable session, then commits the inbox's delivery marker. Before history selection it places new
envelopes at their durable positions, so compaction checkpoints match after restart. On
restart it checks for an existing envelope before writing again. Delivered means
persisted to conversation; model success or compliance cannot be guaranteed.
Filters do not themselves persist input in the SDK, so the runtime also carries
new envelopes through the current Runner call after context selection. Subsequent
Runner calls reload them from the conversation. Older instructions remain ordinary
history and can be trimmed by a context strategy. Delegates receive only their
brief, never the operator inbox automatically. Custom strategies must provide a
durable session for restart guarantees.

`rest` charges only the sleep completed before early wake. Phase intervals also
use `RunContext.wait`; both check pending state before starting another transport
scan. Polls during waits are separated by `poll_interval_seconds`; actual latency
also includes scan time. A running model, command, delegate or coding-agent call
runs to its boundary. Pending steering never cancels background work. New message
polling stops when the run finishes. This extends cooperative waiting (AE-260)
without introducing a background-job implementation.

The built-in `escalate` tool uses `Escalation` as its argument schema and requires
`runtime.steering` during assembly. It posts without awaiting a reply. Read/status
failures are visible in `check`, run state, telemetry and orchestrator instructions;
escalation outcomes return to the caller. Conversation-write failures stop before
calling the model and retain pending delivery for restart. Steering telemetry uses
ordinary `span` records, with names `steering:received`, `steering:delivered`,
`steering:delivery_failed`, `steering:read_failed`, `steering:startup_failed`,
`steering:escalation` and `steering:escalation_outcome`.

### Delegate mailbox state

Python mailbox methods return typed records: `start`, `get`, `latest` and `update`
use `DelegateTaskRecord`; sending and reading mail use `DelegateMessage`; `summary`
adds current questions and progress through `DelegateTaskSummary`; `events` returns
`DelegateEvent` audit snapshots. Read fields as attributes (`task.id`,
`message.reply_to`) and use `task.with_changes(...)` to produce a validated updated
snapshot. Persist lifecycle changes through `resume`, `finish`, and `collect`. Native adapters
checkpoint their thread and accounted usage independently. Each new task records the
configured orchestrator as its caller. The owning scaffold supplies that identity
for earlier assignments when it opens their mailbox database.

`DelegateTasks.send`, active progress-request receipts and inbox messages keep
`DelegateMessage` objects until the SDK tool adapter serializes the callback's
complete result. Task status and result views retain their field allowlists so
briefs, native conversation IDs and usage checkpoints stay out of tool responses.

New task, message and event IDs are UUIDv7 values encoded as 32 lowercase
hexadecimal characters. The pinned `uuid6` dependency provides generation on
Python 3.12. Loading existing records preserves their supplied IDs; mailbox
ordering continues to use SQLite insertion order.

Task identity, brief, lifecycle state, timestamps, collection flag, result and
native conversation ID are SQL columns. Message routing, kind, text, reply ID,
creation time and delivery receipt are SQL columns too. `usage_json` stores
extensible task counters; `extra_json` preserves unknown record fields. Event
snapshots retain their existing JSON shape. Foreign keys reject orphaned mail
and replies to another task. Runtime connections enable those constraints.
Indexes support delegate lookup and pending mail.

On first open, `delegate_database.py` upgrades the original JSON tables to
schema version 2 under `BEGIN IMMEDIATE`. Concurrent openers wait for that
transaction. The upgrade preserves row order, stable IDs, native conversation
references, metadata, delivery receipts and trace acknowledgements; invalid
records roll back the entire upgrade. Newer schema versions are rejected.
See [the upgrade instructions](../configuration.md#mailbox-database-upgrades)
before starting an existing run with this version.

`DelegateMailboxes` is internal runtime bookkeeping, not a configurable component or a new extension point.
It stores task identities, native conversation references, usage checkpoints, messages, delivery receipts and
trace events in `state/delegates.sqlite`. Only the runtime owns lifecycle updates and PI-to-delegate routing.
A task-bound `DelegateMailbox` exposes `ask_pi`, `report_progress` and incoming mail; neither method schedules
or interrupts the PI. Reply IDs must belong to a question in the same task. Delivery acknowledges handoff to
model input, not that the model understood or acted on the message. Unanswered questions and latest progress
remain available after history compaction. Restart recovery marks in-flight tasks interrupted for explicit
resumption, preserving their conversation references and mail. Keep this database with the rest of run state.
This capability boundary governs scaffold tools; it is not an OS sandbox against a full-access coding agent.

`openai-agents` also accepts `interactive_delegates` (default false). In this mode, SDK and coding-delegate tools
return persistent task IDs immediately. Internal `DelegateTasks` acquires the shared execution slot and owns recovery, outstanding work, cancellation,
result collection and telemetry export; `DelegateMailboxes` owns persistence. The runtime supplies the SDK
execution callback and a context-strategy session keyed by task ID. Only the orchestrator receives lifecycle
and steering tools. Its `request_progress` asks active work for a new report; delegates receive only
`ask_pi`/`report_progress`. SDK mail is injected at model boundaries and persisted in the session.
Interactive mode exposes one `delegate_inbox(wait_seconds)` tool, not per-delegate result tools. Internally,
`DelegateTasks.inbox` polls durable mail and task state across all delegates: any pending upward message or
uncollected terminal task releases the wait, even while other tasks remain running. Zero seconds checks
immediately; no running tasks returns immediately; the runtime caps positive requests with
`coding_result_wait_seconds` unless it is `"unlimited"`. The poll reads SQLite so native MCP subprocess
messages also release a wait. It does not start PI turns, interrupt active inference/tools or cancel work.

The inbox returns `tasks`, `messages` and `results`. It collects every ready completed, failed or interrupted
result in that response, including task IDs and output/error text, and marks only those results collected.
Running tasks remain uncollected. Collected results stay in durable storage but no longer release waits;
explicit resumption resets collection for the task's next terminal result. Mail delivery remains the ordinary
model-input handoff. Only new pending mail releases waits; already delivered unresolved questions stay in
status without causing repeated wakeups. Timeout/cancellation of an inbox wait does not cancel delegates.
A runtime turn with outstanding uncollected work is incomplete; the phased loop skips gates until it finishes.
The older noninteractive `background_coding` path retains its named result tools and behavior.
SDK assistants share `sessions.sqlite` within one runtime process. The pinned SDK's `SQLiteSession`
serializes initialization and database operations with a per-file process lock; task IDs isolate histories.
Compaction checkpoints are also keyed by task ID. They do not use native Codex state or its process lifecycle.

`CodingAgentAdapter.run` accepts an optional task-bound `mailbox`. Implementations receive it as `self.mailbox`
during `execute`; the base class restores/persists cumulative conversation usage for interactive follow-ups.
An interactive coding implementation must retain its conversation, consume queued PI mail and report usage
cumulatively across resumed turns. Codex stores its native thread ID, resumes that thread, and forwards mail
through native steering. Each interactive task has a persistent `state/codex/<task_id>/` home to isolate native
SQLite initialization across concurrent workers; resumption keeps the same home. `codex_client` configures
the task-bound stdio `crux_delegate` MCP server (no new
service or dependency). The MCP module contains no agent SDK logic. Receipts are persisted only after native
acceptance; a racing ended turn leaves mail queued for a follow-up. Existing noninteractive coding runs retain
fresh-thread, per-brief usage behavior.
