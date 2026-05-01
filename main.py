# main.py
import multiprocessing
import signal
import sys
import configparser
import time
import os
from dataclasses import dataclass

from src.cloud.cloud_sync import sync_grade_standards
from src.logger.logger import get_logger
from src.web_server.web_server import start_web_server

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

logger = get_logger('Main')

@dataclass
class Config:
    tag_port: str
    sensor_port: str
    baudrate: int
    server_ip: str = ''

    @classmethod
    def from_ini(cls, path: str) -> 'Config':
        config = configparser.ConfigParser()
        config.read(path, encoding='utf-8')

        def clean(value: str) -> str:
            if value is None:
                return None
            return value.strip().strip('"').strip("'")

        return cls(
            tag_port=clean(config.get('option', 'tag_port', fallback='COM7')),
            sensor_port=clean(config.get('option', 'sensor_port', fallback='COM8')),
            baudrate=config.getint('option', 'baudrate', fallback=115200),
            server_ip=clean(config.get('option', 'server_ip', fallback='')),
        )


def sync_from_cloud(config: Config) -> None:
    if not config.server_ip:
        logger.warning("server_ip 미설정. 동기화 건너뜀")
        return

    api_url = f"http://{config.server_ip}/api/grade/standards"
    local_path = os.path.join(BASE_DIR, 'src', 'param', 'grade_standards.py')

    if sync_grade_standards(api_url, local_path):
        logger.info("클라우드 동기화 성공")
    else:
        logger.info("로컬 기존 파일 사용")



class ProcessManager:
    """프로세스 생명주기 관리"""

    def __init__(self):
        self._processes: dict[str, multiprocessing.Process] = {}

    def start(self, name: str, target, args=()) -> None:
        process = multiprocessing.Process(target=target, args=args, name=name)
        process.start()
        self._processes[name] = process
        logger.info(f"프로세스 시작: {name}")

    def shutdown_all(self, timeout: int = 5) -> None:
        """모든 프로세스 종료"""
        for name, process in self._processes.items():
            if not process.is_alive():
                continue

            logger.info(f"프로세스 종료 중: {name}")
            process.terminate()
            process.join(timeout=timeout)

            if process.is_alive():
                logger.warning(f"프로세스 강제 종료: {name}")
                process.kill()

        logger.info("모든 프로세스 종료 완료")

    def is_alive(self, name: str) -> bool:
        process = self._processes.get(name)
        return process.is_alive() if process else False


def main():
    multiprocessing.freeze_support()

    # 설정 로드
    config_path = os.path.join(BASE_DIR, 'option.ini')
    config = Config.from_ini(config_path)

    logger.info("설정 로드 완료")
    logger.info(f"  센서 포트: {config.sensor_port}")
    logger.info(f"  태그 포트: {config.tag_port}")
    logger.info(f"  Baudrate: {config.baudrate}")

    sync_from_cloud(config)

    # 프로세스 매니저
    manager = ProcessManager()

    # 시그널 핸들러 등록
    def handle_shutdown(sig, frame):
        logger.info("종료 신호 수신")
        manager.shutdown_all()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)

    # 웹 서버 시작
    manager.start("WebServer", start_web_server, args=(config.__dict__,))

    # 메인 루프
    try:
        while manager.is_alive("WebServer"):
            time.sleep(1)
        logger.error("웹 서버 프로세스 비정상 종료")
    except KeyboardInterrupt:
        handle_shutdown(signal.SIGINT, None)


if __name__ == "__main__":
    main()