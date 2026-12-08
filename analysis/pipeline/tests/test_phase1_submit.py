"""Exercise the bounded pilot against a local journal and fake HTTPS transport."""

import json
import socket
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import duckdb
import pytest
from analysis.pipeline.phases.phase1_submit import __main__ as pilot
from analysis.pipeline.scanner_router import API_BASE, CALLBACK_PATH, NEON, PILOT_ROUTES, ROUTES
from analysis.pipeline.tests.test_scanner import prepare_fixture

CALLBACK = f"https://hooks.example.com{CALLBACK_PATH}"
KEY_DATA = {
    "limit": 1000,
    "limit_remaining": 1000,
    "limit_reset": None,
    "usage": 0,
    "byok_usage": 0,
    "include_byok_in_limit": True,
    "is_free_tier": False,
}


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent network access while providing deterministic public DNS for callbacks.

    :param monkeypatch: Test substitution fixture.
    """
    monkeypatch.setattr(
        "requests.sessions.Session.request", Mock(side_effect=AssertionError("Unexpected network access"))
    )
    monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=[(0, 0, 0, "", ("8.8.8.8", 443))]))
    monkeypatch.setenv(pilot.KEY_ENV, "fixture-dedicated-key")


def _inputs(tmp_path: Path, observations: int) -> tuple[Path, Path, Path]:
    """Create one synthetic Silver selection and an approved five-question prompt set.

    :param tmp_path: Isolated fixture directory.
    :param observations: Number of physical observation rows in Silver.
    :returns: Silver, prompts and fresh journal paths.
    """
    silver, prompts = prepare_fixture(tmp_path)
    (prompts / "fifth.md").write_text("A fifth study question", encoding="utf-8")
    with duckdb.connect(str(silver)) as db:
        db.execute(
            """
            create table copied as select * replace ('o-' || n as observation_id)
            from int_observations cross join range(?) t(n)
        """,
            [observations],
        )
        db.execute("drop table int_observations; alter table copied rename to int_observations; checkpoint")
    return silver, prompts, tmp_path / "pilot.duckdb"


def _plan(silver: Path, prompts: Path, journal: Path) -> None:
    """Use the public offline plan CLI for the synthetic pilot.

    :param silver: Immutable pilot source.
    :param prompts: Approved prompt directory.
    :param journal: Fresh persistent database destination.
    """
    pilot.main(
        [
            "plan",
            "--database",
            str(journal),
            "--snapshot",
            "fixture",
            "--silver",
            str(silver),
            "--prompts",
            str(prompts),
        ]
    )


@pytest.fixture
def journal(tmp_path: Path) -> Path:
    """Create a valid 50-observation journal without using a key or transport.

    :param tmp_path: Isolated fixture directory.
    :returns: Sealed pilot journal path.
    """
    silver, prompts, result = _inputs(tmp_path, 50)
    _plan(silver, prompts, result)
    return result


def _submit(journal: Path, *, callback: str = CALLBACK) -> None:
    """Use the public submit CLI with explicit permissions and a fake transport.

    :param journal: Sealed persistent database.
    :param callback: Pilot webhook URL to validate.
    """
    pilot.main(
        [
            "submit",
            "--database",
            str(journal),
            "--snapshot",
            "fixture",
            "--callback-url",
            callback,
            "--allow-log-egress",
            "--confirm-dedicated-key",
        ]
    )


@pytest.mark.parametrize("count", [0, 49, 51])
def test_plan_requires_exactly_fifty_records(tmp_path: Path, count: int) -> None:
    """Reject empty, undersized and oversized sources without creating a journal.

    :param tmp_path: Local fixture root.
    :param count: Actual observations in the provided Silver file.
    """
    silver, prompts, target = _inputs(tmp_path, count)
    with pytest.raises(SystemExit, match="exactly 50 observations"):
        _plan(silver, prompts, target)
    assert not target.exists()


def test_post_uses_all_three_models_and_journals_exact_callback_wire_size(
    journal: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Require real metadata verification and compare committed sizes with fake POST bytes.

    :param journal: New pilot database.
    :param monkeypatch: Inject a fake provider.
    :param capsys: Capture CLI output.
    """
    calls = []

    def request(method: str, url: str, **kwargs: Any) -> Mock:
        """Return documented fixture key fields or acknowledge one native POST.

        :param method: HTTP operation.
        :param url: Fixed provider URL.
        :param **kwargs: Request parameters including exact body.
        :returns: Fake valid response.
        """
        calls.append((method, url, kwargs.get("data")))
        if url == API_BASE + "/key":
            return Mock(status_code=200, **{"json.return_value": {"data": KEY_DATA}})
        assert url == API_BASE + "/batches"
        return Mock(status_code=200, **{"json.return_value": {"id": f"batch-{len(calls)}"}})

    monkeypatch.setattr("requests.sessions.Session.request", Mock(side_effect=request))
    assert NEON not in ROUTES
    _submit(journal)
    _submit(journal)
    assert calls[0] == ("GET", API_BASE + "/key", None)
    assert len(calls) == 4
    sizes = {}
    for method, _, wire in calls[1:]:
        assert method == "POST"
        assert isinstance(wire, bytes)
        batch = json.loads(wire)
        assert batch["callback_url"] == CALLBACK
        assert len(batch["requests"]) == 5
        assert {item["body"]["max_tokens"] for item in batch["requests"]} == {12_000}
        sizes[batch["model"]] = len(wire)
    assert set(sizes) == set(PILOT_ROUTES)
    with duckdb.connect(str(journal), read_only=True) as db:
        assert dict(db.execute("select model, wire_bytes from int_scan_batches").fetchall()) == sizes
        assert db.execute("select count(distinct custom_id) from int_scan_batch_items").fetchone() == (15,)
    assert "fixture-dedicated-key" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "updates",
    [
        {"limit": None},
        {"limit": 1000.01},
        {"limit_remaining": 0},
        {"include_byok_in_limit": False},
        {"limit_reset": "monthly"},
        {"usage": 1},
        {"byok_usage": 1},
        {"is_free_tier": True},
        {"is_management_key": True},
        {"include_byok_in_limit": "true"},
        {"limit_remaining": "1000"},
    ],
)
def test_unverified_key_is_never_used_for_a_post(journal: Path, monkeypatch: pytest.MonkeyPatch, updates: dict) -> None:
    """Reject unsupported, previously used or unaffordable keys before any native POST.

    :param journal: New pilot database.
    :param monkeypatch: Inject a fake provider response.
    :param updates: Unsafe metadata to overlay on a known-good response.
    """
    http = Mock(return_value=Mock(status_code=200, **{"json.return_value": {"data": {**KEY_DATA, **updates}}}))
    monkeypatch.setattr("requests.sessions.Session.request", http)
    with pytest.raises(SystemExit):
        _submit(journal)
    assert http.call_count == 1
    assert http.call_args.args == ("GET", API_BASE + "/key")
    with duckdb.connect(str(journal), read_only=True) as db:
        assert db.execute("select count(*) from int_scan_attempts").fetchone() == (0,)


