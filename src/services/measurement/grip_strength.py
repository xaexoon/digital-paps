# src/services/measurement/grip_strength.py
"""악력 측정"""

from typing import Dict, Optional


class GripStrengthMeasurement:
    """악력 측정 - 실시간 값 전달"""

    exercise_type = "gripStrength"
    display_name = "악력"
    unit = "kg"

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
        """실시간 값 전달"""
        value = data.get("value", 0)

        try:
            value = float(value)
            self._current_value = value
            self._last_value = value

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