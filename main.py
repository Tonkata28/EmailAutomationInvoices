from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.routers import bundle, emails, evn, info, watch
from app.middleware.logging import log_request
from app.data.data import create_db_and_tables
from app.services.watch import renew_watch
from app.config import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    # creates missing tables (safe to run every time)
    create_db_and_tables()

    # every (re)start also renews the Gmail watch, so a wake-up on Render keeps it alive too
    try:
        renew_watch()
    except Exception as e:
        print(f"Could not renew Gmail watch on startup: {e}")

    yield


app = FastAPI(lifespan=lifespan)

# API routers
app.include_router(emails.router)
app.include_router(info.router)
app.include_router(watch.router)
app.include_router(evn.router)
app.include_router(bundle.router)


app.middleware("http")(log_request)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  #
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=settings.port, reload=settings.debug)
