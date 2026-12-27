import secrets

from fastapi import APIRouter, Header, HTTPException, status

from app.config import settings
from app.services.evn import process_evn_invoices

router = APIRouter(prefix="/api/v1/evn", tags=["evn"])


@router.post("/scrape")
def scrape(x_cron_secret: str | None = Header(default=None)):
    """Manual EVN check. Normally EVN is fetched only when the notify@efaktura.bg email arrives.
    Safe to call again: known invoices are skipped."""
    if x_cron_secret is None or not secrets.compare_digest(x_cron_secret, settings.cron_secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid cron secret")

    return process_evn_invoices()
