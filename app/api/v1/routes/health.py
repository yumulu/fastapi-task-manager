from fastapi import APIRouter, status


router = APIRouter(tags=["system"])


@router.get("/health", status_code=status.HTTP_200_OK)
def health_check() -> dict[str, str]:
    """Return a lightweight liveness response without touching the database."""

    return {"status": "ok"}
