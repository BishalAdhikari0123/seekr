from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, selectinload

from app.api.dependencies import get_current_user
from app.api.schemas import ProfileResponse, ProfileUpdate
from app.db.session import get_db
from app.models.entities import Skill, User, UserPreferences
from app.pipeline.skills import SkillExtractor

router = APIRouter(prefix="/profile", tags=["profile"])
_skill_extractor = SkillExtractor()


def _canonicalize_profile_skills(values: list[str]) -> list[str]:
    canonical_names: list[str] = []
    for value in values:
        clean_value = " ".join(value.split())
        if not clean_value or len(clean_value) > 150:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Skill names must contain between 1 and 150 characters",
            )
        matches = _skill_extractor.extract(clean_value)
        if len(matches) > 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Provide one skill per entry",
            )
        canonical_names.append(matches[0] if matches else clean_value)
    return list(dict.fromkeys(canonical_names))


def replace_user_skills(
    session: Session,
    user: User,
    values: list[str],
) -> list[Skill]:
    canonical_names = _canonicalize_profile_skills(values)
    if not canonical_names:
        user.skills = []
        return []
    skill_values = [
        {
            "id": uuid.uuid4(),
            "canonical_name": name,
            "aliases": [],
        }
        for name in canonical_names
    ]
    session.execute(
        pg_insert(Skill)
        .values(skill_values)
        .on_conflict_do_nothing(index_elements=[Skill.canonical_name])
    )
    skills = list(
        session.scalars(
            select(Skill).where(Skill.canonical_name.in_(canonical_names))
        ).all()
    )
    user.skills = skills
    return skills


def _serialize_profile(
    preferences: UserPreferences | None,
    skills: list[Skill],
) -> ProfileResponse:
    return ProfileResponse(
        skills=sorted(skill.canonical_name for skill in skills),
        seniority=preferences.seniority if preferences else None,
        target_titles=preferences.target_titles if preferences else [],
        preferred_locations=preferences.preferred_locations if preferences else [],
        work_modes=preferences.work_modes if preferences else [],
        minimum_salary=preferences.minimum_salary if preferences else None,
        maximum_salary=preferences.maximum_salary if preferences else None,
        salary_currency=preferences.salary_currency if preferences else None,
        salary_period=preferences.salary_period if preferences else None,
        blacklisted_companies=(
            preferences.blacklisted_companies if preferences else []
        ),
    )


@router.get("", response_model=ProfileResponse)
def get_profile(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ProfileResponse:
    profile_user = session.scalar(
        select(User)
        .options(selectinload(User.skills), selectinload(User.preferences))
        .where(User.id == user.id)
    )
    if profile_user is None:
        raise HTTPException(status_code=404, detail="User profile not found")
    return _serialize_profile(profile_user.preferences, profile_user.skills)


@router.put("", response_model=ProfileResponse)
def update_profile(
    payload: ProfileUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ProfileResponse:
    preference = session.get(UserPreferences, user.id)
    if preference is None:
        preference = UserPreferences(user_id=user.id)
        session.add(preference)

    preference.seniority = payload.seniority
    preference.target_titles = payload.target_titles
    preference.preferred_locations = payload.preferred_locations
    preference.work_modes = payload.work_modes
    preference.minimum_salary = payload.minimum_salary
    preference.maximum_salary = payload.maximum_salary
    preference.salary_currency = (
        payload.salary_currency.upper() if payload.salary_currency else None
    )
    preference.salary_period = payload.salary_period
    preference.blacklisted_companies = payload.blacklisted_companies

    profile_user = session.get(User, user.id)
    if profile_user is None:
        raise HTTPException(status_code=404, detail="User profile not found")
    skills = replace_user_skills(session, profile_user, payload.skills)
    session.commit()
    session.refresh(preference)
    return _serialize_profile(preference, skills)
