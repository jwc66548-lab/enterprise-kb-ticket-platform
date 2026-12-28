"""API 路由汇总。"""

from fastapi import APIRouter

from app.api.routes import chat, knowledge, system, tickets

api_router = APIRouter()
api_router.include_router(system.router)
api_router.include_router(knowledge.router)
api_router.include_router(chat.router)
api_router.include_router(tickets.router)
