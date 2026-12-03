"""Verify agent creation independently of the run's stored agent inventory."""

from collections.abc import Callable
from pathlib import Path

from crux_scaffold.configured_agent import CodingAgentConfig, CustomAgentConfig
from crux_scaffold.openai_agents_sdk.agent_inventory import AgentInventory
from crux_scaffold.scaffold import Scaffold

from drop_ins import add_fake_slack
from scripted import ScriptedModel, say


def test_create_agent_preserves_bindings_without_registering_it(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """Create an SDK agent without changing the run's inventory.

    :param drop_in_dir: Temporary run configuration and workspace.
    :param assemble: Scaffold factory with scripted model overrides.
    """
    add_fake_slack(drop_in_dir)
    model = ScriptedModel(say("done"))
    scaffold = assemble(
        drop_in_dir,
        {"pm": model},
        env={
            "CRUX_MODEL": "test",
            "CRUX_REASONING_EFFORT": "low",
            "FAKE_SLACK_LOG": str(drop_in_dir / "slack.jsonl"),
            "SLACK_BOT_TOKEN": "test-bot",
        },
    )
    inventory = scaffold.runtime.inventory
    inventory.connections.prepare()
    tool = inventory.function_tool("read_file", scaffold.context)

    agent = AgentInventory.create_agent("pm", inventory.connections, [tool], "Factory instructions.")

    assert agent.name == "pm"
    assert agent.model is model
    reasoning = agent.model_settings.reasoning
    assert reasoning is not None
    assert reasoning.effort == "low"
    assert agent.instructions == "Factory instructions."
    assert agent.tools == [tool]
    assert agent.mcp_servers == [inventory.connections.servers["slack"]]
    assert inventory.agents == {}


def test_configured_agent_permissions_share_read_only_tools(
    drop_in_dir: Path, assemble: Callable[..., Scaffold]
) -> None:
    """Expose immutable grants and retain each tool's run-wide identity.

    :param drop_in_dir: Temporary run configuration and workspace.
    :param assemble: Scaffold factory.
    """
    scaffold = assemble(drop_in_dir)
    inventory = scaffold.runtime.inventory
    pm = inventory.configurations["pm"]
    reviewer = inventory.configurations["reviewer"]
    engineer = inventory.configurations["engineer"]

    assert isinstance(pm, CustomAgentConfig)
    assert isinstance(reviewer, CustomAgentConfig)
    assert pm.delegates == ("engineer", "reviewer")
    assert isinstance(engineer, CodingAgentConfig)
    assert engineer.delegates == ()
    assert tuple(inventory.permitted_tools("pm")) == ("read_file", "write_file", "rest")
    assert inventory.permitted_tools("reviewer")["read_file"] is scaffold.tools["read_file"]
    assert not hasattr(inventory.tools, "__setitem__")
    assert not hasattr(inventory.permitted_tools("pm"), "__setitem__")
