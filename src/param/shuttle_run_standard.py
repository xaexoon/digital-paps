# shuttle_run_standard.py
# 왕복달리기(셔틀런) 측정 기준표

SHUTTLE_STAGES = {
    1: {"reps": 7, "time": 9.00},
    2: {"reps": 8, "time": 8.00},
    3: {"reps": 8, "time": 7.57},
    4: {"reps": 9, "time": 7.20},
    5: {"reps": 9, "time": 6.86},
    6: {"reps": 10, "time": 6.55},
    7: {"reps": 10, "time": 6.26},
    8: {"reps": 11, "time": 6.00},
    9: {"reps": 11, "time": 5.76},
    10: {"reps": 11, "time": 5.54},
    11: {"reps": 12, "time": 5.33},
    12: {"reps": 12, "time": 5.14},
    13: {"reps": 13, "time": 4.97},
    # 14: {"reps": 13, "time": 4.80},
    # 15: {"reps": 13, "time": 4.64},
    # 16: {"reps": 14, "time": 4.50},
    # 17: {"reps": 14, "time": 4.37},
    # 18: {"reps": 15, "time": 4.24},
    # 19: {"reps": 15, "time": 4.12},
    # 20: {"reps": 16, "time": 4.00},
    # 21: {"reps": 16, "time": 3.89},
}


def get_stage(stage_num: int) -> dict | None:
    """특정 스테이지 정보 반환"""
    return SHUTTLE_STAGES.get(stage_num)


def get_total_reps(up_to_stage: int) -> int:
    """특정 스테이지까지의 총 반복 횟수 계산"""
    total = 0
    for stage in range(1, up_to_stage + 1):
        if stage in SHUTTLE_STAGES:
            total += SHUTTLE_STAGES[stage]["reps"]
    return total


def get_all_stages() -> dict:
    """전체 스테이지 정보 반환"""
    return SHUTTLE_STAGES.copy()


def get_time_limit(stage: int) -> float:
    """해당 스테이지의 제한 시간 반환"""
    stage_info = SHUTTLE_STAGES.get(stage)
    if stage_info:
        return stage_info["time"]
    return 9.00  # 기본값


def get_stage_for_total_reps(total_reps: int) -> dict:
    """
    총 왕복 횟수로 현재 스테이지 계산

    반환: {
        "stage": 현재 스테이지,
        "rep_in_stage": 스테이지 내 횟수
    }
    """
    cumulative = 0

    for stage_num, stage_info in SHUTTLE_STAGES.items():
        stage_reps = stage_info["reps"]

        if cumulative + stage_reps >= total_reps:
            return {
                "stage": stage_num,
                "rep_in_stage": total_reps - cumulative
            }

        cumulative += stage_reps

    # 최대 스테이지 초과 시
    last_stage = max(SHUTTLE_STAGES.keys())
    return {
        "stage": last_stage,
        "rep_in_stage": total_reps - cumulative
    }