from fastapi import FastAPI
from apps.mcp_server.src.api.v1.endpoints import search_router

app = FastAPI(
    title="SRT Integrated Search MCP",
    description="AI 모델을 위한 SRT 통합 조회 및 예매 연결 MCP 서버",
    version="1.0.0",
)

app.include_router(search_router.router, prefix="/api/v1/search")

@app.get("/", summary="Health Check")
def read_root():
    """서버가 정상적으로 실행 중인지 확인하는 기본 엔드포인트입니다."""
    return {"status": "OK", "message": "Welcome to Train Info MCP"}