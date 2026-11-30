from __future__ import annotations

from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Depends, Form, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.api.schemas import RegisterRequest, TokenRequest, TokenResponse
from app.core.security import (
    create_access_token,
    decrypt_text,
    encrypt_text,
    hash_email,
    hash_password,
    verify_password,
)
from app.db.session import get_db
from app.models.entities import User

router = APIRouter(prefix="/auth", tags=["auth"])


def _authenticate(
    email: str,
    password: str,
    session: Session,
) -> TokenResponse:
    lookup_hash = hash_email(email)
    user = session.scalar(
        select(User).where(User.email_lookup_hash == lookup_hash)
    )
    password_is_valid = verify_password(
        password,
        user.password_hash if user is not None else None,
    )
    if user is None or not password_is_valid or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return TokenResponse(access_token=create_access_token(user.id))


@router.post("/register", response_model=TokenResponse, status_code=201)
def register(
    payload: RegisterRequest,
    session: Session = Depends(get_db),
) -> TokenResponse:
    lookup_hash = hash_email(str(payload.email))
    existing_user = session.scalar(
        select(User.id).where(User.email_lookup_hash == lookup_hash)
    )
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        id=uuid.uuid4(),
        email_encrypted=encrypt_text(str(payload.email).strip().casefold()),
        email_lookup_hash=lookup_hash,
        password_hash=hash_password(payload.password),
        consented_at=datetime.now(timezone.utc),
        consent_version=payload.consent_version,
    )
    access_token = create_access_token(user.id)
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from None
    return TokenResponse(access_token=access_token)


@router.post("/login", response_model=TokenResponse)
def login(
    payload: TokenRequest,
    session: Session = Depends(get_db),
) -> TokenResponse:
    return _authenticate(str(payload.email), payload.password, session)


@router.post("/token", response_model=TokenResponse)
def create_token(
    username: str = Form(...),
    password: str = Form(...),
    session: Session = Depends(get_db),
) -> TokenResponse:
    return _authenticate(username, password, session)


@router.get("/me")
def read_current_user(
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    return {
        "id": str(user.id),
        "email": decrypt_text(user.email_encrypted),
    }
