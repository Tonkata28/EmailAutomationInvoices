import secrets

from fastapi import APIRouter, Header, HTTPException, status

from app.config import settings
from app.services.bundle import bundle_status, try_send_bundle

router = APIRouter(prefix="/api/v1/bundle", tags=["bundle"])


def _check_secret(x_cron_secret: str | None) -> None:
    if x_cron_secret is None or not secrets.compare_digest(x_cron_secret, settings.cron_secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid cron secret")


@router.get("/status")
def get_status(x_cron_secret: str | None = Header(default=None)):
    """Which providers are already collected for this month's draft and which are still missing."""
    _check_secret(x_cron_secret)
    return bundle_status()


@router.post("/send")
def send(force: bool = False, x_cron_secret: str | None = Header(default=None)):
    """
    Makes the monthly draft. Without force it only does so when all providers are collected.
    force=true (used by the deadline job on the 25th) makes it with whatever was collected.
    """
    _check_secret(x_cron_secret)
    return try_send_bundle(force=force)
