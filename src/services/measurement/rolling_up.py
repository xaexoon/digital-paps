# src/services/measurement/rolling_up.py
"""윗몸말아올리기 측정"""

import threading
from typing import Dict, Optional, Callable
from src.logger.logger import get_logger

logger = get_logger('RollingUpMeasurement')


class RollingUpMeasurement:
    """윗몸말아올리기 - 3초 간격 부저, 2회 연속 미입력 시 종료"""

    exercise_type = "rollingUp"
    display_name = "윗몸말아올리기"
    unit = "회"

    INTERVAL_SECONDS = 3  # 부저 간격
    MAX_WARNINGS = 1  # 최대 경고 횟수 (2회 미입력 시 종료)

    def __init__(self, audio_service=None, websocket_callback: Optional[Callable[[Dict], None]] = None):
        self._audio_service = audio_service
        self._websocket_callback = websocket_callback

        # 측정 상태
        self._is_measuring: bool = False
        self._count: int = 0
        self._warning_count: int = 0  # 연속 미입력 횟수
        self._sensor_received: bool = False  # 현재 간격에서 센서 입력 여부

        # 타이머
        self._timer: Optional[threading.Timer] = None
        self._timer_lock = threading.Lock()

    def start(self) -> Dict:
        """측정 시작"""
        logger.info("🏃 윗몸말아올리기 측정 시작")

        self._is_measuring = True
        self._count = 0
        self._warning_count = 0
        self._sensor_received = False

        # self._play_beep()
        # self._broadcast_state("beep", f"부저: 측정 시작")
        self._start_interval_timer()

        return {"success": True, "message": f"{self.display_name} 측정 시작"}

    def stop(self) -> Dict:
        """측정 종료"""
        logger.info(f"🛑 윗몸말아올리기 측정 종료: {self._count}회")

        self._stop_timer()
        self._is_measuring = False

        return {
            "success": True,
            "count": self._count,
            "message": f"측정 종료: {self._count}회"
        }

    def _start_interval_timer(self) -> None:
        """3초 간격 타이머 시작"""
        with self._timer_lock:
            self._stop_timer_internal()

            if self._is_measuring:
                self._timer = threading.Timer(self.INTERVAL_SECONDS, self._on_interval_timeout)
                self._timer.daemon = True
                self._timer.start()
                logger.debug(f"⏱️ 타이머 시작: {self.INTERVAL_SECONDS}초")

    def _stop_timer(self) -> None:
        """타이머 중지"""
        with self._timer_lock:
            self._stop_timer_internal()

    def _stop_timer_internal(self) -> None:
        """타이머 중지 (락 없이)"""
        if self._timer:
            self._timer.cancel()
            self._timer = None

    def _on_interval_timeout(self) -> None:
        """3초 타이머 만료 - 센서 입력 체크"""
        if not self._is_measuring:
            return

        if self._sensor_received:
            # 센서 입력 있음 → 다음 간격 시작 (경고 초기화하지 않음)
            self._sensor_received = False
            logger.info(f"✅ 센서 입력 확인: 현재 {self._count}회")

        else:
            # 센서 입력 없음 → 경고 증가
            self._warning_count += 1
            logger.warning(f"⚠️ 센서 입력 없음: 경고 {self._warning_count}회")

            if self._warning_count > self.MAX_WARNINGS:
                # 2회 연속 미입력 → 측정 종료
                logger.info(f"🛑 2회 연속 미입력 - 자동 종료: {self._count}회")
                self._auto_stop()
                return
            else:
                # 1회 미입력 → 경고 알림
                self._play_warning()
                self._broadcast_state("warning", f"경고: 3초 내 동작 감지 안됨 ({self._warning_count}회)")

        self._play_beep()
        self._broadcast_state("beep", f"부저: {self._count}회")
        # 다음 간격 타이머 시작
        self._start_interval_timer()

    def _auto_stop(self) -> None:
        """자동 종료 처리"""
        self._is_measuring = False
        self._stop_timer()

        # 종료 이벤트 전송
        self._broadcast_state("finished", f"측정 종료: {self._count}회 (2회 연속 미입력)")

        # 종료 부저
        self._play_finish()

    def process_sensor_data(self, data: Dict) -> Optional[Dict]:
        """센서 데이터 처리"""
        if not self._is_measuring:
            return None

        event = data.get("event")

        # 센서 입력 감지
        if event == "count" or data.get("value"):
            # 이미 이번 간격에서 카운트했으면 무시
            if self._sensor_received:
                logger.debug(f"⏭️ 이번 간격에서 이미 카운트됨 - 무시")
                return None

            self._sensor_received = True
            self._count += 1


            logger.info(f"📊 윗몸말아올리기 카운트: {self._count}회")

            return {
                "exercise": self.exercise_type,
                "event": "count",
                "count": self._count,
                "warning_count": self._warning_count
            }

        return None

    def _broadcast_state(self, event: str, message: str) -> None:
        """상태 브로드캐스트"""
        if self._websocket_callback:
            state_data = {
                "exercise": self.exercise_type,
                "event": event,
                "count": self._count,
                "warning_count": self._warning_count,
                "message": message
            }
            logger.info(f"📤 상태 전송: {state_data}")
            self._websocket_callback(state_data)

    def _play_beep(self) -> None:
        """정상 부저음"""
        if self._audio_service:
            try:
                self._audio_service.play_beep()
            except Exception as e:
                logger.error(f"부저음 재생 실패: {e}")

    def _play_warning(self) -> None:
        """경고 부저음"""
        if self._audio_service:
            try:
                self._audio_service.play_warning()
            except Exception as e:
                logger.error(f"경고음 재생 실패: {e}")

    def _play_finish(self) -> None:
        """종료 부저음"""
        if self._audio_service:
            try:
                self._audio_service.play_finish()
            except Exception as e:
                logger.error(f"종료음 재생 실패: {e}")

    def get_status(self) -> Dict:
        """상태 정보"""
        return {
            "exercise_type": self.exercise_type,
            "display_name": self.display_name,
            "is_measuring": self._is_measuring,
            "count": self._count,
            "warning_count": self._warning_count,
            "unit": self.unit
        }