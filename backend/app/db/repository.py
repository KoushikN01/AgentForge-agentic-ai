"""
The one place that translates between IncidentState (the app's Pydantic
model, used everywhere else) and IncidentRecord (the SQLAlchemy row).
Nothing outside this module touches SQLAlchemy models directly.
"""

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, defer

from app.db.models import ApprovalRecord, BatchMember, IncidentRecord
from app.models.incident_state import IncidentState, IncidentStatus


def save_state(session: Session, state: IncidentState) -> None:
    """Insert or update the row for state.incident.id with its full current state."""
    record = session.get(IncidentRecord, state.incident.id)
    if record is None:
        record = IncidentRecord(id=state.incident.id)
        session.add(record)

    record.title = state.incident.title
    record.severity = state.incident.severity.value
    record.status = state.incident.status.value
    record.retry_count = state.retry_count
    record.state_json = state.model_dump_json()
    session.commit()


def load_state(session: Session, incident_id: str) -> IncidentState | None:
    record = session.get(IncidentRecord, incident_id)
    if record is None:
        return None
    return IncidentState.model_validate_json(record.state_json)


def list_incident_records(session: Session) -> list[IncidentRecord]:
    return session.query(IncidentRecord).order_by(IncidentRecord.created_at.desc()).all()


def record_approval(session: Session, incident_id: str, approved: bool) -> None:
    session.add(ApprovalRecord(incident_id=incident_id, approved=approved))
    session.commit()


def list_approvals(session: Session, incident_id: str) -> list[ApprovalRecord]:
    return (
        session.query(ApprovalRecord)
        .filter(ApprovalRecord.incident_id == incident_id)
        .order_by(ApprovalRecord.decided_at)
        .all()
    )


def create_batch(session: Session, batch_id: str, entries: list[tuple[IncidentState, str, int]]) -> None:
    """One transaction for all incidents and their membership rows."""
    with session.begin():
        members = []
        for position, (state, category, priority) in enumerate(entries):
            incident = state.incident
            session.add(IncidentRecord(
                id=incident.id, title=incident.title, severity=incident.severity.value,
                status=incident.status.value, retry_count=state.retry_count,
                state_json=state.model_dump_json(), created_at=incident.created_at,
            ))
            members.append(BatchMember(
                incident_id=incident.id, batch_id=batch_id, position=position,
                category=category, priority=priority,
            ))
        session.flush()  # Insert parents first, without committing them.
        session.add_all(members)


def batch_rows(session: Session, batch_id: str):
    query = (
        select(BatchMember, IncidentRecord)
        .join(IncidentRecord)
        .options(defer(IncidentRecord.state_json))
        .where(BatchMember.batch_id == batch_id)
        .order_by(BatchMember.priority, BatchMember.position)
    )
    return session.execute(query).all()


def list_batches(session: Session, limit: int, offset: int):
    created = func.min(IncidentRecord.created_at).label("created_at")
    query = (
        select(BatchMember.batch_id, created, func.count().label("total"))
        .join(IncidentRecord)
        .group_by(BatchMember.batch_id)
        .order_by(created.desc(), BatchMember.batch_id)
        .limit(limit).offset(offset)
    )
    return session.execute(query).all()


def claim(session: Session, state: IncidentState, target: IncidentStatus) -> IncidentState | None:
    """Compare and set both representations. The caller owns the transaction."""
    incident = state.incident.model_copy(update={"status": target})
    claimed = state.model_copy(update={"incident": incident})
    result = session.execute(
        update(IncidentRecord)
        .where(IncidentRecord.id == incident.id,
               IncidentRecord.status == state.incident.status.value)
        .values(status=target.value, state_json=claimed.model_dump_json())
        .execution_options(synchronize_session=False)
    )
    return claimed if result.rowcount == 1 else None


def batch_states(session: Session, batch_id: str) -> list[IncidentState]:
    query = (
        select(IncidentRecord.state_json)
        .join(BatchMember)
        .where(BatchMember.batch_id == batch_id)
        .order_by(BatchMember.priority, BatchMember.position)
    )
    return [IncidentState.model_validate_json(raw) for raw in session.scalars(query)]
