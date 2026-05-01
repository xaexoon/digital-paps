import serial
import threading
import time
import logging

logger = logging.getLogger(__name__)


class SerialManager:
    """시리얼 통신 공용 클래스"""

    def __init__(self, port: str, baudrate: int = 115200, name: str = "Serial",
                 on_data=None, on_raw_data=None, on_status_change=None):
        self.port = port
        self.baudrate = baudrate
        self._default_baudrate = baudrate  # 원래 baudrate 저장
        self.name = name
        self.on_data = on_data              # 텍스트 모드 콜백 (str)
        self.on_raw_data = on_raw_data      # 바이너리 모드 콜백 (bytes)
        self.on_status_change = on_status_change

        self._serial = None
        self._running = False
        self._reconnect_flag = True

        # 수신 모드: "text" (readline) / "binary" (패킷 단위)
        self._mode = "text"
        self._binary_packet_size = 32  # 바이너리 모드 패킷 크기
        self._binary_start_byte = 0x02  # 바이너리 모드 시작 바이트

    def connect(self) -> bool:
        """연결"""
        try:
            self._serial = serial.Serial(self.port, self.baudrate, timeout=1)
            self._running = True
            self._reconnect_flag = True



            thread = threading.Thread(target=self._receive_loop, daemon=True)
            thread.start()

            logger.info(f"[{self.name}] ✅ 연결 성공: {self.port}")

            if self.on_status_change:
                self.on_status_change(True, self.port)

            return True

        except Exception as e:
            logger.error(f"[{self.name}] ❌ 연결 실패: {e}")

            if self.on_status_change:
                self.on_status_change(False, self.port)

            return False

    def disconnect(self) -> None:
        """연결 해제"""
        self._running = False
        if self._serial:
            self._serial.close()
            self._serial = None
            self._reconnect_flag = False
        logger.info(f"[{self.name}] 연결 해제")

        if self.on_status_change:
            self.on_status_change(False, self.port)

    def is_running(self) -> bool:
        """연결 상태 확인"""
        return self._running and self._serial is not None and self._serial.is_open

    def change_baudrate(self, new_baudrate: int) -> bool:
        """baudrate 변경 (포트 재연결)"""
        try:
            # 기존 수신 루프 중지
            self._running = False
            self._reconnect_flag = False

            if self._serial:
                self._serial.close()
                self._serial = None

            time.sleep(0.5)  # 포트 해제 대기

            # 새 baudrate로 재연결
            self.baudrate = new_baudrate
            self._serial = serial.Serial(self.port, self.baudrate, timeout=1)
            self._serial.reset_input_buffer()
            self._running = True
            self._reconnect_flag = True

            thread = threading.Thread(target=self._receive_loop, daemon=True)
            thread.start()

            logger.info(f"[{self.name}] 🔄 baudrate 변경 완료: {new_baudrate}")
            return True

        except Exception as e:
            logger.error(f"[{self.name}] ❌ baudrate 변경 실패: {e}")
            self._running = False
            return False

    def set_mode(self, mode: str, packet_size: int = 32, start_byte: int = 0x02) -> None:
        """수신 모드 설정
        - "text": readline 기반 텍스트 수신 (기본)
        - "binary": 패킷 단위 바이너리 수신
        """
        self._mode = mode
        self._binary_packet_size = packet_size
        self._binary_start_byte = start_byte
        logger.info(f"[{self.name}] 수신 모드 변경: {mode}")

    def restore_default(self) -> bool:
        """기본 설정으로 복원 (baudrate + text 모드)"""
        self._mode = "text"
        return self.change_baudrate(self._default_baudrate)

    def _receive_loop(self) -> None:
        """데이터 수신 루프 - 모드에 따라 분기"""
        logger.info(f"[{self.name}] 수신 루프 시작 (모드: {self._mode})")

        while self._running and self._serial:
            try:
                if self._mode == "binary":
                    self._receive_binary()
                else:
                    self._receive_text()

                time.sleep(0.01)

            except Exception as e:
                logger.error(f"[{self.name}] ❌ 수신 오류: {e}")
                self._running = False

                if self._serial:
                    try:
                        self._serial.close()
                    except:
                        pass
                    self._serial = None

                if self.on_status_change:
                    self.on_status_change(False, self.port)

                if self._reconnect_flag:
                    self._start_reconnect_thread()
                break

    def _receive_text(self) -> None:
        """텍스트 모드 수신 (readline)"""
        if self._serial.in_waiting > 0:
            data = self._serial.readline().decode('utf-8').strip()
            if data and self.on_data:
                self.on_data(data)

    def _receive_binary(self) -> None:
        """바이너리 모드 수신 (패킷 단위)"""
        if self._serial.in_waiting >= self._binary_packet_size:
            # 시작 바이트(0x02) 동기화
            first_byte = self._serial.read(1)
            if first_byte != bytes([self._binary_start_byte]):
                return

            # 나머지 읽기
            remain = self._serial.read(self._binary_packet_size - 1)
            full_packet = first_byte + remain

            if self.on_raw_data:
                self.on_raw_data(full_packet)

            # 잔여 데이터 청소
            self._serial.reset_input_buffer()

    def _start_reconnect_thread(self) -> None:
        """재연결 스레드 시작"""
        thread = threading.Thread(target=self._reconnect_loop, daemon=True)
        thread.start()

    def _reconnect_loop(self) -> None:
        """재연결 시도 루프"""
        logger.info(f"[{self.name}] 🔄 재연결 시도 시작...")

        while self._reconnect_flag and not self._running:
            time.sleep(3)

            if not self._reconnect_flag:
                break

            try:
                self._serial = serial.Serial(self.port, self.baudrate, timeout=1)
                self._running = True

                logger.info(f"[{self.name}] ✅ 재연결 성공: {self.port}")

                if self.on_status_change:
                    self.on_status_change(True, self.port)

                thread = threading.Thread(target=self._receive_loop, daemon=True)
                thread.start()

                break

            except Exception as e:
                logger.debug(f"[{self.name}] 재연결 실패: {e}")

    def get_status(self) -> dict:
        """상태 확인"""
        return {
            "name": self.name,
            "port": self.port,
            "baudrate": self.baudrate,
            "mode": self._mode,
            "is_running": self.is_running()
        }