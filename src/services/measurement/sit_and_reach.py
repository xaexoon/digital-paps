# src/services/measurement/sit_and_reach.py
"""앉아 윗몸 앞으로 굽히기 측정"""

from typing import Dict, Optional


class SitAndReachMeasurement:
    """앉아 윗몸 앞으로 굽히기 - 유연성 측정"""

    exercise_type = "sitAndReach"
    display_name = "앉아 윗몸 앞으로 굽히기"
    unit = "cm"

    def __init__(self):
        self._current_value: float = 0
        self._last_value: float = 0
        self._is_measuring: bool = False

    def start(self) -> Dict:
        """측정 시작"""
        self._is_measuring = True
        self._current_value = 0
        self._last_value = 0
        return {"success": True, "message": f"{self.display_name} 측정 시작"}

    def stop(self) -> Dict:
        """측정 종료"""
        self._is_measuring = False
        return {"success": True, "last_value": self._last_value}

    def process_sensor_data(self, data: Dict) -> Optional[Dict]:
        """센서 데이터 처리"""
        value = data.get("value", 0)

        try:
            value = float(value)
            self._current_value = value
            self._last_value = value
            print(f"측정 값 : {self._last_value}")
            return {
                "exercise": self.exercise_type,
                "value": value
            }
        except (ValueError, TypeError):
            return None

    def get_status(self) -> Dict:
        """상태 정보"""
        return {
            "exercise_type": self.exercise_type,
            "display_name": self.display_name,
            "is_measuring": self._is_measuring,
            "current_value": self._current_value,
            "last_value": self._last_value,
            "unit": self.unit
        }