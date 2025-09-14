from fastapi import FastAPI
from .api.v1.endpoints import search_router
from .api.v1.endpoints import booking_router

app = FastAPI(
    title="KTX/SRT Integrated Search MCP",
    description="AI 모델을 위한 KTX/SRT 통합 조회 및 예매 연결 MCP 서버",
    version="1.0.0",
)

app.include_router(search_router.router, prefix="/api/v1")
app.include_router(booking_router.router, prefix="/api/v1")

@app.get("/")
def read_root():
    return {"message": "MCP Server is running"}