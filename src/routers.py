"""Every HTTP router of the API, as one."""

from fastapi import APIRouter

from src.auth.routers import auth_router
from src.matches import matches_router
from src.messages import messages_router
from src.requests import requests_router
from src.search import search_router
from src.support.routers import support_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(requests_router)
api_router.include_router(matches_router)
api_router.include_router(messages_router)
api_router.include_router(search_router)
api_router.include_router(support_router)
