# src/services/tag_reader.py
"""
태그 리더기 모듈

사용법:
    from src.services.tag_reader import TagReader

    def on_tag(data):
        print(f"태그: {data['tag_number']}")

    reader = TagReader(port="COM7")
    reader.connect()
    reader.start(on_tag)
"""
import json
from typing import Callable, Optional, Dict, List, Any
from datetime import datetime
import threading

from src.serial.serial_manager import SerialManager
from src.logger.logger import get_logger

logger = get_logger('TagReader')


class TagReader:
    """태그 리더 클래스"""

    def __init__(self, port: str = "", baudrate: int = 115200, on_status_change: Optional[Callable] = None):
        """
        Args:
            port: 시리얼 포트 (예: "COM7")
            baudrate: 전송 속도
            on_status_change: 연결 상태 변경 콜백
        """
        self.port = port
        self.baudrate = baudrate
        self.callback: Optional[Callable[[Dict], None]] = None

        # 버퍼 관리
        self._buffer: List[Dict] = []
        self._lock = threading.Lock()
        self._partial_buffer = ""  # ★ 분할 수신 대응 버퍼

        # 시리얼 연결 - on_status_change 전달
        self._serial = SerialManager(
            port=port,
            baudrate=baudrate,
            name="TagReader",
            on_data=self._on_data_received,
            on_status_change=on_status_change
        )

    # ==================== 연결 관리 ====================

    def connect(self, port: str = None) -> bool:
        """연결"""
        if port:
            self.port = port
            self._serial.port = port

        result = self._serial.connect()

        if result:
            logger.info(f"🏷️ 태그 리더 연결 성공: {self.port}")
        else:
            logger.error(f"🏷️ 태그 리더 연결 실패: {self.port}")

        return result

    def disconnect(self) -> None:
        """연결 해제"""
        self._serial.disconnect()
        self._partial_buffer = ""
        logger.info("🏷️ 태그 리더 연결 해제")

    def is_connected(self) -> bool:
        """연결 상태 확인"""
        return self._serial.is_running()

    def start(self, callback: Callable[[Dict], None]) -> None:
        """태그 감지 시작"""
        self.callback = callback
        logger.info("🏷️ 태그 감지 대기 중...")

    # ==================== 데이터 처리 ====================

    def _on_data_received(self, raw_data: str) -> None:
        """데이터 수신 처리 - 분할 수신 대응"""
        # 버퍼에 누적
        self._partial_buffer += raw_data

        # 완전한 패킷 추출 (S,...,E 형태)
        while True:
            s_idx = self._partial_buffer.lower().find('s,')
            if s_idx == -1:
                # S가 없으면 JSON 등 다른 형식 처리
                if self._partial_buffer.startswith('{'):
                    data = self._parse_json(self._partial_buffer)
                    self._partial_buffer = ""
                    if data:
                        self._buffer_save(data)
                        self._invoke_callback(data)
                else:
                    self._partial_buffer = ""
                break

            e_idx = self._partial_buffer.lower().find(',e', s_idx)
            if e_idx == -1:
                # E가 아직 안 왔으면 대기, S 앞의 쓰레기 데이터 제거
                self._partial_buffer = self._partial_buffer[s_idx:]
                break

            # 완전한 패킷 추출
            packet = self._partial_buffer[s_idx:e_idx + 2]
            self._partial_buffer = self._partial_buffer[e_idx + 2:]

            data = self._parse_csv(packet)
            if data:
                self._buffer_save(data)
                self._invoke_callback(data)

    def _invoke_callback(self, data: Dict) -> None:
        """콜백 호출"""
        if self.callback:
            try:
                self.callback(data)
            except Exception as e:
                logger.error(f"콜백 실행 오류: {e}")

    def _parse(self, raw_data: str) -> Optional[Dict]:
        """데이터 파싱"""
        try:
            # 부팅 메시지 무시
            if self._is_boot_message(raw_data):
                return None

            # JSON 형식
            if raw_data.startswith('{'):
                return self._parse_json(raw_data)

            # CSV 형식 (s,001,f,25,e)
            elif raw_data.lower().startswith('s,') and raw_data.lower().endswith(',e'):
                return self._parse_csv(raw_data)

            else:
                logger.debug(f"기타 메시지: {raw_data}")
                return None

        except Exception as e:
            logger.error(f"파싱 오류: {e} - 원본: {raw_data}")
            return None

    def _is_boot_message(self, raw_data: str) -> bool:
        """부팅 메시지인지 확인"""
        boot_keywords = [
            'boot:', 'spiwp:', 'drv:', 'clock div:', 'len:',
            'entry', 'mode:', 'load:', 'rst:', 'configsip:'
        ]
        raw_lower = raw_data.lower()
        return any(keyword in raw_lower for keyword in boot_keywords)

    def _parse_json(self, raw_data: str) -> Optional[Dict]:
        """JSON 형식 파싱"""
        try:
            data = json.loads(raw_data)
            data["timestamp"] = self._get_timestamp()
            return data
        except json.JSONDecodeError as e:
            logger.error(f"JSON 파싱 실패: {e}")
            return None

    def _parse_csv(self, raw_data: str) -> Optional[Dict]:
        """CSV 형식 파싱 (s,001,f,25,e)"""
        try:
            parts = raw_data.split(',')

            if len(parts) != 5:
                logger.warning(f"잘못된 CSV 형식: {raw_data}")
                return None

            start_marker = parts[0].strip().lower()
            tag_number = parts[1].strip()
            gender = parts[2].strip()
            age = parts[3].strip()
            end_marker = parts[4].strip().lower()

            if start_marker != 's' or end_marker != 'e':
                logger.warning(f"잘못된 패킷 형식: {raw_data}")
                return None

            data = {
                "status": True,
                "tag_number": int(tag_number),
                "gender": "M" if gender.lower() == 'm' else "F",
                "age": int(age),
                "timestamp": self._get_timestamp()
            }

            logger.info(f"📦 태그 수신: 번호={tag_number}, 성별={gender}, 나이={age}")
            return data

        except (ValueError, IndexError) as e:
            logger.error(f"CSV 파싱 실패: {e}")
            return None

    def _get_timestamp(self) -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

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

    def buffer_size(self) -> int:
        """버퍼 크기"""
        with self._lock:
            return len(self._buffer)

    # ==================== 상태 ====================

    def get_status(self) -> Dict:
        """현재 상태"""
        return {
            "port": self.port,
            "baudrate": self.baudrate,
            "is_connected": self.is_connected(),
            "has_callback": self.callback is not None,
            "buffer_size": self.buffer_size()
        }