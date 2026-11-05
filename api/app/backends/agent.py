"""Agent backend (spec 3.3-3.5, D9): BYO EC2 and self-hosted machines pull work; nothing is pushed to them.

The scheduler never contacts a machine. Agents long-poll `GET /agent/v1/claim`; this module turns a claimed
run into the agent's payload and tells agents which of their runs were cancelled.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Machine, Run
from app.models.runs import ACTIVE_STATUSES
from app.services.runctx import build_payload


def claim_payload(db: Session, run: Run) -> dict:
    return build_payload(db, run).to_agent_json()


def cancelled_runs(db: Session, machine: Machine) -> list[str]:
    rows = db.scalars(
        select(Run.id).where(
            Run.claimed_by == machine.id, Run.status.in_(ACTIVE_STATUSES), Run.cancel_requested.is_(True)
        )
    ).all()
    return [str(r) for r in rows]


def unknown_runs(db: Session, machine: Machine, reported: list[str]) -> list[str]:
    """Runs the agent still executes but the platform no longer assigns to it (e.g. re-queued)."""
    if not reported:
        return []
    active = {
        str(r)
        for r in db.scalars(
            select(Run.id).where(Run.claimed_by == machine.id, Run.status.in_(ACTIVE_STATUSES))
        ).all()
    }
    return [r for r in reported if r not in active]
