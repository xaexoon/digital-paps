# src/web_server/main_api_server.py
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from typing import Optional, List
import asyncio
import os

from src.param.shuttle_run_standard import get_all_stages
from src.services.audio_service import get_audio_service
from src.logger.logger import get_logger

router = APIRouter()
logger = get_logger('APIServer')

measurement_manager = None


# ==================== 웹소켓 관리 ====================

class WebSocketManager:
    """웹소켓 연결 관리"""

    def __init__(self):
        self.connections: List[WebSocket] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop):
        self._loop = loop

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.connections.append(websocket)
        logger.info(f"🔌 웹소켓 연결 (총 {len(self.connections)}개)")

        # 연결 시 현재 센서 상태 전송
        if measurement_manager:
            status = measurement_manager.get_status()
            await websocket.send_json({
                "type": "sensor_status",
                "data": {
                    "connected": status["sensor"]["is_connected"],
                    "port": status["sensor"]["port"]
                }
            })

    def disconnect(self, websocket: WebSocket):
        if websocket in self.connections:
            self.connections.remove(websocket)
        logger.info(f"🔌 웹소켓 해제 (총 {len(self.connections)}개)")

    async def broadcast(self, message: dict):
        """모든 클라이언트에 전송"""
        for ws in self.connections.copy():
            try:
                await ws.send_json(message)
            except:
                self.disconnect(ws)

    def send(self, message: dict):
        """동기 함수에서 호출"""
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(message), self._loop)


ws_manager = WebSocketManager()


# ==================== 콜백 ====================

def on_sensor_data(data: dict):
    """실시간 센서 데이터 → 웹소켓 전송"""

    # shuttle_run_state는 그대로 전송
    if data.get("type") == "shuttle_run_state":
        ws_manager.send(data)
        return

    exercise = data.get("exercise")

    # 50m 달리기 - 전체 데이터 전송
    if exercise == "50mRun":
        ws_manager.send({
            "type": "sensor_data",
            "data": data
        })
    # 왕복달리기 - 전체 데이터 전송 (레인별 카운트 포함)
    elif exercise == "shuttleRun":
        ws_manager.send({
            "type": "sensor_data",
            "data": data
        })
    elif exercise == "bodyMeasurement":
        ws_manager.send({
            "type": "sensor_data",
            "data": data
        })
    elif exercise == "rollingUp":
        ws_manager.send({"type": "sensor_data", "data": data})
    # 기타 운동 - value만 전송
    else:
        ws_manager.send({
            "type": "sensor_data",
            "data": {
                "exercise": exercise,
                "value": data.get("value", 0)
            }
        })


def on_tag_detected(tag_data: dict):
    """태그 인식 → 웹소켓 전송"""
    ws_manager.send({
        "type": "tag_detected",
        "data": tag_data
    })


def on_measurement_complete(result: dict):
    """측정 완료 → 웹소켓 전송"""
    ws_manager.send({
        "type": "measurement_complete",
        "data": result
    })


def on_sensor_status(connected: bool, port: str):
    """센서 연결 상태 → 웹소켓 전송"""
    ws_manager.send({
        "type": "sensor_status",
        "data": {"connected": connected, "port": port}
    })


# ==================== 초기화 ====================

def init_measurement_manager(config: dict):
    """초기화"""
    global measurement_manager

    # 여기서 import (순환 참조 방지)
    from src.services.measurement.manager import MeasurementManager

    measurement_manager = MeasurementManager(
        sensor_port=config['sensor_port'],
        tag_port=config['tag_port'],
        baudrate=config.get('baudrate', 115200),
        on_sensor_data=on_sensor_data,
        on_tag=on_tag_detected,
        on_complete=on_measurement_complete,
        on_sensor_status=on_sensor_status
    )

    result = measurement_manager.connect_all()
    logger.info(f"🔌 연결: 센서={result['sensor']}, 태그={result['tag_reader']}")

    return result


# ==================== 웹소켓 ====================

@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    ws_manager.set_loop(asyncio.get_event_loop())
    await ws_manager.connect(websocket)

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


# ==================== API ====================

class FinalResultRequest(BaseModel):
    exercise_type: str
    unit: Optional[str] = ""
    # 악력
    right_1: Optional[float] = None
    right_2: Optional[float] = None
    left_1: Optional[float] = None
    left_2: Optional[float] = None
    # 멀리뛰기
    jump_1: Optional[float] = None
    jump_2: Optional[float] = None
    # 단일 측정
    value: Optional[float] = None
    grade: Optional[int] = None
    # 50m 달리기
    lane_id: Optional[int] = None
    # 신체 측정
    height: Optional[float] = None
    weight: Optional[float] = None
    # ★ 측정 모드 (1명/2명)
    player_mode: Optional[int] = 1


