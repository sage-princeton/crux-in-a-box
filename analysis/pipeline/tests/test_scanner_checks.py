"""Exercise standalone dbt checks over closed, synthetic scanner journals."""

import hashlib
from pathlib import Path
from unittest.mock import Mock

import duckdb
import pytest
from analysis.pipeline.scanner_checks import check_scanner


@pytest.fixture
def journal(tmp_path: Path) -> Path:
    """Seed a valid journal with completed, rejected, unknown and legacy attempts.

    :param tmp_path: Directory for the closed database fixture.
    :returns: Fixture database path.
    """
    path = tmp_path / "scan's journal.duckdb"
    pipeline = Path(__file__).resolve().parents[1]
    with duckdb.connect(str(path)) as db:
        for schema in ("window_inventory", "scanner_schema", "scanner_batches"):
            db.execute((pipeline / f"{schema}.sql").read_text())
        db.execute("""
            insert into scan_snapshot values ('snap','hash');
            insert into scan_prompts values ('hash','base','question');
            insert into scan_chunks values ('win','snap',0,0,10,
                '[{"project_id":"project","observation_id":"obs","payload_id":"payload","field":"input",
                 "source_sha256":"sha","source_offset":9,"start":10,"end":20}]','[]','sha');
            insert into int_scan_runs values
                ('r','snap','model','rubric','hash','batch'), ('r2','snap','legacy','rubric','hash','sync'),
                ('r3','snap','neon','rubric','hash','batch'), ('r4','snap','other','rubric','hash','batch'),
                ('r5','snap','model','second','hash','batch');
            insert into int_scan_requests (work_id,run_id,chunk_key,state) values
                ('a','r','win','partial'),('sync','r2','win','complete'),('legacy','r3','win','complete'),
                ('unknown','r4','win','active'),('queued','r5','win','queued');
            insert into int_scan_attempts (attempt_id,work_id,state,request_hash,batch_id,reserved_usd) values
                ('old-a','a','rate_limited','hash',null,0),('a','a','partial','hash','provider',0),
                ('sync','sync','complete','hash',null,0),('legacy','legacy','complete','hash','historic',0),
                ('unknown','unknown','dispatching','hash',null,10);
            insert into int_scan_batches (batch_key,model,remote_batch_id,wire_bytes,item_count,state,status_code) values
                ('declined','model',null,100,1,'rate_limited',429),
                ('batch','model','provider',100,1,'completed',null),
                ('historical','neon','historic',null,1,'reconciled',null),
                ('unseen','other',null,100,1,'unknown',null);
            insert into int_scan_batch_items values
                ('declined',0,'a','a','old-a'),('batch',0,'a','a','a'),
                ('historical',null,'legacy','legacy','legacy'),('unseen',0,'unknown','unknown','unknown');
            insert into int_scan_findings values
                ('finding','a','validated','unreviewed',' Category ','{}'),
                ('quarantine','a','quarantined','unreviewed','unusable','{}');
            insert into int_scan_evidence values
                ('finding',0,'project','obs','payload','input','sha',10,14,'🧪'),
                ('quarantine',0,'project','obs','payload','input','sha',10,14,'🧪');
            insert into int_scan_tags values ('finding','test');
        """)
    return path


def test_check_scanner_preserves_closed_journal(journal: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Real dbt accepts valid partial work and does not mutate or log the journal.

    :param journal: Closed synthetic journal.
    :param capsys: Capture outward process output.
    """
    before = hashlib.sha256(journal.read_bytes()).digest()
    check_scanner(journal)
    assert hashlib.sha256(journal.read_bytes()).digest() == before
    assert list(journal.parent.iterdir()) == [journal]
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    "mutation",
    [
        "update int_scan_requests set chunk_key='orphan' where work_id='queued'",
        "update int_scan_batches set item_count=2 where batch_key='batch'",
        "update int_scan_batches set model='mismatched' where batch_key='batch'",
        "update int_scan_batch_items set ordinal=1 where batch_key='batch'",
        "update int_scan_attempts set batch_id='mismatched' where attempt_id='a'",
        "update int_scan_evidence set byte_start=0, byte_end=4 where finding_id='finding'",
        "insert into int_scan_tags values ('quarantine','not allowed')",
        (
            "create table saved_gold as select * from gold_scan_events; "
            "create or replace view gold_scan_events as select * from saved_gold where false"
        ),
        (
            "create table saved_gold as select * from gold_scan_events; "
            "create or replace view gold_scan_events as "
            "select * replace (['quarantine'] as finding_ids) from saved_gold"
        ),
    ],
)
def test_check_scanner_fails_closed(journal: Path, mutation: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Block publication on structural defects without exposing private values.

    :param journal: Closed synthetic journal.
    :param mutation: Fixture mutation that breaks one data invariant.
    :param capsys: Capture outward process output.
    """
    with duckdb.connect(str(journal)) as db:
        db.execute(mutation)
    with pytest.raises(RuntimeError, match="^Scanner dbt integrity checks failed$"):
        check_scanner(journal)
    assert capsys.readouterr() == ("", "")


def test_check_scanner_rejects_missing_path(tmp_path: Path) -> None:
    """Refuse missing input without creating a replacement database.

    :param tmp_path: Empty fixture directory.
    """
    with pytest.raises(ValueError, match="closed local database"):
        check_scanner(tmp_path / "missing.duckdb")
    assert list(tmp_path.iterdir()) == []


def test_check_scanner_isolates_child_and_removes_workspace(journal: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run in ephemeral storage and omit provider credentials from the child environment.

    :param journal: Closed synthetic journal.
    :param monkeypatch: Fixture for the subprocess boundary and parent environment.
    """
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-secret")
    child = Mock(return_value=Mock(returncode=1))
    monkeypatch.setattr("analysis.pipeline.scanner_checks.subprocess.run", child)
    with pytest.raises(RuntimeError, match="^Scanner dbt integrity checks failed$"):
        check_scanner(journal)
    kwargs = child.call_args.kwargs
    assert "OPENROUTER_API_KEY" not in kwargs["env"]
    assert kwargs["env"]["DBT_SEND_ANONYMOUS_USAGE_STATS"] == "false"
    assert not Path(kwargs["cwd"]).exists()
