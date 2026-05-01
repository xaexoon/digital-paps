"""신체측정 (키, 몸무게, BMI) - HGM-8 시리얼 센서 연동"""

import logging
from typing import Dict, Optional, Callable
from src.param.grade_standards import GRADE_STANDARDS

logger = logging.getLogger(__name__)


class BodyMeasurement:
    """신체측정 - HGM-8 센서를 통한 키, 몸무게, BMI 측정

    ★ 자체 시리얼 포트를 열지 않음.
    SensorService가 바이너리 모드(9600 baud)로 전환 후 패킷을 전달해줌.
    HGM-8은 측정 완료 시 패킷을 1회만 전송 → 패킷 수신 = 측정 완료
    """

    exercise_type = "bodyMeasurement"
    display_name = "신체측정"
    unit = "cm/kg"

    # HGM-8 시리얼 설정
    DEFAULT_BAUD = 9600
    PACKET_SIZE = 32

    def __init__(self):
        self._is_measuring: bool = False
        self._is_completed: bool = False
        self.height: float = 0
        self.weight: float = 0

        # 측정 완료 시 외부 콜백
        self._on_result_callback: Optional[Callable] = None

    def start(self, callback: Callable = None) -> Dict:
        """측정 시작 (시리얼 모드 전환은 Manager에서 처리)"""
        self._is_measuring = True
        self._is_completed = False
        self.height = 0
        self.weight = 0
        self._on_result_callback = callback

        logger.info("HGM-8 신체측정 시작 (패킷 수신 대기)")
        return {"success": True, "message": f"{self.display_name} 측정 시작"}

    def stop(self) -> Dict:
        """측정 종료"""
        self._is_measuring = False

        return {"success": True, "height": self.height, "weight": self.weight}

    def handle_packet(self, raw_bytes: bytes) -> None:
        """★ 외부(SensorService)에서 전달받은 바이너리 패킷 처리

        HGM-8은 측정 완료 시 패킷을 1회만 전송하므로
        패킷 수신 = 측정 완료
        """
        if not self._is_measuring:
            return

        result = self._parse_hgm8(raw_bytes)
        if result:
            self.weight = result["weight"]
            self.height = result["height"]
            self._is_completed = True
            self._is_measuring = False

            logger.info(
                f"측정 완료 >> 체중: {self.weight}kg / 신장: {self.height}cm"
            )

            if self._on_result_callback:
                bmi = self.calculate_bmi()
                self._on_result_callback({
                    "exercise": self.exercise_type,
                    "height": self.height,
                    "weight": self.weight,
                    "bmi": bmi,
                    "is_completed": True,
                })

    def _parse_hgm8(self, raw_bytes: bytes) -> Optional[Dict]:
        """HGM-8 패킷 파싱

        패킷 형태: \\x02 @ 0046 00 04000 0 ...  (32바이트)
          - [2:6]  → 체중 raw (0046 / 10 = 4.6kg)
          - [8:13] → 신장 raw (04000 / 100 = 40.0cm)
        """
        try:
            line = raw_bytes.decode("ascii", errors="ignore")

            raw_weight = line[2:6]   # '0046'
            raw_height = line[8:13]  # '04000'

            weight = float(raw_weight) / 10   # 4.6 kg
            height = float(raw_height) / 100  # 40.0 cm

            if weight <= 0 or height <= 0:
                return None

            return {"weight": weight, "height": height}

        except (ValueError, IndexError) as e:
            logger.warning(f"패킷 파싱 실패: {e} / raw: {raw_bytes}")
            return None

    def calculate_bmi(self) -> Optional[float]:
        """BMI 계산"""
        if self.height <= 0 or self.weight <= 0:
            return None
        height_m = self.height / 100
        return round(self.weight / (height_m * height_m), 1)

    @staticmethod
    def get_bmi_grade(bmi: float, gender: str, age: int) -> Optional[dict]:
        """BMI 값으로 등급/점수 조회"""
        entries = GRADE_STANDARDS.get("bmi", {}).get(gender, {}).get(age, [])
        if not entries:
            return None

        for entry in entries:
            if entry["min"] <= bmi <= entry["max"]:
                return {"grade": entry["grade"], "score": entry["score"]}

        return None

    def is_complete(self) -> bool:
        """측정 완료 여부"""
        return self._is_completed

    def get_status(self) -> Dict:
        """상태 정보"""
        bmi = self.calculate_bmi()

        return {
            "exercise_type": self.exercise_type,
            "display_name": self.display_name,
            "is_measuring": self._is_measuring,
            "height": self.height,
            "weight": self.weight,
            "bmi": bmi,
            "is_complete": self.is_complete(),
            "unit": self.unit,
        }