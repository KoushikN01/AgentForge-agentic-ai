"""Batch intake, status and sequential dispatch."""

from collections import Counter
from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.routes import _run_investigation
from app.db import repository
from app.models.incident_state import Incident, IncidentState, IncidentStatus, Severity

router = APIRouter(prefix="/incident-batches", tags=["incident batches"])
DEFAULT_PRIORITY = {
    Severity.CRITICAL: 1, Severity.HIGH: 2, Severity.MEDIUM: 3, Severity.LOW: 4,
}


class BatchItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=10000)
    severity: Severity = Severity.MEDIUM
    category: str = Field(default="general", min_length=1, max_length=64)
    priority: int | None = Field(default=None, strict=True, ge=1, le=4)


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    incidents: list[BatchItem] = Field(min_length=1, max_length=100)


class BatchSummary(BaseModel):
    batch_id: str
    created_at: datetime
    total: int


class MemberSummary(BaseModel):
    id: str
    title: str
    severity: Severity
    category: str
    priority: int
    status: IncidentStatus


class BatchDetail(BatchSummary):
    status_counts: dict[str, int]
    incidents: list[MemberSummary]


@router.get("")
def list_batches(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                 db: Session = Depends(get_db)) -> list[BatchSummary]:
    return [BatchSummary.model_validate(row, from_attributes=True)
            for row in repository.list_batches(db, limit, offset)]


@router.get("/{batch_id}")
def get_batch(batch_id: str, db: Session = Depends(get_db)) -> BatchDetail:
    rows = repository.batch_rows(db, batch_id)
    if not rows:
        raise HTTPException(status_code=404, detail="Batch not found")
    members = [
        MemberSummary(id=record.id, title=record.title, severity=record.severity,
                      status=record.status, category=member.category, priority=member.priority)
        for member, record in rows
    ]
    return BatchDetail(
        batch_id=batch_id, created_at=min(record.created_at for _, record in rows),
        total=len(members), status_counts=Counter(item.status.value for item in members),
        incidents=members,
    )


@router.post("", status_code=201)
def submit_batch(payload: BatchRequest, db: Session = Depends(get_db)) -> BatchDetail:
    batch_id = str(uuid4())
    entries = []
    for item in payload.incidents:
        incident = Incident(title=item.title, description=item.description, severity=item.severity)
        priority = item.priority if item.priority is not None else DEFAULT_PRIORITY[item.severity]
        entries.append((IncidentState(incident=incident), item.category, priority))
    repository.create_batch(db, batch_id, entries)
    return get_batch(batch_id, db)


class BatchRun(BaseModel):
    batch_id: str
    queued_ids: list[str]


def _run_batch(ids: list[str], services) -> None:
    """Release the transaction before each graph runs. Never auto-approve."""
    for incident_id in ids:
        with services.session_factory.begin() as db:
            state = repository.load_state(db, incident_id)
            if state is None or state.incident.status != IncidentStatus.QUEUED:
                continue
            if repository.claim(db, state, IncidentStatus.IN_PROGRESS) is None:
                continue
        _run_investigation(
            incident_id, services.session_factory, services.amd_client, services.kb_collection,
            services.sample_project_root, services.knowledge_base_root, services.rag_mode,
        )


@router.post("/{batch_id}/investigate", status_code=202)
def investigate_batch(batch_id: str, request: Request, background_tasks: BackgroundTasks,
                      db: Session = Depends(get_db)) -> BatchRun:
    """Reserve the remaining new members together, in priority order."""
    with db.begin():
        states = repository.batch_states(db, batch_id)
        if not states:
            raise HTTPException(status_code=404, detail="Batch not found")
        if any(s.incident.status in (IncidentStatus.QUEUED, IncidentStatus.IN_PROGRESS)
               for s in states):
            raise HTTPException(status_code=409, detail="Batch already active")
        ids = []
        for state in states:
            if state.incident.status != IncidentStatus.NEW:
                continue
            if repository.claim(db, state, IncidentStatus.QUEUED) is None:
                raise HTTPException(status_code=409, detail="Incident already claimed")
            ids.append(state.incident.id)
        if not ids:
            raise HTTPException(status_code=409, detail="No new incidents")
    background_tasks.add_task(_run_batch, ids, request.app.state)
    return BatchRun(batch_id=batch_id, queued_ids=ids)
