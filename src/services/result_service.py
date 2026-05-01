# src/services/result_service.py
"""측정 결과 저장 및 클라우드 전송 서비스"""

import os
import json
import requests
from datetime import datetime
from typing import Dict, Optional

from src.logger.logger import get_logger

logger = get_logger('ResultService')

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOCAL_DATA_DIR = os.path.join(BASE_DIR, "measurement_data")


class ResultService:
    """측정 결과 로컬 저장 + 클라우드 전송"""

    def __init__(self, server_ip: str):
        self._server_ip = server_ip
        self._cloud_url = f"http://{server_ip}/api/measure"

        # 로컬 저장 폴더 생성
        os.makedirs(LOCAL_DATA_DIR, exist_ok=True)

        logger.info(f"✅ ResultService 초기화")
        logger.info(f"   클라우드: {self._cloud_url}")
        logger.info(f"   로컬: {LOCAL_DATA_DIR}")

    def save_result(self, data: Dict) -> Dict:
        """결과 저장 (로컬 + 클라우드)"""
        logger.info(f"📤 결과 저장 시작: {data}")

        local_ok = self._save_to_local(data)
        cloud_ok = self._send_to_cloud(data)

        return {
            "success": local_ok or cloud_ok,
            "local": local_ok,
            "cloud": cloud_ok
        }

    # ==================== 로컬 저장 ====================

    def _get_today_file_path(self) -> str:
        """오늘 날짜 파일 경로 반환"""
        today = datetime.now().strftime("%Y-%m-%d")
        return os.path.join(LOCAL_DATA_DIR, f"{today}.json")

    def _save_to_local(self, data: Dict) -> bool:
        """로컬 파일에 저장 (태그번호 + 운동타입 기준 업데이트)"""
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
                logger.info(f"💾 로컬 업데이트: 태그={tag_number}, 운동={exercise_type}")
            else:
                # 새 데이터 추가
                existing_data.append(data)
                logger.info(f"💾 로컬 추가: 태그={tag_number}, 운동={exercise_type}")

            # 저장
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(existing_data, f, ensure_ascii=False, indent=2)

            logger.info(f"💾 저장 완료: {file_path} (총 {len(existing_data)}건)")
            return True

        except Exception as e:
            logger.error(f"❌ 로컬 저장 실패: {e}")
            return False

    # ==================== 클라우드 전송 ====================

    def _send_to_cloud(self, data: Dict) -> bool:
        """클라우드 서버 전송"""
        try:
            logger.info(f"☁️ 클라우드 전송 시작: {self._cloud_url}")

            response = requests.post(
                self._cloud_url,
                json=data,
                timeout=10,
                headers={"Content-Type": "application/json"}
            )

            if response.status_code == 200:
                logger.info(f"☁️ 클라우드 전송 성공")
                return True
            else:
                logger.error(f"☁️ 클라우드 전송 실패: {response.status_code}")
                logger.error(f"☁️ 응답 내용: {response.text}")
                return False

        except requests.exceptions.Timeout:
            logger.error(f"❌ 클라우드 전송 타임아웃")
            return False
        except requests.exceptions.ConnectionError:
            logger.error(f"❌ 클라우드 연결 실패 (네트워크 문제)")
            return False
        except Exception as e:
            logger.error(f"❌ 클라우드 전송 오류: {e}")
            return False

    # ==================== 로컬 데이터 조회 ====================

    def get_today_results(self) -> list:
        """오늘 저장된 결과 조회"""
        try:
            file_path = self._get_today_file_path()
            if os.path.exists(file_path):
                with open(file_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            return []
        except Exception as e:
            logger.error(f"❌ 로컬 데이터 조회 실패: {e}")
            return []

    def get_results_by_date(self, date_str: str) -> list:
        """특정 날짜 결과 조회 (YYYY-MM-DD 형식)"""
        try:
            file_path = os.path.join(LOCAL_DATA_DIR, f"{date_str}.json")
            if os.path.exists(file_path):
                with open(file_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            return []
        except Exception as e:
            logger.error(f"❌ 로컬 데이터 조회 실패: {e}")
            return []


# 전역 인스턴스
_result_service: ResultService = None


def init_result_service(server_ip: str) -> ResultService:
    """ResultService 초기화"""
    global _result_service
    _result_service = ResultService(server_ip)
    return _result_service


def get_result_service() -> Optional[ResultService]:
    """ResultService 인스턴스 반환"""
    global _result_service
    return _result_service