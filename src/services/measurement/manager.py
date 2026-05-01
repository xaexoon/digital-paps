# src/services/measurement/manager.py

from typing import Optional, Dict, Callable, List
from datetime import datetime
import threading

from src.services.audio_service import get_audio_service
from src.services.sensor_service import SensorService
from src.services.tag_reader import TagReader
from src.logger.logger import get_logger
from src.param.grade_standards import GRADE_STANDARDS
from src.services.result_service import get_result_service

from src.services.measurement.run_50m import Run50mMeasurement
from src.services.measurement.grip_strength import GripStrengthMeasurement
from src.services.measurement.long_jump import LongJumpMeasurement
from src.services.measurement.body_measurement import BodyMeasurement
from src.services.measurement.shuttle_run import ShuttleRunMeasurement
from src.services.measurement.sit_and_reach import SitAndReachMeasurement
from src.services.measurement.rolling_up import RollingUpMeasurement

logger = get_logger('MeasurementManager')


class MeasurementManager:
    """센서 및 태그 리더 연결 관리"""

    def __init__(self,
                 sensor_port: str,
                 tag_port: str,
                 baudrate: int = 115200,
                 on_sensor_data: Optional[Callable[[Dict], None]] = None,
                 on_tag: Optional[Callable[[Dict], None]] = None,
                 on_complete: Optional[Callable[[Dict], None]] = None,
                 on_sensor_status: Optional[Callable[[bool, str], None]] = None
                 ):

        # 포트 설정
        self._sensor_port = sensor_port
        self._tag_port = tag_port
        self._baudrate = baudrate

        # 콜백 저장
        self.on_sensor_data = on_sensor_data
        self.on_tag = on_tag
        self.on_complete = on_complete
        self.on_sensor_status = on_sensor_status

        # 현재 측정 상태
        self._current_exercise: Optional[str] = None
        self._is_measuring: bool = False

        # ★ 태그 인식 대기 중인 측정 결과 큐 (리스트)
        self._pending_results: List[Dict] = []
        # ★ 이미 인식된 태그번호 (중복 방지)
        self._recognized_tags: set = set()

        # 센서
        self._sensor = SensorService(
            port=sensor_port,
            baudrate=baudrate,
            on_data=self._on_sensor_data,
            on_status_change=self.on_sensor_status
        )

        # 태그
        self._tag_reader = TagReader(
            port=tag_port,
            baudrate=baudrate
        )

        # 측정 모듈들
        self._run_50m = Run50mMeasurement(audio_service=get_audio_service())
        self._grip_strength = GripStrengthMeasurement()
        self._long_jump = LongJumpMeasurement()
        self._body_measurement = BodyMeasurement()
        self._shuttle_run = ShuttleRunMeasurement(
            audio_service=get_audio_service(),
            websocket_callback=self._broadcast_shuttle_run_state
        )
        self._sit_and_reach = SitAndReachMeasurement()
        self._rolling_up = RollingUpMeasurement(
            audio_service=get_audio_service(),
            websocket_callback=self._broadcast_rolling_up_state
        )

        logger.info(f"MeasurementManager 초기화: 센서={sensor_port}, 태그={tag_port}")

    def _broadcast_rolling_up_state(self, data: Dict) -> None:
        """윗몸말아올리기 상태를 WebSocket으로 전송"""
        if self.on_sensor_data:
            logger.info(f"📤 윗몸말아올리기 상태 전송: {data}")
            self.on_sensor_data(data)

    def _broadcast_shuttle_run_state(self, data: Dict) -> None:
        """셔틀런 상태를 WebSocket으로 전송"""
        if self.on_sensor_data:
            logger.info(f"📤 셔틀런 상태 전송: {data}")
            self.on_sensor_data(data)

    def _on_body_measurement_result(self, result: Dict) -> None:
        """★ HGM-8 신체측정 완료 콜백"""
        logger.info(f"📥 신체측정 완료: 체중={result.get('weight')}kg, 신장={result.get('height')}cm")

        # ★ 바로 결과 큐에 추가 (태그 인식 대기)
        self.set_final_result({
            "exercise_type": "bodyMeasurement",
            "height": result.get("height"),
            "weight": result.get("weight"),
            "unit": "cm/kg",
        })

        # ★ 프론트에 측정 완료 알림 (태그 모달 띄우기 위해)
        if self.on_complete:
            self.on_complete({
                "exercise_type": "bodyMeasurement",
                "height": result.get("height"),
                "weight": result.get("weight"),
                "bmi": result.get("bmi"),
                "is_completed": True,
                "waiting_for_tag": True,
            })

    # =================== 연결 관리 ====================

    def connect_all(self) -> Dict[str, bool]:
        """센서 + 태그 리더 연결"""
        sensor_ok = self._sensor.connect()
        tag_ok = self._tag_reader.connect()

        if tag_ok:
            self._tag_reader.start(callback=self._on_tag_detected)

        logger.info(f"연결 결과: 센서={sensor_ok}, 태그={tag_ok}")
        return {"sensor": sensor_ok, "tag_reader": tag_ok}

    def disconnect_all(self) -> None:
        """전체 연결 해제"""
        self._sensor.disconnect()
        self._tag_reader.disconnect()

        if self.on_sensor_status:
            self.on_sensor_status(False, self._sensor_port)

        logger.info("센서 및 태그리더기 연결 해제 완료")

    # ==================== 상태 조회 ====================

    def get_status(self) -> Dict:
        """현재 상태 반환"""
        sensor_connected = False
        if hasattr(self._sensor, 'is_connected'):
            attr = getattr(self._sensor, 'is_connected')
            sensor_connected = attr() if callable(attr) else attr

        tag_connected = False
        if hasattr(self._tag_reader, 'is_connected'):
            attr = getattr(self._tag_reader, 'is_connected')
            tag_connected = attr() if callable(attr) else attr

        return {
            "sensor": {
                "is_connected": sensor_connected,
                "port": self._sensor_port
            },
            "tag_reader": {
                "is_connected": tag_connected,
                "port": self._tag_port
            },
            "measurement": {
                "is_measuring": self._is_measuring,
                "current_exercise": self._current_exercise,
                "pending_results": len(self._pending_results)
            }
        }

    # ==================== 측정 시작/종료 ====================

    def start_measurement(self, exercise_type: str, active_lanes: List[int] = None) -> Dict:
        """측정 시작"""

        if exercise_type != "bodyMeasurement":
            if not self._sensor.is_connected():
                logger.warning(f"⚠️ 센서 미연결 상태에서 측정 시도: {exercise_type}")
                return {"success": False, "message": "센서가 연결되어 있지 않습니다."}

        self._current_exercise = exercise_type
        self._is_measuring = True
        self._recognized_tags.clear()

        if exercise_type == "bodyMeasurement":
            switch_ok = self._sensor.switch_to_body_measurement(
                on_raw_packet=self._body_measurement.handle_packet
            )
            if not switch_ok:
                self._current_exercise = None
                self._is_measuring = False
                return {"success": False, "message": "신체측정 모드 전환 실패"}

            result = self._body_measurement.start(callback=self._on_body_measurement_result)
            if not result.get("success"):
                self._current_exercise = None
                self._is_measuring = False
                self._sensor.switch_to_normal()
                return result

        elif exercise_type == "shuttleRun":
            self._shuttle_run.start(active_lanes=active_lanes)
        elif exercise_type == "50mRun":
            self._run_50m.start()
        elif exercise_type == "rollingUp":
            self._rolling_up.start()

        logger.info(f"측정 시작: {exercise_type}, 활성레인={active_lanes}, 현재 큐: {len(self._pending_results)}개")
        return {"success": True, "message": f"{exercise_type} 측정 시작", "exercise_type": exercise_type}

    def stop_measurement(self) -> Dict:
        exercise = self._current_exercise

        if exercise == "bodyMeasurement":
            self._body_measurement.stop()
            self._sensor.switch_to_normal()
        elif exercise == "shuttleRun":
            self._shuttle_run.stop()
        elif exercise == "rollingUp":
            self._rolling_up.stop()

        self._current_exercise = None
        self._is_measuring = False
        logger.info(f"측정 종료: {exercise}")
        return {"success": True, "message": "측정 종료", "exercise_type": exercise}

    def set_final_result(self, data: Dict) -> Dict:
        """★ 최종 결과를 큐에 추가 (태그 인식 대기)"""
        exercise_type = data.get("exercise_type")
        player_mode = data.get("player_mode") or 1
        lane_id = data.get("lane_id")

        logger.info(f"📥 결과 저장 요청: {exercise_type}, 모드={player_mode}명, 레인={lane_id}, 현재 큐={len(self._pending_results)}개")

        if player_mode == 1:
            self._pending_results = [data]
        else:
            existing_lanes = [r.get("lane_id") for r in self._pending_results]
            if lane_id in existing_lanes:
                logger.info(f"⏭️ 레인 {lane_id} 이미 큐에 존재 - 중복 무시 (큐: {len(self._pending_results)}개)")
                return {
                    "success": True,
                    "message": f"이미 저장됨 - 중복 무시 (큐: {len(self._pending_results)}개)",
                    "data": data
                }
            self._pending_results.append(data)

        logger.info(f"✅ 결과 큐 추가 완료: 큐={len(self._pending_results)}개, 레인들={[r.get('lane_id') for r in self._pending_results]}")

        return {
            "success": True,
            "message": f"결과 저장 완료 - 태그 인식 대기 중 (큐: {len(self._pending_results)}개)",
            "data": data
        }

    # ==================== 50m 달리기 전용 ====================

    def start_50m_lane(self, lane_id: int, start_time: str) -> Dict:
        """50m 레인 출발 시간 등록"""
        try:
            dt = datetime.fromisoformat(start_time.replace('Z', '+00:00'))
            result = self._run_50m.start_lane(lane_id, dt)
            return result
        except Exception as e:
            logger.error(f"50m 출발 등록 실패: {e}")
            return {"success": False, "message": str(e)}

    def get_50m_results(self) -> Dict:
        """50m 결과 조회"""
        return self._run_50m.get_results()

    def clear_50m_data(self) -> Dict:
        """50m 데이터 초기화"""
        self._run_50m.clear()
        return {"success": True, "message": "50m 데이터 초기화 완료"}

    # ==================== 내부 콜백 ====================

    def _on_tag_detected(self, tag_data: Dict) -> None:
        """★ 태그 감지 콜백 - 프론트 즉시 응답 후 저장은 백그라운드"""

        tag_number = tag_data.get('tag_number')
        gender_code = tag_data.get('gender')
        age = tag_data.get('age')

        gender = "female" if gender_code == "F" else "male"

        logger.info(f"🏷️ 태그 감지: 번호={tag_number}, 성별={gender}, 나이={age}")

        if not self._pending_results:
            logger.info(f"ℹ️ 대기 중인 측정 결과 없음 - 태그만 인식됨")
            if self.on_tag:
                self.on_tag(tag_data)
            return

        tag_key = str(tag_number)
        if tag_key in self._recognized_tags:
            logger.info(f"⏭️ 이미 인식된 태그번호 ({tag_key}) - 중복 무시")
            return
        self._recognized_tags.add(tag_key)

        if self.on_tag:
            self.on_tag(tag_data)

        pending = self._pending_results.pop(0)

        logger.info(f"📊 태그 인식 완료 - 측정 결과 처리 시작 (남은 큐: {len(self._pending_results)}개)")

        exercise_type = pending.get("exercise_type")

        complete_result = self._build_result_data(exercise_type, gender, age, tag_number, pending)

        logger.info(f"✅ 측정 완료: {complete_result}")

        # ★ 프론트에 즉시 결과 전송 (저장보다 먼저!)
        if self.on_complete:
            self.on_complete(complete_result)

        # ★ 저장은 백그라운드 스레드로 처리 (클라우드 타임아웃이 프론트를 블로킹하지 않음)
        def _save_in_background(result_data):
            try:
                result_service = get_result_service()
                if result_service:
                    save_result = result_service.save_result(result_data)
                    logger.info(f"📤 저장 결과: 로컬={save_result['local']}, 클라우드={save_result['cloud']}")
                else:
                    logger.warning("⚠️ ResultService가 초기화되지 않았습니다.")
            except Exception as e:
                logger.error(f"❌ 백그라운드 저장 오류: {e}")

        save_thread = threading.Thread(target=_save_in_background, args=(complete_result,), daemon=True)
        save_thread.start()

    # ==================== 결과 데이터 생성 ====================

    def _build_result_data(self, exercise_type: str, gender: str, age: int, tag_number, pending: Dict) -> Dict:
        """★ 운동 타입별 결과 데이터 생성"""

        base_data = {
            "tag_number": str(tag_number),
            "exercise_type": exercise_type,
            "unit": pending.get("unit", ""),
            "gender": gender,
            "age": age,
            "timestamp": datetime.now().isoformat(),
            "measured_dt": datetime.now().isoformat(),
        }

        # 악력
        if exercise_type == "gripStrength":
            right_1 = pending.get("right_1") or 0
            right_2 = pending.get("right_2") or 0
            left_1 = pending.get("left_1") or 0
            left_2 = pending.get("left_2") or 0

            right_max = max(right_1, right_2)
            left_max = max(left_1, left_2)
            value = max(right_max, left_max)

            result = self._calculate_grade(exercise_type, value, gender, age)
            right_result = self._calculate_grade(exercise_type, right_max, gender, age)
            left_result = self._calculate_grade(exercise_type, left_max, gender, age)

            return {
                **base_data,
                "right": right_max,
                "left": left_max,
                "value": value,
                "grade": result.get("grade") if result else None,
                "score": result.get("score") if result else None,
                "right_grade": right_result.get("grade") if right_result else None,
                "right_score": right_result.get("score") if right_result else None,
                "left_grade": left_result.get("grade") if left_result else None,
                "left_score": left_result.get("score") if left_result else None,
            }

        # 제자리멀리뛰기
        elif exercise_type == "longJump":
            jump_1 = pending.get("jump_1") or 0
            jump_2 = pending.get("jump_2") or 0
            value = max(jump_1, jump_2)

            result = self._calculate_grade(exercise_type, value, gender, age)

            return {
                **base_data,
                "jump_1": jump_1,
                "jump_2": jump_2,
                "value": value,
                "grade": result.get("grade") if result else None,
                "score": result.get("score") if result else None,
            }

        # 50m 달리기
        elif exercise_type == "50mRun":
            lane_id = pending.get("lane_id")
            value = pending.get("value") or 0

            result = self._calculate_grade(exercise_type, value, gender, age)

            return {
                **base_data,
                "lane_id": lane_id,
                "value": value,
                "grade": result.get("grade") if result else None,
                "score": result.get("score") if result else None,
            }

        # ★ 신체측정
        elif exercise_type == "bodyMeasurement":
            height = pending.get("height") or 0
            weight = pending.get("weight") or 0

            self._body_measurement.height = height
            self._body_measurement.weight = weight

            bmi = self._body_measurement.calculate_bmi()
            bmi_grade = BodyMeasurement.get_bmi_grade(bmi, gender, age) if bmi else None

            return {
                **base_data,
                "height": height,
                "weight": weight,
                "bmi": bmi,
                "value": bmi,
                "grade": bmi_grade.get("grade") if bmi_grade else None,
                "score": bmi_grade.get("score") if bmi_grade else None,
            }

        # 기타 (shuttleRun, sitAndReach, rollingUp 등)
        else:
            value = float(pending.get("value") or 0)
            result = self._calculate_grade(exercise_type, value, gender, age)

            return {
                **base_data,
                "value": value,
                "grade": result.get("grade") if result else None,
                "score": result.get("score") if result else None,
            }

    # ==================== 등급 계산 ====================

    def _calculate_grade(self, exercise_type: str, value: float, gender: str, age: int) -> Optional[Dict]:
        """등급 + 점수 계산 (list 기반 구조)

        Returns:
            {"grade": 1~5, "score": 0~20} 또는 None
        """
        if not all([exercise_type, value is not None, gender, age]):
            logger.warning(f"등급 계산 불가: 필수 값 누락")
            return None

        try:
            standards = GRADE_STANDARDS.get(exercise_type, {}).get(gender, {}).get(age, [])

            if not standards:
                logger.warning(f"등급 기준 없음: {exercise_type}/{gender}/{age}")
                return None

            # ★ list를 순회하며 범위 매칭
            for item in standards:
                min_val = item.get("min")
                max_val = item.get("max")

                if min_val <= value <= max_val:
                    grade = item.get("grade")
                    score = item.get("score")
                    logger.info(f"📈 등급 판정: {value} → {grade}등급, {score}점 (범위: {min_val}~{max_val})")
                    return {"grade": grade, "score": score}

            logger.warning(f"등급 범위 밖: {exercise_type}, 값={value}")
            return None

        except Exception as e:
            logger.error(f"등급 계산 오류: {e}")
            return None

    # ==================== 센서 데이터 수신 ====================

    def _on_sensor_data(self, data: dict) -> None:
        """센서 데이터 수신 콜백 (SensorService 경유 - 신체측정 제외)"""
        exercise_type = data.get("exercise")
        logger.info(f"📥 센서 데이터 수신: exercise={exercise_type}, data={data}")

        if self._current_exercise and exercise_type != self._current_exercise:
            logger.warning(f"⚠️ 센서 불일치: 현재={self._current_exercise}, 수신={exercise_type}")
            if self.on_sensor_data:
                self.on_sensor_data({
                    "exercise": exercise_type,
                    "event": "wrong_sensor",
                    "expected": self._current_exercise,
                    "received": exercise_type
                })
            return

        result = None

        if exercise_type == "50mRun":
            result = self._run_50m.process_sensor_data(data)
        elif exercise_type == "gripStrength":
            result = self._grip_strength.process_sensor_data(data)
        elif exercise_type == "longJump":
            result = self._long_jump.process_sensor_data(data)
        elif exercise_type == "shuttleRun":
            result = self._shuttle_run.process_sensor_data(data)
        elif exercise_type == "sitAndReach":
            result = self._sit_and_reach.process_sensor_data(data)
        elif exercise_type == "rollingUp":
            result = self._rolling_up.process_sensor_data(data)

        logger.info(f"📊 result 값: {result}")

        if result and self.on_sensor_data:
            logger.info(f"📤 웹소켓 전송: {result}")
            self.on_sensor_data(result)
        else:
            logger.info(f"⚠️ 전송 안됨: result={result}, on_sensor_data={self.on_sensor_data is not None}")