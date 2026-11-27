from fastapi import APIRouter

from app.api.v1.routes import audit_logs, auth, tasks, users

# Business routers are added here as their implementation stages land.
api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(tasks.router)
api_router.include_router(audit_logs.router)