@pytest.mark.parametrize(
    "callback",
    [
        f"http://hooks.example.com{CALLBACK_PATH}",
        f"https://127.0.0.1{CALLBACK_PATH}",
        CALLBACK + "?private-token=fixture",
        CALLBACK + "/extra",
        f"https://secret@hooks.example.com{CALLBACK_PATH}",
    ],
)
def test_invalid_callback_is_rejected_before_key_request(journal: Path, callback: str) -> None:
    """Reject non-public or secret-bearing callbacks without reflecting their contents.

    :param journal: New pilot database.
    :param callback: Disallowed webhook URL.
    """
    with pytest.raises(SystemExit, match="public HTTPS callback") as error:
        _submit(journal, callback=callback)
    assert callback not in str(error.value)


def test_submit_rejects_mixed_public_and_private_dns(journal: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A public DNS answer does not excuse a private address for the same callback hostname.

    :param journal: New pilot database.
    :param monkeypatch: Supply mixed DNS results without a real lookup.
    """
    monkeypatch.setattr(
        socket, "getaddrinfo", Mock(return_value=[(0, 0, 0, "", (host, 443)) for host in ("8.8.8.8", "10.0.0.1")])
    )
    with pytest.raises(SystemExit, match="only to public addresses"):
        _submit(journal)


def test_submit_does_not_fall_back_to_generic_key(journal: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The existing OpenRouter environment key is not authorization for the pilot.

    :param journal: New pilot database.
    :param monkeypatch: Replace the dedicated credential with a generic one.
    """
    monkeypatch.delenv(pilot.KEY_ENV)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture-generic-key")
    with pytest.raises(SystemExit, match=pilot.KEY_ENV):
        _submit(journal)


def test_changed_silver_is_rejected_before_transport(journal: Path) -> None:
    """Fail closed on a different 50-row file even when its observation count still matches.

    :param journal: New pilot database with its original Silver pin.
    """
    with duckdb.connect(str(journal.with_name("silver.duckdb"))) as db:
        db.execute("update int_payloads set body='changed' where payload_id='i'; checkpoint")
    with pytest.raises(SystemExit, match="Silver file changed after sealing"):
        _submit(journal)


def test_lost_acknowledgement_does_not_replay_work(journal: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Leave the uncertain route held; a later submit only sends the unopened routes.

    :param journal: New pilot database reused after interruption.
    :param monkeypatch: Inject fake provider responses.
    """
    get = Mock(status_code=200, **{"json.return_value": {"data": KEY_DATA}})
    lost = Mock(status_code=502)
    replies = [
        get,
        lost,
        get,
        Mock(status_code=200, **{"json.return_value": {"id": "ok-1"}}),
        Mock(status_code=200, **{"json.return_value": {"id": "ok-2"}}),
    ]
    http = Mock(side_effect=replies)
    monkeypatch.setattr("requests.sessions.Session.request", http)
    with pytest.raises(SystemExit, match="inspect the sealed journal"):
        _submit(journal)
    with duckdb.connect(str(journal), read_only=True) as db:
        assert db.execute("select state, remote_batch_id from int_scan_batches").fetchone() == ("unknown", None)
    _submit(journal)
    posted = [json.loads(call.kwargs["data"]) for call in http.call_args_list if call.args[0] == "POST"]
    assert len(posted) == len({batch["model"] for batch in posted}) == 3
