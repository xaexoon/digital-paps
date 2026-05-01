# src/services/local_storage_service.py

import os
import json
from typing import Dict, List, Optional
from datetime import datetime

from src.logger.logger import get_logger

logger = get_logger('LocalStorageService')

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOCAL_DATA_DIR = os.path.join(BASE_DIR, "measurement_data")


class LocalStorageService:
    """측정 데이터 로컬 저장 서비스"""

    def __init__(self, data_dir: Optional[str] = None):
        """
        :param data_dir: 데이터 저장 디렉토리 (기본값: measurement_data)
        """
        self._data_dir = data_dir or LOCAL_DATA_DIR
        os.makedirs(self._data_dir, exist_ok=True)
        logger.info(f"💾 로컬 저장소 초기화: {self._data_dir}")

    def _get_file_path(self, date: Optional[datetime] = None) -> str:
        """날짜별 파일 경로 반환"""
        target_date = date or datetime.now()
        filename = target_date.strftime("%Y-%m-%d") + ".json"
        return os.path.join(self._data_dir, filename)

    def _load_file(self, file_path: str) -> List[Dict]:
        """파일에서 데이터 로드"""
        if not os.path.exists(file_path):
            return []

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError as e:
            logger.error(f"❌ JSON 파싱 오류: {file_path}, {e}")
            return []
        except Exception as e:
            logger.error(f"❌ 파일 읽기 오류: {file_path}, {e}")
            return []

    def _save_file(self, file_path: str, data: List[Dict]) -> bool:
        """파일에 데이터 저장"""
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return True
        except Exception as e:
            logger.error(f"❌ 파일 저장 오류: {file_path}, {e}")
            return False

    def save(self, data: Dict) -> bool:
        """
        측정 데이터 저장 (태그번호 + 운동타입 기준 upsert)

        :param data: 측정 데이터 (tag_number, exercise_type 필수)
        :return: 성공 여부
        """
        try:
            file_path = self._get_file_path()
            tag_number = data.get("tag_number")
            exercise_type = data.get("exercise_type")

            if not tag_number or not exercise_type:
                logger.warning("⚠️ tag_number 또는 exercise_type 누락")
                return False

            # 기존 데이터 로드
            existing_data = self._load_file(file_path)

            # 같은 태그번호 + 같은 운동 타입 찾기
            found_index = None
            for i, item in enumerate(existing_data):
                if (item.get("tag_number") == tag_number and
                        item.get("exercise_type") == exercise_type):
                    found_index = i
                    break

            if found_index is not None:
                existing_data[found_index] = data
                logger.info(f"💾 로컬 업데이트: 태그 {tag_number}, 운동 {exercise_type}")
            else:
                existing_data.append(data)
                logger.info(f"💾 로컬 추가: 태그 {tag_number}, 운동 {exercise_type}")

            # 저장
            if self._save_file(file_path, existing_data):
                logger.info(f"💾 저장 완료: {file_path} (총 {len(existing_data)}건)")
                return True
            return False

        except Exception as e:
            logger.error(f"💾 로컬 저장 실패: {e}")
            return False

    def get_by_tag(self, tag_number: str, date: Optional[datetime] = None) -> List[Dict]:
        """태그번호로 측정 데이터 조회"""
        file_path = self._get_file_path(date)
        data = self._load_file(file_path)
        return [item for item in data if item.get("tag_number") == tag_number]

    def get_by_exercise(self, exercise_type: str, date: Optional[datetime] = None) -> List[Dict]:
        """운동 타입으로 측정 데이터 조회"""
        file_path = self._get_file_path(date)
        data = self._load_file(file_path)
        return [item for item in data if item.get("exercise_type") == exercise_type]

    def get_all(self, date: Optional[datetime] = None) -> List[Dict]:
        """해당 날짜의 모든 측정 데이터 조회"""
        file_path = self._get_file_path(date)
        return self._load_file(file_path)

    def delete_by_tag(self, tag_number: str, exercise_type: Optional[str] = None,
                      date: Optional[datetime] = None) -> int:
        """
        태그번호로 측정 데이터 삭제

        :param tag_number: 태그번호
        :param exercise_type: 운동 타입 (None이면 해당 태그의 모든 데이터 삭제)
        :param date: 날짜 (None이면 오늘)
        :return: 삭제된 건수
        """
        file_path = self._get_file_path(date)
        data = self._load_file(file_path)

        original_count = len(data)

        if exercise_type:
            data = [item for item in data
                    if not (item.get("tag_number") == tag_number and
                            item.get("exercise_type") == exercise_type)]
        else:
            data = [item for item in data if item.get("tag_number") != tag_number]

        deleted_count = original_count - len(data)

        if deleted_count > 0:
            self._save_file(file_path, data)
            logger.info(f"🗑️ 삭제 완료: 태그 {tag_number}, {deleted_count}건")

        return deleted_count

    def get_statistics(self, date: Optional[datetime] = None) -> Dict:
        """해당 날짜의 통계 조회"""
        data = self.get_all(date)

        exercise_counts = {}
        for item in data:
            exercise = item.get("exercise_type", "unknown")
            exercise_counts[exercise] = exercise_counts.get(exercise, 0) + 1

        unique_tags = set(item.get("tag_number") for item in data if item.get("tag_number"))

        return {
            "total_count": len(data),
            "unique_tags": len(unique_tags),
            "exercise_counts": exercise_counts,
            "date": (date or datetime.now()).strftime("%Y-%m-%d")
        }