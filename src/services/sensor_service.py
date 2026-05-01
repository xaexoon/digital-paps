# src/services/sensor_service.py
from src.serial.serial_manager import SerialManager
from typing import Optional, Dict, Callable, List, Any
from datetime import datetime
import threading

from src.logger.logger import get_logger

logger = get_logger('SensorService')


class SensorService:
    """
    센서 데이터 수신 및 관리

    패킷 형식: S,운동종류,측정값,E
    예시: S,gripStrength,12.3,E

    50m 달리기 패킷:
    - S,50m,0,레인번호,E (도착 감지)
    """

    def __init__(
            self,
            port: str,
            baudrate: int = 115200,
            on_data: Optional[Callable[[Dict], None]] = None,
            on_status_change: Optional[Callable[[bool, str], None]] = None
    ):
        self.port = port
        self.baudrate = baudrate
        self.exercise_type = ""
        self.on_data = on_data
        self.on_status_change = on_status_change
        self.result_value: Dict = {}
        self._last_logged_value: Optional[float] = None

        # 바이너리 모드 콜백 (신체측정용)
        self._on_raw_packet: Optional[Callable[[bytes], None]] = None

        # 버퍼 관리
        self._buffer: List[Dict] = []
        self._lock = threading.Lock()

        # 시리얼 연결
        self._serial = SerialManager(
            port=port,
            baudrate=baudrate,
            on_data=self._handle_raw_data,
            on_raw_data=self._handle_binary_data,
            on_status_change=on_status_change
        )

    # ==================== 연결 관리 ====================

    def connect(self) -> bool:
        """센서 연결"""
        result = self._serial.connect()
        if result:
            logger.info(f"센서 연결 성공: {self.port}")
        else:
            logger.warning(f"센서 연결 실패: {self.port}")
        return result

    def disconnect(self) -> None:
        """센서 연결 해제"""
        self._serial.disconnect()
        self._last_logged_value = None
        logger.info(f"센서 연결 해제: {self.port}")

    def is_connected(self) -> bool:
        """연결 상태 확인"""
        return self._serial.is_running()

    # ==================== 신체측정 모드 전환 ====================

    def switch_to_body_measurement(self, on_raw_packet: Callable[[bytes], None]) -> bool:
        """신체측정 모드로 전환 (9600 baud, 바이너리 수신)"""
        self._on_raw_packet = on_raw_packet
        self._serial.set_mode("binary", packet_size=32, start_byte=0x02)
        result = self._serial.change_baudrate(9600)
        if result:
            logger.info("✅ 신체측정 모드 전환 완료 (9600 baud, binary)")
        else:
            logger.error("❌ 신체측정 모드 전환 실패")
        return result

    def switch_to_normal(self) -> bool:
        """일반 모드로 복원 (115200 baud, text)"""
        self._on_raw_packet = None
        result = self._serial.restore_default()
        if result:
            logger.info("✅ 일반 모드 복원 완료 (115200 baud, text)")
        else:
            logger.error("❌ 일반 모드 복원 실패")
        return result

    # ==================== 데이터 처리 ====================

    def _handle_raw_data(self, raw: str) -> None:
        """시리얼에서 받은 raw 텍스트 데이터 처리 (일반 모드)"""
        try:
            parsed = self._parse_data(raw)

            if parsed:
                self.result_value = parsed
                self._buffer_save(parsed)

                if self.on_data:
                    self.on_data(parsed)

        except Exception as e:
            logger.error(f"데이터 처리 오류: {e}")

    def _handle_binary_data(self, raw_bytes: bytes) -> None:
        """시리얼에서 받은 바이너리 데이터 처리 (신체측정 모드)"""
        try:
            if self._on_raw_packet:
                self._on_raw_packet(raw_bytes)
        except Exception as e:
            logger.error(f"바이너리 데이터 처리 오류: {e}")

    def _parse_data(self, raw: str) -> Optional[Dict]:

        logger.info(f"🏷️ Raw Data : {raw}")
        try:
            raw = raw.strip()
            parts = [p.strip().strip("'\"") for p in raw.split(',')]

            if len(parts) < 4:
                return None

            start_marker = parts[0].upper()
            end_marker = parts[-1].upper()

            if start_marker != 'S' or end_marker != 'E':
                return None

            data_type = parts[1]

            # 50m 달리기: S,50m,센서값,레인번호,E
            if data_type == "50m":
                try:
                    lane_id = int(parts[3]) if len(parts) > 4 else 3
                except ValueError:
                    lane_id = 3

                logger.info(f"🏃 50m 센서 감지: 레인={lane_id}")

                return {
                    "exercise": "50m",
                    "lane_id": lane_id,
                    "timestamp": datetime.now().isoformat(),
                    "raw": raw
                }

            # 50m 달리기 (50mRun 형식도 지원): S,50mRun,레인번호,E
            if data_type == "50mRun":
                try:
                    lane_index = int(parts[3]) if len(parts) > 4 else 0
                    lane_id = lane_index + 1
                except (ValueError, IndexError):
                    lane_id = 1

                logger.info(f"🏃 50mRun 센서 감지: 레인={lane_id}")

                return {
                    "exercise": "50mRun",
                    "lane_id": lane_id,
                    "timestamp": datetime.now().isoformat(),
                    "raw": raw
                }

            # 셔틀런
            elif data_type == "shuttleRun":
                try:
                    lane_id = int(parts[2])
                    sensor_type = int(parts[3]) if len(parts) > 4 else 0
                except ValueError:
                    lane_id = 0
                    sensor_type = 0

                return {
                    "exercise": "shuttleRun",
                    "lane_id": lane_id,
                    "sensor_type": sensor_type,
                    "raw": raw
                }

            # 기타 운동: 측정값
            else:
                value = float(parts[2])

                if self._last_logged_value != value:
                    logger.info(f"📦 센서 수신: 운동={data_type}, 값={value}")
                    self._last_logged_value = value

                return {
                    "exercise": data_type,
                    "value": value,
                    "raw": raw
                }

        except (ValueError, IndexError) as e:
            logger.warning(f"파싱 실패: {raw} - {e}")
            return None

    # ==================== 운동 설정 ====================

    def set_exercise(self, exercise_type: str) -> None:
        """운동 종류 설정"""
        self.exercise_type = exercise_type
        self._last_logged_value = None
        logger.info(f"운동 설정: {exercise_type}")

    # ==================== 버퍼 관리 ====================

    def _buffer_save(self, data: Any) -> None:
        """버퍼에 저장"""
        with self._lock:
            item = {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "data": data
            }
            self._buffer.append(item)

    def get_latest(self) -> Optional[Any]:
        """최신 데이터 조회"""
        with self._lock:
            if self._buffer:
                return self._buffer[-1]["data"]
            return None

    def get_all(self) -> List[Dict]:
        """전체 데이터 조회"""
        with self._lock:
            return self._buffer.copy()

    def clear_data(self) -> None:
        """데이터 초기화"""
        with self._lock:
            self._buffer = []
        self.result_value = {}
        self._last_logged_value = None

    def buffer_size(self) -> int:
        """버퍼 크기"""
        with self._lock:
            return len(self._buffer)

    def get_result(self) -> Dict:
        """현재 결과값 반환"""
        return self.result_value

    # ==================== 상태 ====================

    def get_status(self) -> Dict:
        """현재 상태"""
        return {
            "port": self.port,
            "baudrate": self.baudrate,
            "exercise_type": self.exercise_type,
            "is_connected": self.is_connected(),
            "has_data": bool(self.result_value),
            "buffer_size": self.buffer_size()
        }