# src/services/measurement/run_50m.py
"""50m 달리기 측정"""

import os
from typing import Dict, Optional
from datetime import datetime, timezone
from src.logger.logger import get_logger

logger = get_logger('Run50mMeasurement')

# 오디오 파일 기본 경로 (src/param/audio/)
_AUDIO_BASE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "param", "audio"
)


def _find_audio_file(name: str) -> Optional[str]:
    """src/param/audio/ 에서 파일 찾기 (mp3 > wav > ogg 순)"""
    for ext in ['.mp3', '.wav', '.ogg']:
        path = os.path.join(_AUDIO_BASE_DIR, f"{name}{ext}")
        if os.path.exists(path):
            logger.info(f"🔊 오디오 파일 발견: {path}")
            return path
    logger.warning(f"⚠️ 오디오 파일 없음: {_AUDIO_BASE_DIR}/{name}.*")
    return None


class Run50mMeasurement:
    """50m 달리기 - 레인별 시간 측정"""

    exercise_type = "50mRun"
    display_name = "50m 달리기"
    unit = "초"

    def __init__(self, audio_service=None):
        self._is_measuring: bool = False
        self._current_value: float = 0
        self._last_value: float = 0
        self._lane_start_times: Dict[int, datetime] = {}
        self._lane_results: Dict[int, float] = {}
        self._audio_service = audio_service
        self._start_audio_path: Optional[str] = _find_audio_file("run_start")

    def start(self) -> Dict:
        """측정 시작"""
        self._is_measuring = True
        self._lane_start_times = {}
        self._lane_results = {}

        # ★ 시작음 재생
        if self._audio_service and self._start_audio_path:
            logger.info(f"🔊 50m 시작음 재생: {self._start_audio_path}")
            self._audio_service.play_file(self._start_audio_path, blocking=False)

        return {"success": True, "message": f"{self.display_name} 측정 시작"}

    def stop(self) -> Dict:
        """측정 종료"""
        self._is_measuring = False
        return {"success": True, "results": self._lane_results.copy()}

    def start_lane(self, lane_id: int, start_time: datetime = None) -> Dict:
        """레인 출발 시간 등록"""
        if start_time is None:
            start_time = datetime.now()

        self._lane_start_times[lane_id] = start_time
        self._lane_results.pop(lane_id, None)

        return {
            "success": True,
            "lane_id": lane_id,
            "start_time": start_time.isoformat()
        }

    def process_sensor_data(self, data: Dict) -> Optional[Dict]:
        """50m 도착 센서 데이터 처리"""
        lane_id = data.get("lane_id", 1)

        start_time = self._lane_start_times.get(lane_id)

        if not start_time:
            return {
                "exercise": self.exercise_type,
                "lane_id": lane_id,
                "event": "arrival_detected",
                "message": "출발 시간 미등록",
                "timestamp": datetime.now().isoformat()
            }

        if lane_id in self._lane_results:
            return None

        # timezone-aware datetime 사용
        end_time = datetime.now(timezone.utc)

        # start_time이 naive이면 UTC로 변환
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)

        elapsed = round((end_time - start_time).total_seconds(), 2)

        self._lane_results[lane_id] = elapsed
        self._current_value = elapsed
        self._last_value = elapsed

        return {
            "exercise": self.exercise_type,
            "lane_id": lane_id,
            "value": elapsed,
            "event": "finish",
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat()
        }

    def get_results(self) -> Dict:
        """전체 레인 결과 조회"""
        return {
            "results": self._lane_results.copy(),
            "start_times": {k: v.isoformat() for k, v in self._lane_start_times.items()}
        }

    def clear(self) -> Dict:
        """전체 데이터 초기화"""
        self._lane_start_times = {}
        self._lane_results = {}
        return {"success": True}

    def get_status(self) -> Dict:
        """상태 정보"""
        return {
            "exercise_type": self.exercise_type,
            "display_name": self.display_name,
            "is_measuring": self._is_measuring,
            "lane_results": self._lane_results.copy(),
            "active_lanes": list(self._lane_start_times.keys()),
            "finished_lanes": list(self._lane_results.keys()),
            "unit": self.unit
        }