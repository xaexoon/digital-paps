# src/web_server/web_server.py
import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
import os

from .main_api_server import router as api_router, init_measurement_manager
from src.services.result_service import init_result_service
from src.logger.logger import get_logger
from src.services.audio_service import init_audio_service

logger = get_logger('WebServer')

app = FastAPI(title="Digital PAPS Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

app.include_router(api_router)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BUILD_DIR = os.path.join(BASE_DIR, "..", "..", "web_build")
BUILD_DIR = os.path.abspath(BUILD_DIR)

if os.path.exists(os.path.join(BUILD_DIR, "static")):
    app.mount("/static", StaticFiles(directory=os.path.join(BUILD_DIR, "static")), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(BUILD_DIR, "index.html"))


@app.get("/{path:path}")
def serve_react(path: str):
    file_path = os.path.join(BUILD_DIR, path)
    if os.path.exists(file_path) and os.path.isfile(file_path):
        return FileResponse(file_path)
    return FileResponse(os.path.join(BUILD_DIR, "index.html"))


def start_web_server(config: dict):
    """웹 서버 시작"""
    logger.info("웹서버 프로세스 시작")

    init_measurement_manager(config)
    init_audio_service()
    init_result_service(config.get('server_ip', '110.165.16.135:8000'))
    logger.info(f"📊 MeasurementManager 초기화 완료")
    logger.info(f"   센서: {config['sensor_port']}")
    logger.info(f"   태그: {config['tag_port']}")



    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info",
        log_config=None
    )