"""Verify scanner restart safety using only local DuckDB snapshots and a fake provider."""

import json
from functools import partial
from pathlib import Path
from shutil import copyfile

import duckdb
import pytest
from analysis.pipeline.scanner import Scanner, export_scanner
from analysis.pipeline.scanner_router import SOL, RouterError
from analysis.pipeline.scanner_source import file_digest
from analysis.pipeline.tests.test_scanner import FakeRouter, prepare_fixture


class SnapshotStore:
    """Stand in for object storage, keeping only the latest successful upload."""

    def __init__(self, path: Path) -> None:
        """Create an empty store at a test-only path.

        :param path: Destination of the stand-in remote journal.
        """
        self.path = path
        self.states: list[list[tuple]] = []
        self.fail_on: int | None = None
        # Use the same error class as the transport to detect accidental misclassification.
        self.failure = RouterError("Fixture checkpoint lost", status_code=429)

    def publish(self, db: duckdb.DuckDBPyConnection, local: Path) -> None:
        """Checkpoint the runner database, then copy it unless this upload is lost.

        :param db: The runner's live connection, outside any transaction.
        :param local: The runner's local journal file.
        :raises self.failure: The simulated object upload was lost.
        """
        db.execute("checkpoint")
        self.states.append(db.execute("select state, item_count from int_scan_batches order by 1, 2").fetchall())
        if self.fail_on == len(self.states):
            raise self.failure
        copyfile(local, self.path)

    def restore(self, destination: Path) -> None:
        """Restore only the last published bytes, discarding any newer runner-local work.

        :param destination: Replacement runner's local journal file.
        """
        copyfile(self.path, destination)


class SnapshotRouter(FakeRouter):
    """Check the uploaded claim at every physical POST, then return a canned outcome."""

    def __init__(self, store: SnapshotStore, failure: BaseException | None = None) -> None:
        """Bind the shared test snapshot and an optional first-POST failure.

        :param store: Published copy visible to a replacement runner.
        :param failure: Exception to raise from the first POST instead of accepting it.
        """
        super().__init__()
        self.store = store
        self.failure = failure
        self.posts: list[list[str]] = []
        self.quote = "The orchard is open."

    def submit(self, model: str, items: list[dict]) -> str:
        """Assert that current POST membership and attempts were already saved.

        :param model: Pinned model slug.
        :param items: Ordered fake native batch request items.
        :returns: Accepted fake receipt ID.
        :raises self.failure: Any injected POST failure.
        """
        keys = [item["custom_id"] for item in items]
        with duckdb.connect(str(self.store.path), read_only=True) as remote:
            assert remote.execute(
                """
                select i.custom_id, a.state, w.state
                from int_scan_batches b join int_scan_batch_items i using (batch_key)
                join int_scan_attempts a on a.attempt_id=i.attempt_id
                join int_scan_requests w on w.work_id=i.work_id
                where b.state='dispatching' and b.model=? order by i.ordinal
            """,
                [model],
            ).fetchall() == [(key, "dispatching", "active") for key in keys]
        self.posts.append(keys)
        if self.failure is not None and len(self.posts) == 1:
            raise self.failure
        return super().submit(model, items)

    def poll(self, batch_id: str) -> dict:
        """Return terminal results and one usage receipt without contacting a provider.

        :param batch_id: Fake remote receipt identifier.
        :returns: Fake terminal results and batch usage.
        """
        return {**super().poll(batch_id), "usage": {"cost": 2}}


@pytest.fixture
def planned(tmp_path: Path) -> tuple[Path, SnapshotStore, str]:
    """Publish a plan with four requests for one route and no POSTs yet.

    :param tmp_path: Isolated test directory containing both runner and store stand-ins.
    :returns: Runner journal path, store and the fixture citation ID.
    """
    silver, prompts = prepare_fixture(tmp_path)
    local = tmp_path / "runner.duckdb"
    store = SnapshotStore(tmp_path / "remote.duckdb")
    with duckdb.connect(str(local)) as db:
        assert Scanner(db).plan(silver, "fixture", prompts) == 8
        db.execute(
            "delete from int_scan_requests where run_id in (select run_id from int_scan_runs where model=?)", [SOL]
        )
        source_map = db.execute("select source_map from int_windows").fetchall()[0][0]
        store.publish(db, local)
    return local, store, json.loads(source_map)[0]["source_id"]


