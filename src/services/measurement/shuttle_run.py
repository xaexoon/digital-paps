import os
import threading
import time
from typing import Dict, Optional, List

from src.param.shuttle_run_standard import SHUTTLE_STAGES, get_stage_for_total_reps
from src.logger.logger import get_logger

logger = get_logger('ShuttleRunMeasurement')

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


class ShuttleRunMeasurement:
    """왕복달리기 - 5명 동시 측정, 레인별 카운트 관리 + 비프 타이밍"""

    exercise_type = "shuttleRun"
    display_name = "왕복달리기"
    unit = "회"

    def __init__(self, audio_service=None, websocket_callback=None):
        self._is_measuring: bool = False
        self._counts: List[int] = [0, 0, 0, 0, 0]
        self._completed: List[bool] = [False, False, False, False, False]
        self._warnings: List[bool] = [False, False, False, False, False]
        self._active_lanes: List[int] = [1, 2, 3, 4, 5]

        # 이번 구간에서 센서 감지 여부
        self._sensor_detected_in_interval: List[bool] = [False, False, False, False, False]
        # 이번 구간에서 올바른 센서로 카운트 되었는지
        self._counted_in_interval: List[bool] = [False, False, False, False, False]
        # 현재 구간에서 통과해야 할 센서 타입 (홀수 비프 후: 1(B), 짝수 비프 후: 0(A))
        self._expected_sensor: int = 1

        # 비프 관련
        self._audio_service = audio_service
        self._websocket_callback = websocket_callback
        self._beep_running: bool = False
        self._beep_thread: Optional[threading.Thread] = None
        self._beep_count: int = 0
        self._current_stage: int = 1
        self._max_reps: int = sum(stage["reps"] for stage in SHUTTLE_STAGES.values())

        # 오디오 파일 경로
        self._start_audio_path: Optional[str] = _find_audio_file("shuttle_run")
        self._beep_audio_path: Optional[str] = _find_audio_file("shuttle_run_beep")

    def set_websocket_callback(self, callback):
        """WebSocket 콜백 설정"""
        self._websocket_callback = callback

    def _broadcast_state(self, event: str = "update"):
        """현재 상태를 프론트엔드로 전송"""
        if self._websocket_callback:
            self._websocket_callback({
                "type": "shuttle_run_state",
                "data": {
                    "event": event,
                    "counts": self._counts.copy(),
                    "completed": self._completed.copy(),
                    "warnings": self._warnings.copy(),
                    "beep_count": self._beep_count,
                    "current_stage": self._current_stage,
                    "expected_sensor": self._expected_sensor
                }
            })

    def get_stages(self) -> Dict:
        """스테이지 기준표 반환"""
        return SHUTTLE_STAGES.copy()

    def start(self, active_lanes: List[int] = None) -> Dict:
        """측정 시작 - 모든 카운트 초기화 + 비프 시작"""
        self._is_measuring = True
        self._counts = [0, 0, 0, 0, 0]
        self._completed = [False, False, False, False, False]
        self._warnings = [False, False, False, False, False]
        self._sensor_detected_in_interval = [False, False, False, False, False]
        self._counted_in_interval = [False, False, False, False, False]
        self._expected_sensor = 1

        # 활성 레인 설정
        self._active_lanes = active_lanes if active_lanes else [1, 2, 3, 4, 5]

        # 비활성 레인은 즉시 completed 처리
        for i in range(5):
            if (i + 1) not in self._active_lanes:
                self._completed[i] = True

        logger.info(f"🚀 셔틀런 시작: 활성 레인={self._active_lanes}")

        self._start_beep()
        return {"success": True, "message": f"{self.display_name} 측정 시작", "active_lanes": self._active_lanes}

    def stop(self) -> Dict:
        """측정 종료 + 비프 중지"""
        self._is_measuring = False
        self._stop_beep()

        # 비프 스레드 종료 대기
        if self._beep_thread and self._beep_thread.is_alive():
            self._beep_thread.join(timeout=2.0)

        # 오디오 강제 중지
        if self._audio_service:
            try:
                self._audio_service.stop()
            except:
                pass

        logger.info("🛑 셔틀런 측정 중지")
        return {
            "success": True,
            "counts": self._counts.copy(),
            "completed": self._completed.copy(),
            "warnings": self._warnings.copy()
        }

    def _start_beep(self) -> bool:
        """비프 시작"""
        if self._beep_running:
            logger.warning("⚠️ 비프가 이미 실행 중입니다.")
            return False

        if not self._audio_service:
            logger.error("❌ 오디오 서비스가 설정되지 않았습니다.")
            return False

        self._beep_running = True
        self._beep_count = 0
        self._current_stage = 1
        self._beep_thread = threading.Thread(target=self._run_beep_loop, daemon=True)
        self._beep_thread.start()
        logger.info("🚀 셔틀런 비프 시작")
        return True

    def _stop_beep(self) -> bool:
        """비프 중지"""
        self._beep_running = False
        if self._beep_thread:
            self._beep_thread.join(timeout=2)
            self._beep_thread = None
        logger.info("🛑 셔틀런 비프 중지")
        return True

    def _play_beep_sound(self):
        """비프음 재생 (mp3 파일 우선, fallback: 사인파 생성)"""
        if self._beep_audio_path:
            self._audio_service.play_file(self._beep_audio_path, blocking=False)
        else:
            self._audio_service.play_beep()

    def _all_active_completed(self) -> bool:
        """활성 레인 전원 완료 여부"""
        return all(self._completed[i] for i in range(5) if (i + 1) in self._active_lanes)

    def _run_beep_loop(self) -> None:
        """비프 루프 - 첫 구간은 start_audio, 이후 비프음"""

        while self._beep_running and self._is_measuring and self._beep_count < self._max_reps:
            if self._all_active_completed():
                logger.info("✅ 모든 활성 선수 완료!")
                break

            if not self._beep_running or not self._is_measuring:
                break

            # 비프 전에 경고/탈락 체크 (첫 번째 비프 제외)
            if self._beep_count > 0:
                self._check_warnings_before_beep()

            if not self._beep_running or not self._is_measuring:
                break

            self._beep_count += 1
            stage_info = get_stage_for_total_reps(self._beep_count)
            self._current_stage = stage_info["stage"]
            time_limit = SHUTTLE_STAGES[self._current_stage]["time"]

            # 이번 비프 후 통과해야 할 센서 결정 (홀수: B센서(1), 짝수: A센서(0))
            self._expected_sensor = 1 if self._beep_count % 2 == 1 else 0
            expected_name = "B" if self._expected_sensor == 1 else "A"

            start_time = time.time()

            # 첫 번째 구간: start_audio 재생 / 이후: 비프음
            if self._beep_count == 1 and self._start_audio_path:
                logger.info(f"🔊 첫 구간 - 시작 음성 재생 ({expected_name}센서 통과 필요, {time_limit}초)")
                self._audio_service.play_file(self._start_audio_path, blocking=False)
            else:
                logger.info(f"🔔 비프 {self._beep_count}회 (스테이지 {self._current_stage}, {expected_name}센서, {time_limit}초)")
                if self._beep_running and self._is_measuring:
                    self._play_beep_sound()

            # 새로운 구간 시작 - 플래그 초기화
            self._sensor_detected_in_interval = [False, False, False, False, False]
            self._counted_in_interval = [False, False, False, False, False]

            self._broadcast_state("beep")
            beep_duration = time.time() - start_time

            # 다음 비프까지 대기 (0.1초 단위로 중지 신호 체크)
            if self._beep_running and self._is_measuring and self._beep_count < self._max_reps:
                sleep_time = max(0, time_limit - beep_duration)
                elapsed = 0
                while elapsed < sleep_time and self._beep_running and self._is_measuring:
                    time.sleep(0.1)
                    elapsed += 0.1

        # 마지막 비프 후 경고 체크 (정상 종료 시에만)
        if self._beep_count > 0 and self._beep_running:
            self._check_warnings_before_beep()

        if self._beep_count >= self._max_reps:
            logger.info("✅ 셔틀런 비프 완료 (최대 횟수 도달)")

        self._beep_running = False
        logger.info("🛑 비프 루프 종료")

    def _check_warnings_before_beep(self):
        for i in range(5):
            if self._completed[i] or (i + 1) not in self._active_lanes:
                continue

            if self._counted_in_interval[i]:
                # ★ 올바른 센서로 카운트됨 → 경고는 유지하되 탈락은 안 시킴
                # 경고 상태에서 정상 카운트하면 경고만 유지 (다음에 미감지 시 탈락)
                pass  # 경고 해제 안 함
            elif self._sensor_detected_in_interval[i]:
                if not self._warnings[i]:
                    self._warnings[i] = True
                    logger.warning(f"⚠️ {i + 1}번 레인 경고! (잘못된 센서 통과)")
                else:
                    self._completed[i] = True
                    self._warnings[i] = False
                    logger.info(f"❌ {i + 1}번 레인 탈락! (경고 후 잘못된 센서)")
            else:
                if self._warnings[i]:
                    self._completed[i] = True
                    self._warnings[i] = False
                    logger.info(f"❌ {i + 1}번 레인 탈락! (센서 미감지)")
                else:
                    self._warnings[i] = True
                    logger.warning(f"⚠️ {i + 1}번 레인 경고! (센서 미감지)")

        self._broadcast_state("warning_check")

    def process_sensor_data(self, data: Dict) -> Optional[Dict]:
        """센서 데이터 처리"""
        lane_id = data.get("lane_id", 0)
        sensor_type = data.get("sensor_type", 0)  # 0: A센서, 1: B센서

        if lane_id < 1 or lane_id > 5:
            return None

        if lane_id not in self._active_lanes:
            logger.info(f"⏭️ {lane_id}번 레인 - 비활성 레인 (무시)")
            return None

        index = lane_id - 1

        if self._completed[index]:
            logger.info(f"⏭️ {lane_id}번 레인 - 이미 탈락 (무시)")
            return None

        sensor_name = "A" if sensor_type == 0 else "B"
        expected_name = "A" if self._expected_sensor == 0 else "B"

        # 센서 감지 기록
        self._sensor_detected_in_interval[index] = True

        # 이번 구간에서 이미 카운트됨
        if self._counted_in_interval[index]:
            logger.info(f"⏭️ {lane_id}번 레인 - 이번 구간 이미 카운트됨 (무시)")
            return {
                "exercise": self.exercise_type,
                "lane_id": lane_id,
                "event": "ignored",
                "sensor": sensor_name,
                "count": self._counts[index],
                "counts": self._counts.copy(),
                "completed": self._completed.copy(),
                "warnings": self._warnings.copy()
            }

        # 올바른 센서인지 확인
        if sensor_type == self._expected_sensor:
            self._counted_in_interval[index] = True
            self._counts[index] += 1

            # if self._warnings[index]:
            #     self._warnings[index] = False
            #     logger.info(f"✅ {lane_id}번 레인 경고 해제")

            logger.info(f"🔢 {lane_id}번 레인 카운트: {self._counts[index]} ({sensor_name}센서 통과)")
            self._broadcast_state("sensor_detected")

            return {
                "exercise": self.exercise_type,
                "lane_id": lane_id,
                "event": "count",
                "sensor": sensor_name,
                "count": self._counts[index],
                "counts": self._counts.copy(),
                "completed": self._completed.copy(),
                "warnings": self._warnings.copy()
            }
        else:
            logger.info(f"↩️ {lane_id}번 레인 - {sensor_name}센서 통과 (예상: {expected_name}센서, 카운트 안됨)")
            return {
                "exercise": self.exercise_type,
                "lane_id": lane_id,
                "event": "wrong_sensor",
                "sensor": sensor_name,
                "expected_sensor": expected_name,
                "count": self._counts[index],
                "counts": self._counts.copy(),
                "completed": self._completed.copy(),
                "warnings": self._warnings.copy()
            }

    def set_completed(self, lane_id: int) -> Dict:
        """특정 선수 완료 처리 (수동)"""
        if 1 <= lane_id <= 5:
            index = lane_id - 1
            self._completed[index] = True
            self._warnings[index] = False
            if self._all_active_completed():
                self._stop_beep()
            self._broadcast_state("completed")
            return {"success": True, "lane_id": lane_id, "completed": self._completed.copy()}
        return {"success": False, "message": "잘못된 레인 번호"}

    def get_counts(self) -> List[int]:
        return self._counts.copy()

    def get_count(self, lane_id: int) -> int:
        if 1 <= lane_id <= 5:
            return self._counts[lane_id - 1]
        return 0

    def get_warnings(self) -> List[bool]:
        return self._warnings.copy()

    def get_value(self) -> Dict:
        """현재 상태 반환 (API용)"""
        return {
            "counts": self._counts.copy(),
            "completed": self._completed.copy(),
            "warnings": self._warnings.copy(),
            "beep_count": self._beep_count,
            "current_stage": self._current_stage,
            "expected_sensor": self._expected_sensor
        }

    def reset(self) -> Dict:
        self._stop_beep()
        self._counts = [0, 0, 0, 0, 0]
        self._completed = [False, False, False, False, False]
        self._warnings = [False, False, False, False, False]
        self._sensor_detected_in_interval = [False, False, False, False, False]
        self._counted_in_interval = [False, False, False, False, False]
        self._active_lanes = [1, 2, 3, 4, 5]
        self._expected_sensor = 1
        self._beep_count = 0
        self._current_stage = 1
        return {"success": True, "message": "초기화 완료"}

    def get_status(self) -> Dict:
        return {
            "exercise_type": self.exercise_type,
            "display_name": self.display_name,
            "is_measuring": self._is_measuring,
            "counts": self._counts.copy(),
            "completed": self._completed.copy(),
            "warnings": self._warnings.copy(),
            "active_lanes": self._active_lanes,
            "unit": self.unit,
            "beep_running": self._beep_running,
            "beep_count": self._beep_count,
            "current_stage": self._current_stage,
            "expected_sensor": self._expected_sensor,
            "max_reps": self._max_reps
        }