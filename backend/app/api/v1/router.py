"""Combine all active API v1 routers."""

from fastapi import APIRouter

from backend.app.api.v1 import (
    auth,
    chat,
    documents,
    exports,
    generation,
    jobs,
    questions,
    topics,
    workspaces,
)

api_router = APIRouter()


@api_router.get("/health", tags=["health"])
def health_check() -> dict[str, str]:
    return {"status": "ok"}


api_router.include_router(auth.router)
api_router.include_router(workspaces.router)
api_router.include_router(documents.router)
api_router.include_router(jobs.router)
api_router.include_router(topics.router)
api_router.include_router(questions.router)
api_router.include_router(generation.router)
api_router.include_router(exports.router)
api_router.include_router(chat.router)
