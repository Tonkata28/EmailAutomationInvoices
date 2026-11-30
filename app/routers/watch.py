import secrets

from fastapi import APIRouter, Header, HTTPException, status

from app.config import settings
from app.services.watch import renew_watch

router = APIRouter(prefix="/api/v1/watch", tags=["watch"])


@router.post("/renew")
def renew(x_cron_secret: str | None = Header(default=None)):
    """Called daily by the scheduled GitHub Action (.github/workflows/renew-watch.yml)."""
    if x_cron_secret is None or not secrets.compare_digest(x_cron_secret, settings.cron_secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid cron secret")

    return renew_watch()
