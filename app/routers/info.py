from fastapi import APIRouter


router = APIRouter(prefix="/api")

@router.get("/info")
def get_info():
    return {
        "name": "Email Invoice Automation",
        "spec": "This is an automation regarding extracting invoices from emails and forwarding them to a specified accountant email."
    }

@router.get("/health")
def health():
    # cheap endpoint for the keep-alive ping: no database, no Gmail calls
    return {"status": "ok"}