class StartMeasurementRequest(BaseModel):
    """★ 측정 시작 요청 (active_lanes 포함)"""
    active_lanes: Optional[List[int]] = None


class Start50mRequest(BaseModel):
    lane_id: int
    start_time: str  # ISO format: "2026-01-20T16:32:16.123456"


@router.post("/api/start/{exercise_type}")
async def start_measurement(exercise_type: str, request: StartMeasurementRequest = None):
    """★ 측정 시작 - active_lanes 지원"""
    if not measurement_manager:
        raise HTTPException(status_code=500, detail="초기화되지 않음")

    active_lanes = None
    if request and request.active_lanes:
        active_lanes = request.active_lanes

    # ★ 카운트다운 없는 종목은 바로 시작 사운드 재생
    if exercise_type not in ("50mRun", "shuttleRun"):
        audio = get_audio_service()
        if audio:
            src_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            filepath = os.path.join(src_dir, "param", "audio", "start_audio.mp3")
            if os.path.exists(filepath):
                audio.play_file(filepath)

    result = measurement_manager.start_measurement(exercise_type, active_lanes=active_lanes)

    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["message"])

    return result


@router.post("/api/stop/{exercise_type}")
async def stop_measurement(exercise_type: str):
    """측정 종료"""
    if not measurement_manager:
        raise HTTPException(status_code=500, detail="초기화되지 않음")

    return measurement_manager.stop_measurement()


@router.post("/api/result")
async def set_result(request: FinalResultRequest):
    """최종 결과 저장"""
    if not measurement_manager:
        raise HTTPException(status_code=500, detail="초기화되지 않음")
    logger.info(f"📥 결과 저장 요청: {request.dict()}")
    return measurement_manager.set_final_result(request.dict())


@router.get("/api/status")
async def get_status():
    """상태 조회"""
    if not measurement_manager:
        return {"error": "초기화되지 않음"}

    return measurement_manager.get_status()


# ==================== 50m 달리기 전용 API ====================

@router.post("/api/50m/start")
async def start_50m_lane(request: Start50mRequest):
    """50m 레인 출발 시간 등록"""
    if not measurement_manager:
        raise HTTPException(status_code=500, detail="초기화되지 않음")

    logger.info(f"🏃 50m 출발: 레인={request.lane_id}, 시간={request.start_time}")
    result = measurement_manager.start_50m_lane(request.lane_id, request.start_time)

    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["message"])

    return result


@router.get("/api/50m/results")
async def get_50m_results():
    """50m 결과 조회"""
    if not measurement_manager:
        raise HTTPException(status_code=500, detail="초기화되지 않음")

    return measurement_manager.get_50m_results()


@router.post("/api/50m/clear")
async def clear_50m_data():
    """50m 데이터 초기화"""
    if not measurement_manager:
        raise HTTPException(status_code=500, detail="초기화되지 않음")

    return measurement_manager.clear_50m_data()


# ==================== 왕복달리기 전용 API ====================

@router.get("/api/shuttleRun/stages")
async def get_shuttle_run_stages():
    """왕복달리기 스테이지 기준표 조회"""

    return {
        "success": True,
        "stages": get_all_stages()
    }


# ==================== 오디오 재생 API ====================

@router.post("/api/audio/play/{audio_name}")
async def play_audio(audio_name: str):
    """★ 음성파일 재생 (예: /api/audio/play/start_audio)"""
    audio = get_audio_service()
    if not audio:
        raise HTTPException(status_code=500, detail="오디오 서비스 초기화 안됨")

    # src/param/audio/ 폴더에서 파일 찾기
    # main_api_server.py 위치: src/web_server/main_api_server.py
    src_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    base_dir = os.path.join(src_dir, "param", "audio")

    # 확장자 없이 이름만 왔을 때 mp3, wav 순서로 찾기
    filepath = None
    for ext in ['.mp3', '.wav', '.ogg']:
        candidate = os.path.join(base_dir, audio_name + ext)
        if os.path.exists(candidate):
            filepath = candidate
            break

    # 확장자 포함해서 왔을 때
    if not filepath:
        candidate = os.path.join(base_dir, audio_name)
        if os.path.exists(candidate):
            filepath = candidate

    if not filepath:
        raise HTTPException(status_code=404, detail=f"파일 없음: {audio_name}")

    result = audio.play_file(filepath)
    return {"success": result, "file": filepath}