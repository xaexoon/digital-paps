# src/cloud/cloud_sync.py
import os
import hashlib
import shutil
import requests

from src.logger.logger import get_logger

logger = get_logger('CloudSync')

REQUEST_TIMEOUT = 10


def _md5(content: str) -> str:
    return hashlib.md5(content.encode('utf-8')).hexdigest()


def _file_md5(filepath: str) -> str:
    with open(filepath, 'r', encoding='utf-8') as f:
        return _md5(f.read())

def sync_grade_standards(api_url: str, local_path: str) -> bool:
    try:
        logger.info(f"등급 기준표 요청: {api_url}")
        resp = requests.get(api_url, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()

        code = resp.text

        if not code.strip():
            logger.warning("API 응답이 비어있음. 로컬 파일 유지")
            return False

        # ★ 받은 코드가 유효한 Python인지 기본 검증
        if 'GRADE_STANDARDS' not in code:
            logger.warning("API 응답이 유효한 기준표가 아님. 로컬 파일 유지")
            return False

        # 기존 파일과 비교
        if os.path.exists(local_path):
            if _file_md5(local_path) == _md5(code):
                logger.info("등급 기준표 변경 없음")
                return True

            shutil.copy2(local_path, local_path + '.bak')
            logger.info("기존 파일 백업 완료")

        os.makedirs(os.path.dirname(local_path), exist_ok=True)

        with open(local_path, 'w', encoding='utf-8') as f:
            f.write(code)

        logger.info("등급 기준표 업데이트 완료")
        return True

    except requests.ConnectionError:
        logger.warning("API 서버 연결 실패. 로컬 파일 사용")
        return False
    except requests.Timeout:
        logger.warning("API 요청 타임아웃. 로컬 파일 사용")
        return False
    except requests.HTTPError as e:
        logger.warning(f"API 응답 오류 ({e.response.status_code}). 로컬 파일 사용")
        return False
    except Exception as e:
        logger.warning(f"동기화 실패: {e}. 로컬 파일 사용")
        return False