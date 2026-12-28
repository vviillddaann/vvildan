from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi_pagination import add_pagination
from starlette.middleware.sessions import SessionMiddleware

from src.admin import setup_admin
from src.alerts.service import api_lifespan
from src.config import get_settings
from src.routers import api_router

app = FastAPI(lifespan=api_lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=get_settings().SECRET_KEY,
    https_only=get_settings().MODE == "PROD",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)
setup_admin(app)


@app.get("/health", include_in_schema=False)
async def health() -> dict[str, str]:
    return {"status": "ok"}


add_pagination(app)
