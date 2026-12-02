from fastapi import APIRouter

from app.api import account, auth, cv, feedback, jobs, matches, profile, tailoring, tracker

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(profile.router)
api_router.include_router(jobs.router)
api_router.include_router(cv.router)
api_router.include_router(matches.router)
api_router.include_router(tailoring.router)
api_router.include_router(tracker.router)
api_router.include_router(feedback.router)
api_router.include_router(account.router)
