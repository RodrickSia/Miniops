"""The Postgres run queue: concurrent claimers never take the same run (D5)."""

import threading
import uuid
from datetime import timedelta

from app.db import session_scope, utcnow
from app.models import Machine, Project, Run, User
from app.models.compute import MACHINE_OFFLINE, MACHINE_ONLINE
from app.models.runs import COMPUTE_MACHINE, COMPUTE_SERVERLESS, QUEUED, RUNNING
from app.scheduler.queue import claim_for_machine, mark_offline_machines, project_usage, quota_block_reason


def _setup(machines: int = 4, runs: int = 40) -> tuple[uuid.UUID, list[uuid.UUID]]:
    with session_scope() as db:
        user = User(username="u", password_hash="x")
        project = Project(slug="q", name="Q")
        db.add_all([user, project])
        db.flush()
        ids = []
        for i in range(machines):
            m = Machine(
                project_id=project.id,
                name=f"m{i}",
                type="self_hosted",
                status=MACHINE_ONLINE,
                labels=["runner"],
            )
            db.add(m)
            db.flush()
            ids.append(m.id)
        for i in range(runs):
            db.add(
                Run(
                    project_id=project.id,
                    name=f"r{i}",
                    compute_type=COMPUTE_MACHINE,
                    image="img",
                    status=QUEUED,
                )
            )
        db.commit()
        return project.id, ids


def test_concurrent_claims_never_double_claim():
    _, machine_ids = _setup(machines=6, runs=60)
    claimed: list[uuid.UUID] = []
    lock = threading.Lock()

    def worker(machine_id):
        while True:
            with session_scope() as db:
                machine = db.get(Machine, machine_id)
                machine.status = MACHINE_ONLINE  # keep claiming even though the machine is now busy
                run = claim_for_machine(db, machine)
                db.commit()
                if run is None:
                    return
                with lock:
                    claimed.append(run.id)

    threads = [threading.Thread(target=worker, args=(mid,)) for mid in machine_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(claimed) == 60
    assert len(set(claimed)) == 60


def test_runs_match_labels_and_pinned_machine():
    with session_scope() as db:
        project = Project(slug="lbl", name="L")
        db.add(project)
        db.flush()
        serving = Machine(
            project_id=project.id, name="s", type="self_hosted", status=MACHINE_ONLINE, labels=["serving"]
        )
        runner = Machine(
            project_id=project.id, name="r", type="self_hosted", status=MACHINE_ONLINE, labels=["runner"]
        )
        db.add_all([serving, runner])
        db.flush()
        job = Run(
            project_id=project.id,
            name="job",
            compute_type=COMPUTE_MACHINE,
            image="i",
            required_label="runner",
        )
        pinned = Run(
            project_id=project.id,
            name="pinned",
            compute_type=COMPUTE_MACHINE,
            image="i",
            machine_id=serving.id,
        )
        db.add_all([job, pinned])
        db.commit()
        assert claim_for_machine(db, serving).name == "pinned"
        assert claim_for_machine(db, serving) is None  # the runner job needs the runner label
        assert claim_for_machine(db, runner).name == "job"


def test_offline_machine_requeues_its_runs():
    with session_scope() as db:
        project = Project(slug="off", name="O")
        db.add(project)
        db.flush()
        machine = Machine(
            project_id=project.id,
            name="m",
            type="self_hosted",
            status=MACHINE_ONLINE,
            labels=["runner"],
            last_heartbeat_at=utcnow() - timedelta(minutes=5),
        )
        db.add(machine)
        db.flush()
        run = Run(
            project_id=project.id,
            name="r",
            compute_type=COMPUTE_MACHINE,
            image="i",
            status=RUNNING,
            claimed_by=machine.id,
            attempt=1,
        )
        db.add(run)
        db.commit()
        assert mark_offline_machines(db) == [machine.id]
        db.commit()
        db.refresh(run)
        db.refresh(machine)
        assert machine.status == MACHINE_OFFLINE
        assert run.status == QUEUED and run.claimed_by is None and "Re-queued" in run.message


def test_quota_blocks_when_slots_are_used():
    with session_scope() as db:
        project = Project(slug="quota", name="Quota", max_concurrent_runs=1, max_cpu_hours_per_day=100)
        db.add(project)
        db.flush()
        busy = Run(
            project_id=project.id,
            name="busy",
            compute_type=COMPUTE_SERVERLESS,
            image="i",
            status=RUNNING,
            size="medium",
            started_at=utcnow() - timedelta(hours=1),
        )
        waiting = Run(project_id=project.id, name="next", compute_type=COMPUTE_SERVERLESS, image="i")
        db.add_all([busy, waiting])
        db.commit()
        usage = project_usage(db, project.id)
        assert usage["concurrent_runs"] == 1
        assert 1.9 < usage["cpu_hours_today"] <= 2.01 or utcnow().hour == 0  # medium = 2 vCPU for 1 hour
        assert "run slot" in quota_block_reason(db, project, waiting)
        project.max_concurrent_runs = 5
        project.max_cpu_hours_per_day = 1
        assert "CPU quota" in quota_block_reason(db, project, waiting)