@pytest.mark.parametrize("lose_terminal_upload", [False, True])
def test_restored_runner_finishes_once(planned: tuple[Path, SnapshotStore, str], lose_terminal_upload: bool) -> None:
    """Recover an acknowledged batch and snapshot its terminal ingest once, not per item.

    :param planned: One model's already published plan.
    :param lose_terminal_upload: Whether to discard the first runner's committed GET results.
    """
    local, store, citation_id = planned
    router = SnapshotRouter(store)
    router.source_id = citation_id
    with duckdb.connect(str(local)) as db:
        assert Scanner(db, checkpoint=partial(store.publish, db, local)).dispatch(router, "fixture") == 4

    restored = local.with_name("replacement.duckdb")
    store.restore(restored)
    store.fail_on = 4 if lose_terminal_upload else None
    with duckdb.connect(str(restored)) as db:
        scanner = Scanner(db, checkpoint=partial(store.publish, db, restored))
        assert scanner.dispatch(router, "fixture") == 0
        if lose_terminal_upload:
            with pytest.raises(RouterError) as error:
                scanner.reconcile(router, "fixture")
            assert error.value is store.failure
        else:
            assert scanner.reconcile(router, "fixture") == 4

    final_runner = local.with_name("final.duckdb")
    store.restore(final_runner)
    with duckdb.connect(str(final_runner)) as db:
        scanner = Scanner(db, checkpoint=partial(store.publish, db, final_runner))
        assert scanner.reconcile(router, "fixture") == (4 if lose_terminal_upload else 0)
        assert scanner.dispatch(router, "fixture") == scanner.reconcile(router, "fixture") == 0
        assert db.execute("select count(*) from int_scan_findings where validation_state='validated'").fetchone() == (
            4,
        )
        assert db.execute("select count(*), sum(cost_usd) from scan_batch_usage").fetchone() == (1, 2)
    assert len(router.posts) == 1
    polls = 2 if lose_terminal_upload else 1
    assert router.polled == ["batch-1"] * polls
    assert store.states == [[], [("dispatching", 4)], [("submitted", 4)]] + [[("completed", 4)]] * polls


def test_export_scanner_opens_restored_journal_read_only(planned: tuple[Path, SnapshotStore, str]) -> None:
    """Export a published snapshot without rewriting its DuckDB bytes.

    :param planned: One model's already published plan.
    """
    local, store, _ = planned
    restored = local.with_name("readonly.duckdb")
    output = local.with_name("export")
    store.restore(restored)
    digest = file_digest(restored)
    with duckdb.connect(str(restored), read_only=True) as db:
        export_scanner(db, output)
        assert db.execute(
            "select count(*) from read_parquet(?)", [str(output / "int_scan_requests.parquet")]
        ).fetchone() == (4,)
    assert len(list(output.glob("*.parquet"))) == 11
    assert file_digest(restored) == digest


@pytest.mark.parametrize("fail_on, local_state, posts", [(2, "dispatching", 0), (3, "submitted", 1)])
def test_lost_upload_prevents_send_or_replay(
    planned: tuple[Path, SnapshotStore, str], fail_on: int, local_state: str, posts: int
) -> None:
    """Distinguish a lost pre-POST claim from a lost post-accept acknowledgement.

    :param planned: One model's already published plan.
    :param fail_on: Snapshot attempt to drop, including the initial plan snapshot.
    :param local_state: Committed journal state on the original runner after the upload fails.
    :param posts: Expected physical POSTs before runner replacement.
    """
    local, store, _ = planned
    router = SnapshotRouter(store)
    store.fail_on = fail_on
    with duckdb.connect(str(local)) as db:
        with pytest.raises(RouterError) as error:
            Scanner(db, checkpoint=partial(store.publish, db, local)).dispatch(router, "fixture")
        assert error.value is store.failure
        assert db.execute("select state from int_scan_batches").fetchall() == [(local_state,)]
    assert len(router.posts) == posts

    restored = local.with_name("replacement.duckdb")
    store.restore(restored)
    with duckdb.connect(str(restored)) as db:
        scanner = Scanner(db, checkpoint=partial(store.publish, db, restored))
        assert db.execute("select distinct state from int_scan_attempts").fetchall() == (
            [("dispatching",)] if posts else []
        )
        assert scanner.reconcile(router, "fixture") == 0
        assert scanner.dispatch(router, "fixture") == (0 if posts else 4)
    assert len(router.posts) == 1
    assert router.polled == []


