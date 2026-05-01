# src/utils/sensor_parser.py
"""센서 데이터 파싱 유틸리티"""

from typing import Dict, Optional


def parse_sensor_data(raw_data: str) -> Optional[Dict]:
    """
    센서 raw 데이터를 딕셔너리로 파싱

    형식: S, {exercise}, {param1}, {param2}, E

    지원 형식:
    - S, shuttleRun, {lane_id}, {sensor_type}, E
    - S, loop, {lane_id}, {sensor_type}, E  (테스트용)
    - S, 50m, {lane_id}, E
    - S, gripStrength, {value}, {hand}, E
    - ... 기타 운동

    Args:
        raw_data: 센서에서 수신한 문자열 (예: "S, loop, 0, 1, E")

    Returns:
        파싱된 딕셔너리 또는 None
    """
    if not raw_data:
        return None

    # 공백 제거 및 분리
    raw_data = raw_data.strip()

    # S로 시작하고 E로 끝나는지 확인
    if not raw_data.startswith("S") or not raw_data.endswith("E"):
        return None

    # 쉼표로 분리
    parts = [p.strip() for p in raw_data.split(",")]

    if len(parts) < 3:
        return None

    # S와 E 제거
    parts = parts[1:-1]  # ['exercise', 'param1', 'param2', ...]

    if not parts:
        return None

    exercise = parts[0]

    # ===== 셔틀런 / 루프(테스트) =====
    if exercise in ("shuttleRun", "loop"):
        if len(parts) >= 3:
            try:
                lane_id = int(parts[1])
                sensor_type = int(parts[2])
                return {
                    "exercise": exercise,
                    "lane_id": lane_id,
                    "sensor_type": sensor_type  # 0: 출발점, 1: 도착점
                }
            except ValueError:
                return None

    # ===== 50m 달리기 =====
    elif exercise == "50m":
        if len(parts) >= 2:
            try:
                lane_id = int(parts[1])
                return {
                    "exercise": "50mRun",
                    "lane_id": lane_id
                }
            except ValueError:
                return None

    # ===== 악력 =====
    elif exercise == "gripStrength":
        if len(parts) >= 3:
            try:
                value = float(parts[1])
                hand = parts[2]  # "right" or "left"
                attempt = int(parts[3]) if len(parts) >= 4 else 1
                return {
                    "exercise": "gripStrength",
                    "value": value,
                    "hand": hand,
                    "attempt": attempt
                }
            except ValueError:
                return None

    # ===== 신체측정 =====
    elif exercise == "bodyMeasurement":
        if len(parts) >= 3:
            try:
                value = float(parts[1])
                data_type = parts[2]  # "cm" or "kg"
                return {
                    "exercise": "bodyMeasurement",
                    "value": value,
                    "type": data_type
                }
            except ValueError:
                return None

    # ===== 제자리멀리뛰기 =====
    elif exercise == "longJump":
        if len(parts) >= 2:
            try:
                value = float(parts[1])
                attempt = int(parts[2]) if len(parts) >= 3 else 1
                return {
                    "exercise": "longJump",
                    "value": value,
                    "attempt": attempt
                }
            except ValueError:
                return None

    # ===== 유연성 =====
    elif exercise == "sitAndReach":
        if len(parts) >= 2:
            try:
                value = float(parts[1])
                return {
                    "exercise": "sitAndReach",
                    "value": value
                }
            except ValueError:
                return None

    # ===== 윗몸말아올리기 =====
    elif exercise == "rollingUp":
        if len(parts) >= 2:
            try:
                value = int(parts[1])
                return {
                    "exercise": "rollingUp",
                    "value": value,
                    "event": "count"
                }
            except ValueError:
                return None

    # ===== 기본 형식 (exercise, value) =====
    else:
        if len(parts) >= 2:
            try:
                value = float(parts[1])
                return {
                    "exercise": exercise,
                    "value": value
                }
            except ValueError:
                return {
                    "exercise": exercise,
                    "raw_params": parts[1:]
                }

    return None


def format_sensor_command(exercise: str, *params) -> str:
    """
    센서 명령어 생성 (테스트용)

    Args:
        exercise: 운동 타입
        params: 추가 파라미터들

    Returns:
        센서 명령어 문자열
    """
    parts = ["S", exercise] + [str(p) for p in params] + ["E"]
    return ", ".join(parts)


# ===== 테스트 =====
if __name__ == "__main__":
    # 테스트 케이스
    test_cases = [
        "S, loop, 0, 0, E",  # 셔틀런 테스트 - 출발점
        "S, loop, 0, 1, E",  # 셔틀런 테스트 - 도착점
        "S, shuttleRun, 1, 0, E",  # 셔틀런 - 출발점
        "S, shuttleRun, 1, 1, E",  # 셔틀런 - 도착점
        "S, 50m, 3, E",  # 50m 달리기
        "S, gripStrength, 35.5, right, 1, E",  # 악력
        "S, bodyMeasurement, 175.5, cm, E",  # 신체측정 - 키
        "S, bodyMeasurement, 68.2, kg, E",  # 신체측정 - 몸무게
    ]

    print("=== 센서 데이터 파싱 테스트 ===\n")
    for raw in test_cases:
        result = parse_sensor_data(raw)
        print(f"입력: {raw}")
        print(f"결과: {result}")
        print()