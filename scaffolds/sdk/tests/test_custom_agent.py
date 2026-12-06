"""Exercise a configured participant directly through its conversation contract."""

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest
from agents import Agent as SdkAgent
from agents import RunConfig

from crux_scaffold.agent_outcome import AgentOutcome
from crux_scaffold.coding_agent import CodingAgent
from crux_scaffold.coding_agent_adapter import CodingAgentAdapter
from crux_scaffold.coding_agents import CodingAgent as LegacyCodingAgent
from crux_scaffold.conversation import Conversation
from crux_scaffold.delegate_mailboxes import DelegateMailboxes
from crux_scaffold.openai_agents_sdk.custom_agent import CustomAgent
from crux_scaffold.openai_agents_sdk.verdict import Verdict
from crux_scaffold.scaffold import Scaffold

from scripted import ScriptedCodingAgent, ScriptedModel, say


def test_configured_agent_resumes_only_its_own_conversation(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """Reuse one SDK participant across resumptions and fresh conversations.

    :param drop_in_dir: Isolated run configuration.
    :param assemble: Scaffold factory with scripted models.
    """
    model = ScriptedModel(say("first result"), say("resumed"), say("fresh"))
    runtime = assemble(drop_in_dir, {"reviewer": model}).runtime
    runtime.build()
    agent = runtime.inventory["reviewer"]
    assert runtime.inventory["pm"].delegates == ("engineer", "reviewer")
    assert agent.delegates == ()

    assert asyncio.run(agent.run(Conversation("conversation-a", "first brief"))) == AgentOutcome(
        completed=True, final_output="first result"
    )
    asyncio.run(agent.run(Conversation("conversation-a", "follow-up")))
    asyncio.run(agent.run(Conversation("conversation-b", "fresh brief")))
    assert "first result" in str(model.inputs[1])
    assert "first result" not in str(model.inputs[2])


def test_isolated_reviewer_uses_only_its_rubric_and_evidence(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """Run an isolated SDK participant with a fresh context and no delegated capabilities.

    :param drop_in_dir: Temporary run configuration.
    :param assemble: Scaffold factory.
    """
    model = ScriptedModel(say("review complete"))
    runtime = assemble(drop_in_dir, {"judge": model}).runtime
    reviewer = CustomAgent(
        SdkAgent(name="judge", instructions="Assess only the supplied evidence.", model=model),
        (),
        1,
        runtime.context_for,
        runtime.inventory.hooks,
        RunConfig(),
    )

    outcome = asyncio.run(reviewer.run(Conversation(None, "The measurements agree.")))

    assert outcome.final_output == "review complete"
    assert reviewer.delegates == ()
    assert model.inputs == [[{"content": "The measurements agree.", "role": "user"}]] or model.inputs == [
        "The measurements agree."
    ]
    assert model.instructions == ["Assess only the supplied evidence."]


def test_native_participant_recovers_unaccepted_brief_once(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """Resume against a task-scoped native handle and account only new usage.

    :param drop_in_dir: Temporary run configuration.
    :param assemble: Scaffold factory.
    """
    scaffold = assemble(drop_in_dir)
    scaffold.runtime.build()
    worker = scaffold.runtime.inventory["engineer"]
    boxes = DelegateMailboxes(scaffold.context.state_dir / "delegates.sqlite")
    task = boxes.start("engineer", "original assignment")
    mailbox = boxes.delegate(task.id)
    resumed = Conversation(task.id, "follow-up", mailbox, resuming=True)

    assert asyncio.run(worker.run(resumed)).completed
    boxes.save_native_thread(task.id, "native-thread")
    assert asyncio.run(worker.run(resumed)).completed

    assert isinstance(worker, CodingAgent)
    assert worker.delegates == ()
    assert worker.adapter is scaffold.coding_agents["engineer"]
    assert LegacyCodingAgent is CodingAgentAdapter
    assert issubclass(ScriptedCodingAgent, LegacyCodingAgent)
    harness = scaffold.coding_agents["engineer"]
    assert isinstance(harness, ScriptedCodingAgent)
    assert "original assignment" in harness.briefs[0]
    assert "original assignment" not in harness.briefs[1]
    assert boxes.get(task.id).usage["input_tokens"] == 200
    assert scaffold.context.usage.by_source["engineer"].input_tokens == 200


@pytest.mark.parametrize("mismatch", ["participant", "conversation"])
def test_custom_agent_rejects_mismatched_assignment(
    drop_in_dir: Path, assemble: Callable[..., Scaffold], mismatch: str
) -> None:
    """Reject a different participant or task before the first model call.

    :param drop_in_dir: Temporary drop-in.
    :param assemble: Scaffold factory.
    :param mismatch: Identity that differs from the durable task.
    """
    model = ScriptedModel(say("unreachable"))
    scaffold = assemble(drop_in_dir, {"reviewer": model})
    scaffold.runtime.build()
    boxes = DelegateMailboxes(scaffold.context.state_dir / "delegates.sqlite")
    task = boxes.start("engineer" if mismatch == "participant" else "reviewer", "Assigned brief")
    conversation = Conversation(
        "other" if mismatch == "conversation" else task.id, "Follow up", boxes.delegate(task.id)
    )

    with pytest.raises(ValueError, match="assigned participant"):
        asyncio.run(scaffold.runtime.inventory["reviewer"].run(conversation))

    assert model.inputs == []


def test_review_service_returns_structured_verdict_without_retaining_the_conversation(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """Run successive isolated assignments through the configured provider.

    :param drop_in_dir: Temporary run configuration.
    :param assemble: Scaffold factory.
    """
    expected = Verdict(passed=False, feedback="Evidence incomplete", next_prompt="Repeat measurement")
    model = ScriptedModel(say(expected.model_dump_json()), say(expected.model_dump_json()))
    scaffold = assemble(drop_in_dir, {"judge": model})
    for evidence in ("first artifact", "second artifact"):
        result = asyncio.run(scaffold.reviewer.judge("quality", "Assess evidence", evidence, tools=[], max_turns=1))
        assert result == expected
    assert "first artifact" not in str(model.inputs[-1])
    assert scaffold.context.usage.by_source["judge:quality"].requests == 2
