from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.api.schemas import FeedbackCreate, FeedbackResponse
from app.db.session import get_db
from app.models.entities import FeedbackEvent, Job, User

router = APIRouter(prefix="/feedback", tags=["feedback"])


@router.post("", response_model=FeedbackResponse, status_code=201)
def record_feedback(
    payload: FeedbackCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> FeedbackResponse:
    if session.get(Job, payload.job_id) is None:
        raise HTTPException(status_code=404, detail="Job not found")
    event = FeedbackEvent(
        user_id=user.id,
        job_id=payload.job_id,
        action=payload.action,
    )
    session.add(event)
    session.commit()
    session.refresh(event)
    return FeedbackResponse(
        id=event.id,
        job_id=event.job_id,
        action=event.action,
        created_at=event.created_at,
    )


@router.get("", response_model=list[FeedbackResponse])
def list_feedback(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[FeedbackResponse]:
    events = session.scalars(
        select(FeedbackEvent)
        .where(FeedbackEvent.user_id == user.id)
        .order_by(FeedbackEvent.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [
        FeedbackResponse(
            id=event.id,
            job_id=event.job_id,
            action=event.action,
            created_at=event.created_at,
        )
        for event in events
    ]
