import logging
import os
from concurrent_log_handler import ConcurrentRotatingFileHandler

def get_logger(program_name, log_dir="logs/temp", log_level=logging.INFO):

    if not os.path.exists(log_dir):
        os.makedirs(log_dir)

    logger = logging.getLogger(program_name)

    if logger.handlers:
        return logger

    logger.setLevel(log_level)

    formatter = logging.Formatter(
        f"[%(asctime)s] [{program_name}] [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    log_file = os.path.join(log_dir, f"{program_name}.log")

    # ✅ 멀티프로세스 안전한 핸들러 사용
    file_handler = ConcurrentRotatingFileHandler(
        filename=log_file,
        maxBytes=10*1024*1024,  # 10MB
        backupCount=5,
        encoding='utf-8'
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    logger.propagate = False

    return logger