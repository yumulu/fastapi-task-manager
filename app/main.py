from fastapi import FastAPI

from app.api.v1.router import api_router
from app.api.v1.routes.health import router as health_router
from app.core.config import get_settings
from app.core.error_handlers import register_exception_handlers


settings = get_settings()

# ``debug`` stays off in normal runs: with debug on, Starlette replaces the
# generic 500 handler with a traceback page, which would leak internals.
app = FastAPI(title=settings.app_name, debug=settings.debug)

register_exception_handlers(app)
app.include_router(health_router)
app.include_router(api_router, prefix=settings.api_v1_prefix)