@pytest.mark.parametrize(
    "failure, manifest, attempts, queued",
    [
        (RouterError("Ambiguous POST", possibly_submitted=True), "unknown", "dispatching", 0),
        (RuntimeError("Unexpected POST failure"), "unknown", "dispatching", 0),
        (RouterError("Definite 429", status_code=429), "rate_limited", "rate_limited", 4),
        (RouterError("Definite 403", status_code=403), "rejected", "failed", 0),
    ],
)
def test_post_failure_is_saved_before_rethrow(
    planned: tuple[Path, SnapshotStore, str], failure: BaseException, manifest: str, attempts: str, queued: int
) -> None:
    """Restore the recorded failure, retrying only work definitively released back to the queue.

    :param planned: One model's already published plan.
    :param failure: Simulated transport failure.
    :param manifest: Expected published batch state.
    :param attempts: Expected published attempt state.
    :param queued: Number of items eligible for retry from the restored snapshot.
    """
    local, store, _ = planned
    router = SnapshotRouter(store, failure)
    with duckdb.connect(str(local)) as db:
        with pytest.raises(type(failure)) as error:
            Scanner(db, checkpoint=partial(store.publish, db, local)).dispatch(router, "fixture")
        assert error.value is failure

    restored = local.with_name("replacement.duckdb")
    store.restore(restored)
    with duckdb.connect(str(restored)) as db:
        scanner = Scanner(db, checkpoint=partial(store.publish, db, restored))
        assert db.execute("select state, remote_batch_id from int_scan_batches").fetchall() == [(manifest, None)]
        assert db.execute("select distinct state from int_scan_attempts").fetchall() == [(attempts,)]
        assert scanner.dispatch(router, "fixture") == queued
    assert len(router.posts) == 1 + bool(queued)


@pytest.mark.parametrize(
    "fail_on, posts, restored_states",
    [
        (None, 3, [("size_rejected", 4), ("submitted", 2), ("submitted", 2)]),
        (3, 1, [("dispatching", 4)]),
        (6, 2, [("size_rejected", 4), ("submitted", 2)]),
    ],
)
def test_split_checkpoints_parent_before_each_child(
    planned: tuple[Path, SnapshotStore, str], fail_on: int | None, posts: int, restored_states: list[tuple]
) -> None:
    """Require a saved parent rejection and a fresh durable claim before each physical child POST.

    :param planned: One model's already published plan.
    :param fail_on: Optional snapshot loss before a child POST.
    :param posts: Number of physical POSTs that can safely have occurred.
    :param restored_states: Expected batch rows in a replacement runner.
    """
    local, store, _ = planned
    router = SnapshotRouter(store, RouterError("Definite split rejection", status_code=413))
    store.fail_on = fail_on
    with duckdb.connect(str(local)) as db:
        scanner = Scanner(db, checkpoint=partial(store.publish, db, local))
        if fail_on is None:
            assert scanner.dispatch(router, "fixture") == 4
            assert len(store.states) == 7  # Plan, then claim and outcome for each of three POSTs.
        else:
            with pytest.raises(RouterError) as error:
                scanner.dispatch(router, "fixture")
            assert error.value is store.failure
    assert len(router.posts) == posts

    restored = local.with_name("replacement.duckdb")
    store.restore(restored)
    with duckdb.connect(str(restored)) as db:
        assert db.execute("select state, item_count from int_scan_batches order by 1, 2").fetchall() == restored_states
        assert db.execute("""
            select count(*) from int_scan_batches child join int_scan_batches parent on child.parent_key=parent.batch_key
            where child.state='submitted' and parent.state='size_rejected'
        """).fetchone() == (posts - 1,)
        scanner = Scanner(db, checkpoint=partial(store.publish, db, restored))
        assert scanner.dispatch(router, "fixture") == (2 if fail_on == 6 else 0)

    sent_ids = [item["custom_id"] for _, items in router.batches.values() for item in items]
    assert len(sent_ids) == len(set(sent_ids)) == (0 if fail_on == 3 else 4)
