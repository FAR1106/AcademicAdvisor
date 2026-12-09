"""Aggregates all API routers under /api."""
from fastapi import APIRouter

from backend.app.admin.router import router as admin_router
from backend.app.auth.router import router as auth_router
from backend.app.chat.router import router as chat_router
from backend.app.datasets.router import router as datasets_router
from backend.app.evaluation.router import router as evaluation_router
from backend.app.institutions.router import router as institutions_router
from backend.app.models.router import router as models_router
from backend.app.students.router import router as catalog_router

api_router = APIRouter()
for r in (auth_router, institutions_router, admin_router, datasets_router, catalog_router, chat_router, models_router,
          evaluation_router):
    api_router.include_router(r)
