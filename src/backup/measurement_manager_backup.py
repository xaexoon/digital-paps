# src/services/measurement_manager_backup.py

import configparser
import os
import json
from typing import Optional, Dict, Callable, List
from datetime import datetime
import logging

from src.services.sensor_service import SensorService
from src.services.tag_reader import TagReader
from src.param.measurement_param import MULTI_MEASURE_TYPES, SINGLE_MEASURE_TYPES
from src.param.grade_standards import GRADE_STANDARDS
from src.logger.logger import get_logger

logger = get_logger('MeasurementManager')

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOCAL_DATA_DIR = os.path.join(BASE_DIR, "measurement_data")


class MeasurementManager:
    """측정 세션 관리"""

    def __init__(
            self,
            sensor_port: str,
            tag_port: str,
            sensor_type: str = "force",
            baudrate: int = 115200,
            on_sensor_data: Optional[Callable[[Dict], None]] = None,
            on_tag: Optional[Callable[[Dict], None]] = None,
            on_complete: Optional[Callable[[Dict], None]] = None,
            on_sensor_status: Optional[Callable[[bool, str], None]] = None
    ):
        self.on_sensor_data = on_sensor_data
        self.on_tag = on_tag
        self.on_complete = on_complete
        self.on_sensor_status = on_sensor_status

        # 서버 URL
        self._server_ip = self._load_server_ip()
        self._cloud_url = f"http://{self._server_ip}:8000/api/measure"
        logger.info(f"☁️ 클라우드 서버: {self._cloud_url}")

        # 측정 상태
        self._is_measuring = False
        self._exercise_type = ""
        self._unit = ""
        self._current_value: float = 0
        self._last_value: float = 0
        self._final_result: Optional[Dict] = None
        self._sensor_port = sensor_port

        # 신체 측정 전용
        self._body_height: float = 0
        self._body_weight: float = 0

        # 50m 달리기 전용
        self._lane_start_times: Dict[int, datetime] = {}
        self._lane_results: Dict[int, float] = {}

        # 데이터 저장 폴더 생성
        os.makedirs(LOCAL_DATA_DIR, exist_ok=True)

        # 센서
        self._sensor = SensorService(
            port=sensor_port,
            sensor_type=sensor_type,
            baudrate=baudrate,
            on_data=self._on_sensor_data
        )

        # 태그 리더
        self._tag_reader = TagReader(
            port=tag_port,
            baudrate=baudrate
        )

    def _load_server_ip(self) -> str:
        """서버 IP 로드"""
        try:
            config = configparser.ConfigParser()
            config_path = os.path.join(BASE_DIR, "option.ini")
            config.read(config_path, encoding="utf-8")
            ip = config.get("option", "server_ip", fallback="110.165.16.135")
            return ip.strip().strip('"').strip("'")
        except Exception as e:
            logger.warning(f"설정 파일 로드 실패, 기본값 사용: {e}")
            return "110.165.16.135"

    # ==================== 등급 계산 ====================

    def _map_gender(self, gender: str) -> str:
        """성별 매핑 (M -> male, F -> female)"""
        if gender == "M":
            return "male"
        if gender == "F":
            return "female"
        return gender or "male"

    def _calculate_grade(self, exercise_type: str, value: float, gender: str, age: int) -> Optional[int]:
        """
        등급 계산
        :param exercise_type: 운동 타입 (sitAndReach, gripStrength 등)
        :param value: 측정값
        :param gender: 성별 (M/F 또는 male/female)
        :param age: 나이
        :return: 등급 (1~5) 또는 None
        """
        # 성별 매핑
        mapped_gender = self._map_gender(gender)

        # 나이 범위 조정 (11~19세)
        adjusted_age = max(11, min(19, age))

        # 등급 기준 조회
        standards = GRADE_STANDARDS.get(exercise_type, {}).get(mapped_gender, {}).get(adjusted_age)
        if not standards:
            logger.warning(f"⚠️ 등급 기준 없음: {exercise_type}, {mapped_gender}, {adjusted_age}")
            return None

        try:
            num_value = float(value)
        except (ValueError, TypeError):
            logger.warning(f"⚠️ 유효하지 않은 값: {value}")
            return None

        # 50m 달리기는 시간이 짧을수록 좋음 (역방향)
        is_reverse = exercise_type == "50mRun"

        # 1~5등급 판정
        for grade in [1, 2, 3, 4, 5]:
            if grade not in standards:
                continue

            range_data = standards[grade]
            min_val = range_data.get("min")
            max_val = range_data.get("max")

            if min_val is not None and max_val is not None:
                if min_val <= num_value <= max_val:
                    logger.info(f"📊 등급 판정: {exercise_type}, 값={num_value}, 등급={grade}")
                    return grade

        # 범위 밖 처리
        grade_1 = standards.get(1, {})
        grade_5 = standards.get(5, {})

        if is_reverse:
            # 역방향: 값이 작을수록 좋음
            if grade_1.get("min") is not None and num_value < grade_1.get("min"):
                return 1
            if grade_5.get("max") is not None and num_value > grade_5.get("max"):
                return 5
        else:
            # 정방향: 값이 클수록 좋음
            if grade_1.get("max") is not None and num_value > grade_1.get("max"):
                return 1
            if grade_5.get("min") is not None and num_value < grade_5.get("min"):
                return 5

        return None

    # ==================== BMI 계산 ====================

    def _calculate_bmi(self, height_cm: float, weight_kg: float) -> Optional[float]:
        """BMI 계산: 체중(kg) / (신장(m) * 신장(m))"""
        if height_cm <= 0 or weight_kg <= 0:
            return None
        height_m = height_cm / 100
        return round(weight_kg / (height_m * height_m), 1)

    def _get_bmi_grade(self, bmi: float) -> Dict:
        """
        BMI 등급 판정 (성별/나이 무관)
        - 저체중: 18.5 미만
        - 정상체중: 18.5 이상 23 미만
        - 과체중: 23 이상 25 미만
        - 비만: 25 이상
        """
        if bmi < 18.5:
            return {"grade": "저체중", "level": 1, "color": "blue"}
        elif bmi < 23:
            return {"grade": "정상", "level": 2, "color": "green"}
        elif bmi < 25:
            return {"grade": "과체중", "level": 3, "color": "yellow"}
        else:
            return {"grade": "비만", "level": 4, "color": "red"}

    # ==================== 로컬 저장 ====================

    def _get_today_file_path(self) -> str:
        """오늘 날짜 파일 경로 반환"""
        today = datetime.now().strftime("%Y-%m-%d")
        return os.path.join(LOCAL_DATA_DIR, f"{today}.json")

    def _save_to_local(self, data: Dict) -> bool:
        """로컬 파일에 저장 (태그번호 기준 업데이트)"""
        try:
            file_path = self._get_today_file_path()
            tag_number = data.get("tag_number")
            exercise_type = data.get("exercise_type")

            # 기존 데이터 로드
            existing_data = []
            if os.path.exists(file_path):
                with open(file_path, "r", encoding="utf-8") as f:
                    existing_data = json.load(f)

            # 같은 태그번호 + 같은 운동 타입 찾기
            found_index = None
            for i, item in enumerate(existing_data):
                if item.get("tag_number") == tag_number and item.get("exercise_type") == exercise_type:
                    found_index = i
                    break

            if found_index is not None:
                # 기존 데이터 업데이트
                existing_data[found_index] = data
                logger.info(f"💾 로컬 업데이트: 태그 {tag_number}, 운동 {exercise_type}")
            else:
                # 새 데이터 추가
                existing_data.append(data)
                logger.info(f"💾 로컬 추가: 태그 {tag_number}, 운동 {exercise_type}")

            # 저장
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(existing_data, f, ensure_ascii=False, indent=2)

            logger.info(f"💾 저장 완료: {file_path} (총 {len(existing_data)}건)")
            return True

        except Exception as e:
            logger.error(f"💾 로컬 저장 실패: {e}")
            return False

    # ==================== 연결 ====================

    def connect_all(self) -> Dict[str, bool]:
        """센서 + 태그 리더 연결"""
        sensor_ok = self._sensor.connect()
        tag_ok = self._tag_reader.connect()

        if tag_ok:
            self._tag_reader.start(callback=self._on_tag_detected)

        if self.on_sensor_status:
            self.on_sensor_status(sensor_ok, self._sensor_port)

        return {"sensor": sensor_ok, "tag_reader": tag_ok}

    def disconnect_all(self) -> None:
        """전체 연결 해제"""
        self._sensor.disconnect()
        self._tag_reader.disconnect()

        if self.on_sensor_status:
            self.on_sensor_status(False, self._sensor_port)

    # ==================== 측정 ====================

    def start_measurement(self, exercise_type: str, unit: str = "") -> Dict:
        """측정 시작"""
        if self._is_measuring:
            return {"success": True, "message": "이미 측정 중"}

        if not self._sensor.is_connected():
            return {"success": False, "message": "센서가 연결되지 않았습니다"}

        self._is_measuring = True
        self._exercise_type = exercise_type
        self._unit = unit or self._get_default_unit(exercise_type)
        self._current_value = 0
        self._last_value = 0

        # 신체측정 초기화
        if exercise_type == "bodyMeasurement":
            self._body_height = 0
            self._body_weight = 0

        # 50m 달리기 초기화
        if exercise_type in ("50m_run", "50mRun", "50m"):
            self._lane_start_times = {}
            self._lane_results = {}
            logger.info("🏃 50m 달리기 측정 준비 완료")

        self._sensor.set_exercise(exercise_type)
        self._sensor.clear_data()

        logger.info(f"🏃 측정 시작: {exercise_type} ({self._unit})")
        return {"success": True, "message": f"{exercise_type} 측정 시작"}

    def stop_measurement(self) -> Dict:
        """측정 종료"""
        self._is_measuring = False
        logger.info(f"⏹️ 측정 종료 - 마지막 값: {self._last_value}")
        return {"success": True, "last_value": self._last_value}

    def set_final_result(self, result: Dict) -> Dict:
        """최종 결과 저장 (등급은 태그 인식 시 계산)"""
        self._final_result = result
        self._exercise_type = result.get("exercise_type", self._exercise_type)
        self._unit = result.get("unit", self._unit)
        logger.info(f"📊 최종 결과 저장: {result}")
        return {"success": True, "message": "결과 저장 완료 - 태그를 인식해주세요"}

    def _get_default_unit(self, exercise_type: str) -> str:
        """기본 단위"""
        unit_map = {
            "long_jump": "cm",
            "grip_strength": "kg",
            "sit_up": "회",
            "flexibility": "cm",
            "endurance_run": "초",
            "shuttle_run": "회",
            "bodyMeasurement": "cm/kg",
            "50mRun": "초",
            "50m_run": "초",
            "50m": "초",
        }
        return unit_map.get(exercise_type, "")

    # ==================== 50m 달리기 전용 ====================

    def start_50m_lane(self, lane_id: int, start_time_iso: str) -> Dict:
        """50m 레인 출발 시간 등록 (프론트에서 전송)"""
        try:
            # 프론트 시간 무시하고 서버 현재 시간 사용
            start_time = datetime.now()

            self._lane_start_times[lane_id] = start_time
            self._lane_results.pop(lane_id, None)

            logger.info(f"⏱️ 레인 {lane_id} 출발 시간 등록: {start_time}")
            return {"success": True, "lane_id": lane_id, "start_time": start_time.isoformat()}
        except Exception as e:
            logger.error(f"❌ 출발 시간 등록 실패: {e}")
            return {"success": False, "message": str(e)}

    def get_50m_results(self) -> Dict:
        """50m 결과 조회"""
        return {
            "results": self._lane_results.copy(),
            "start_times": {k: v.isoformat() for k, v in self._lane_start_times.items()}
        }

    def clear_50m_data(self) -> Dict:
        """50m 데이터 초기화"""
        self._lane_start_times = {}
        self._lane_results = {}
        logger.info("🔄 50m 데이터 초기화")
        return {"success": True}

    # ==================== 콜백 ====================

    def _on_sensor_data(self, data: Dict) -> None:
        """센서 데이터 수신"""
        logger.info(f"📡 센서 raw 데이터: {data}")

        exercise = data.get("exercise", "")

        # ===== 50m 달리기 도착 =====
        if exercise == "50m":
            lane_id = data.get("lane_id", 3)

            start_time = self._lane_start_times.get(lane_id)
            if not start_time:
                logger.warning(f"⚠️ 레인 {lane_id} 출발 시간 없음 - 무시")
                return

            # 이미 도착한 레인이면 무시
            if lane_id in self._lane_results:
                logger.info(f"⚠️ 레인 {lane_id} 이미 도착 완료 - 무시")
                return

            # 기록 계산
            end_time = datetime.now()
            elapsed = round((end_time - start_time).total_seconds(), 2)

            self._lane_results[lane_id] = elapsed
            self._last_value = elapsed

            logger.info(f"🏁 레인 {lane_id} 도착! 기록: {elapsed}초")

            # 프론트로 기록만 전송 (등급은 태그 인식 후)
            if self.on_sensor_data:
                self.on_sensor_data({
                    "exercise": "50mRun",
                    "lane_id": lane_id,
                    "value": elapsed,
                    "event": "finish"
                })
            return

        # ===== 신체측정 =====
        if exercise == "bodyMeasurement":
            data_type = data.get("type")
            value = data.get("value", 0)

            try:
                value = float(value)
            except (ValueError, TypeError):
                return

            # 최신 값으로 업데이트 (마지막 값이 최종 값)
            if data_type == "kg":
                self._body_weight = value
            elif data_type == "cm":
                self._body_height = value

            logger.debug(f"📏 신체측정: 키={self._body_height}cm, 몸무게={self._body_weight}kg")
            return

        # ===== 기타 운동 =====
        sensor_exercise = data.get("exercise", "")

        if self._is_measuring and sensor_exercise != self._exercise_type:
            return

        value = data.get("value", 0)

        try:
            value = float(value)
            self._current_value = value
            self._last_value = value
        except (ValueError, TypeError):
            return

        if self.on_sensor_data:
            self.on_sensor_data({"value": value, "exercise": self._exercise_type})

    def _on_tag_detected(self, tag_data: Dict) -> None:
        """태그 인식 - 등급 계산 후 프론트/클라우드로 전송"""
        logger.info(f"🏷️ 태그 감지: {tag_data.get('tag_number')}")

        if self.on_tag:
            self.on_tag(tag_data)

        # 신체측정은 final_result 없이도 처리 (센서에서 직접 값 수신)
        if self._exercise_type == "bodyMeasurement":
            if self._body_height <= 0 or self._body_weight <= 0:
                logger.warning(f"⚠️ 신체측정 데이터 부족: 키={self._body_height}, 몸무게={self._body_weight}")
                return
            # final_result 생성
            self._final_result = {
                "exercise_type": "bodyMeasurement",
                "height": self._body_height,
                "weight": self._body_weight
            }

        if not self._final_result:
            logger.warning(f"⚠️ 측정 결과가 없음")
            return

        # 측정 데이터 생성 (등급 계산 포함)
        measurement_data = self._build_measurement_data(tag_data)
        logger.info(f"✅ 측정 완료: {measurement_data}")

        # 1. 로컬 저장
        self._save_to_local(measurement_data)

        # 2. 클라우드 전송
        self._send_to_cloud(measurement_data)

        # 3. 프론트엔드로 전송 (웹소켓)
        if self.on_complete:
            self.on_complete(measurement_data)

        self._final_result = None

    # ==================== 데이터 생성 ====================

    def _get_grade_value(self, exercise_type: str) -> float:
        """등급 계산에 사용할 측정값 추출"""
        if exercise_type == "gripStrength":
            # 악력: 좌우 중 최대값
            right_max = max(
                self._final_result.get("right_1", 0) or 0,
                self._final_result.get("right_2", 0) or 0
            )
            left_max = max(
                self._final_result.get("left_1", 0) or 0,
                self._final_result.get("left_2", 0) or 0
            )
            return max(right_max, left_max)

        elif exercise_type == "longJump":
            # 제자리멀리뛰기: 2회 중 최대값
            return max(
                self._final_result.get("jump_1", 0) or 0,
                self._final_result.get("jump_2", 0) or 0
            )

        elif exercise_type == "50mRun":
            # 50m 달리기: 레인 결과에서 가져오기
            lane_id = self._final_result.get("lane_id", 3)
            return self._lane_results.get(lane_id, self._last_value)

        else:
            # sitAndReach, shuttleRun, rollingUp 등
            return float(self._final_result.get("value", self._last_value) or 0)

    def _build_measurement_data(self, tag_data: Dict) -> Dict:
        """측정 데이터 생성 (백엔드에서 등급 계산)"""
        logger.info(f"📊 _final_result: {self._final_result}")
        logger.info(f"📊 _exercise_type: {self._exercise_type}")

        exercise_type_map = {
            "grip_strength": "gripStrength",
            "long_jump": "longJump",
            "sit_up": "rollingUp",
            "flexibility": "sitAndReach",
            "shuttle_run": "shuttleRun",
            "50m_run": "50mRun",
            "50m": "50mRun",
            "bodyMeasurement": "bodyMeasurement",
        }

        mapped_exercise = exercise_type_map.get(self._exercise_type, self._exercise_type)
        gender = tag_data.get("gender", "")
        age = tag_data.get("age", 0)

        # 기본 데이터 구조
        base_data = {
            "tag_number": str(tag_data.get("tag_number", "")),
            "exercise_type": mapped_exercise,
            "unit": self._unit,
            "gender": gender,
            "age": age,
            "timestamp": datetime.now().isoformat()
        }

        # 운동 타입별 처리
        if mapped_exercise == "bodyMeasurement":
            # 신체측정: BMI 계산
            height = self._body_height
            weight = self._body_weight
            bmi = self._calculate_bmi(height, weight)
            bmi_info = self._get_bmi_grade(bmi) if bmi else None

            base_data["value"] = {
                "height": height,
                "weight": weight,
                "bmi": bmi,
                "bmi_grade": bmi_info.get("grade") if bmi_info else None,
                "bmi_level": bmi_info.get("level") if bmi_info else None
            }
            base_data["grade"] = bmi_info.get("level") if bmi_info else None

            logger.info(f"📊 BMI 계산: 키={height}cm, 몸무게={weight}kg, BMI={bmi}, 등급={bmi_info}")

        elif mapped_exercise == "gripStrength":
            right_max = max(
                self._final_result.get("right_1", 0) or 0,
                self._final_result.get("right_2", 0) or 0
            )
            left_max = max(
                self._final_result.get("left_1", 0) or 0,
                self._final_result.get("left_2", 0) or 0
            )
            grade_value = max(right_max, left_max)
            base_data["value"] = {
                "rightGrip": right_max,
                "leftGrip": left_max,
                "maxGrip": grade_value
            }
            base_data["grade"] = self._calculate_grade(mapped_exercise, grade_value, gender, age)

        elif mapped_exercise == "longJump":
            grade_value = max(
                self._final_result.get("jump_1", 0) or 0,
                self._final_result.get("jump_2", 0) or 0
            )
            base_data["value"] = grade_value
            base_data["grade"] = self._calculate_grade(mapped_exercise, grade_value, gender, age)

        elif mapped_exercise == "50mRun":
            lane_id = self._final_result.get("lane_id", 3)
            grade_value = self._lane_results.get(lane_id, self._last_value)
            base_data["value"] = grade_value
            base_data["lane_id"] = lane_id
            base_data["grade"] = self._calculate_grade(mapped_exercise, grade_value, gender, age)

        else:
            # sitAndReach, shuttleRun, rollingUp 등
            grade_value = float(self._final_result.get("value", self._last_value) or 0)
            base_data["value"] = grade_value
            base_data["grade"] = self._calculate_grade(mapped_exercise, grade_value, gender, age)

        logger.info(f"📊 등급 계산 완료: {mapped_exercise}, 등급={base_data.get('grade')}")

        return base_data

    def _send_to_cloud(self, data: Dict) -> bool:
        """클라우드 전송"""
        try:
            import requests

            logger.info(f"☁️ 전송 데이터: {data}")

            response = requests.post(
                self._cloud_url,
                json=data,
                timeout=10,
                headers={"Content-Type": "application/json"}
            )

            if response.status_code == 200:
                logger.info(f"☁️ 전송 성공")
                return True
            else:
                logger.error(f"☁️ 전송 실패: {response.status_code}")
                logger.error(f"☁️ 응답 내용: {response.text}")
                return False

        except Exception as e:
            logger.error(f"☁️ 전송 오류 (네트워크 문제): {e}")
            return False

    # ==================== 상태 ====================

    def get_current_value(self) -> Dict:
        """현재 측정값"""
        return {
            "is_measuring": self._is_measuring,
            "exercise_type": self._exercise_type,
            "unit": self._unit,
            "value": self._current_value,
            "last_value": self._last_value
        }

    def get_body_measurement(self) -> Dict:
        """신체 측정 현재값"""
        bmi = self._calculate_bmi(self._body_height, self._body_weight)
        bmi_info = self._get_bmi_grade(bmi) if bmi else None

        return {
            "height": self._body_height,
            "weight": self._body_weight,
            "bmi": bmi,
            "bmi_info": bmi_info,
            "completed": self._body_height > 0 and self._body_weight > 0
        }

    def get_status(self) -> Dict:
        """전체 상태"""
        return {
            "is_measuring": self._is_measuring,
            "exercise_type": self._exercise_type,
            "unit": self._unit,
            "has_final_result": self._final_result is not None,
            "cloud_url": self._cloud_url,
            "sensor": self._sensor.get_status(),
            "tag_reader": self._tag_reader.get_status(),
            "50m_results": self._lane_results,
            "50m_start_times": {k: v.isoformat() for k, v in self._lane_start_times.items()},
            "body_measurement": {
                "height": self._body_height,
                "weight": self._body_weight
            }
        }