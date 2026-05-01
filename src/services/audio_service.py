import os
import platform
import subprocess
import tempfile
from src.logger.logger import get_logger

logger = get_logger('AudioService')

IS_WINDOWS = platform.system() == 'Windows'
IS_LINUX = platform.system() == 'Linux'


class AudioService:
    """오디오 출력 서비스 - Windows: pygame/powershell, Linux(라즈베리파이): pw-play/mpv"""

    def __init__(self):
        self._initialized = False
        self._use_pipewire = False
        self._use_pygame = False
        self._beep_file = None

        # === Linux (라즈베리파이) - PipeWire ===
        if IS_LINUX:
            try:
                result = subprocess.run(['which', 'pw-play'], capture_output=True, text=True)
                if result.returncode == 0:
                    self._use_pipewire = True
                    self._initialized = True
                    self._beep_file = self._generate_beep_file()
                    logger.info("✅ 오디오 초기화 완료 (PipeWire)")
                    return
            except Exception as e:
                logger.warning(f"⚠️ PipeWire 확인 실패: {e}")

        # === Windows / fallback - pygame ===
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=512)
            self._use_pygame = True
            self._initialized = True
            logger.info("✅ 오디오 초기화 완료 (pygame)")
            return
        except ImportError:
            logger.debug("pygame 미설치")
        except Exception as e:
            logger.warning(f"⚠️ pygame 초기화 실패: {e}")

        # === 최후 fallback - 시스템 명령어 ===
        self._initialized = True
        logger.warning("⚠️ 오디오 초기화 (시스템 명령어 fallback)")

    # ==================== 비프음 (fallback용) ====================

    def _generate_beep_file(self, frequency=1000, duration=0.4, volume=1.0):
        """비프음 WAV 파일 생성 (PipeWire fallback용)"""
        try:
            import numpy as np
            import wave

            sample_rate = 44100
            t = np.linspace(0, duration, int(sample_rate * duration), False)
            samples = (np.sin(2 * np.pi * frequency * t) * volume * 32767).astype(np.int16)

            fade_samples = int(sample_rate * 0.05)
            samples[-fade_samples:] = (samples[-fade_samples:] * np.linspace(1, 0, fade_samples)).astype(np.int16)

            filepath = os.path.join(tempfile.gettempdir(), 'paps_beep.wav')
            with wave.open(filepath, 'w') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sample_rate)
                wf.writeframes(samples.tobytes())

            logger.info(f"🔊 비프음 파일 생성: {filepath}")
            return filepath
        except Exception as e:
            logger.error(f"❌ 비프음 파일 생성 실패: {e}")
            return None

    def play_beep(self, frequency: int = 1000, duration: float = 0.4, volume: float = 0.8) -> bool:
        """비프음 재생 (mp3 비프 파일이 없을 때 fallback)"""
        if not self._initialized:
            return False

        if self._use_pipewire:
            try:
                if not self._beep_file or not os.path.exists(self._beep_file):
                    self._beep_file = self._generate_beep_file()
                subprocess.run(['pw-play', '--volume=1.5', self._beep_file], timeout=5)
                return True
            except Exception as e:
                logger.error(f"❌ PipeWire 비프 재생 실패: {e}")
                return False

        if self._use_pygame:
            try:
                import pygame
                import numpy as np

                sample_rate = 44100
                t = np.linspace(0, duration, int(sample_rate * duration), False)
                wave = (np.sin(2 * np.pi * frequency * t) * volume * 32767).astype(np.int16)

                fade_samples = int(sample_rate * 0.05)
                wave[-fade_samples:] = (wave[-fade_samples:] * np.linspace(1, 0, fade_samples)).astype(np.int16)

                sound_array = np.column_stack((wave, wave))
                sound = pygame.sndarray.make_sound(sound_array)
                sound.play()
                pygame.time.wait(int(duration * 1000))
                return True
            except Exception as e:
                logger.error(f"❌ pygame 비프 재생 실패: {e}")
                return False

        return False

    # ==================== 음성파일 재생 ====================

    def play_file(self, filepath: str, blocking: bool = False) -> bool:
        """음성파일(mp3/wav) 재생"""
        if not self._initialized:
            logger.error("❌ 오디오 서비스가 초기화되지 않았습니다.")
            return False

        if not os.path.exists(filepath):
            logger.error(f"❌ 파일 없음: {filepath}")
            return False

        logger.info(f"🔊 음성파일 재생: {filepath} (blocking={blocking})")

        if self._use_pygame:
            return self._play_file_pygame(filepath, blocking)
        elif self._use_pipewire:
            return self._play_file_linux(filepath, blocking)
        else:
            return self._play_file_fallback(filepath, blocking)

    def _play_file_pygame(self, filepath: str, blocking: bool = False) -> bool:
        """pygame으로 음성파일 재생"""
        try:
            import pygame
            import time

            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)

            pygame.mixer.music.load(filepath)
            pygame.mixer.music.play()

            if blocking:
                time.sleep(0.1)
                while pygame.mixer.music.get_busy():
                    time.sleep(0.1)

            return True
        except Exception as e:
            logger.error(f"❌ pygame 재생 실패: {e}")
            return self._play_file_fallback(filepath, blocking)

    def _play_file_linux(self, filepath: str, blocking: bool = False) -> bool:
        """Linux(라즈베리파이)에서 음성파일 재생"""
        try:
            ext = os.path.splitext(filepath)[1].lower()

            if ext == '.wav':
                if blocking:
                    subprocess.run(['pw-play', filepath], timeout=30)
                else:
                    subprocess.Popen(['pw-play', filepath])
                return True

            # mp3 등은 mpv 또는 ffplay
            for player in ['mpv', 'ffplay']:
                try:
                    result = subprocess.run(['which', player], capture_output=True, text=True)
                    if result.returncode == 0:
                        if player == 'mpv':
                            cmd = ['mpv', '--no-video', '--really-quiet', filepath]
                        else:
                            cmd = ['ffplay', '-nodisp', '-autoexit', '-loglevel', 'quiet', filepath]

                        if blocking:
                            subprocess.run(cmd, timeout=30)
                        else:
                            subprocess.Popen(cmd)
                        return True
                except:
                    continue

            logger.error("❌ mp3 재생 플레이어 없음 (sudo apt install mpv)")
            return False
        except Exception as e:
            logger.error(f"❌ Linux 음성파일 재생 실패: {e}")
            return False

    def _play_file_fallback(self, filepath: str, blocking: bool = False) -> bool:
        """시스템 기본 재생 (최후의 수단)"""
        try:
            if IS_WINDOWS:
                abs_path = os.path.abspath(filepath).replace('\\', '/')
                cmd = [
                    'powershell', '-WindowStyle', 'Hidden', '-Command',
                    f'Add-Type -AssemblyName presentationCore; '
                    f'$p = New-Object System.Windows.Media.MediaPlayer; '
                    f'$p.Open([Uri]"{abs_path}"); '
                    f'Start-Sleep -Milliseconds 500; '
                    f'$p.Play(); '
                    f'while($p.Position -lt $p.NaturalDuration.TimeSpan) {{ Start-Sleep -Milliseconds 200 }}; '
                    f'$p.Close()'
                ]
                if blocking:
                    subprocess.run(cmd, creationflags=subprocess.CREATE_NO_WINDOW, timeout=30)
                else:
                    subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW)
                return True
            else:
                if blocking:
                    subprocess.run(['aplay', filepath], timeout=30)
                else:
                    subprocess.Popen(['aplay', filepath])
                return True
        except Exception as e:
            logger.error(f"❌ fallback 재생 실패: {e}")
            if IS_WINDOWS:
                try:
                    os.startfile(filepath)
                    return True
                except:
                    pass
            return False

    # ==================== 재생 중지 ====================

    def stop(self):
        """재생 중지"""
        if self._use_pygame:
            try:
                import pygame
                pygame.mixer.music.stop()
                pygame.mixer.stop()
            except:
                pass

        if self._use_pipewire or IS_LINUX:
            try:
                subprocess.run(['pkill', '-f', 'pw-play'], capture_output=True)
                subprocess.run(['pkill', '-f', 'mpv'], capture_output=True)
                subprocess.run(['pkill', '-f', 'ffplay'], capture_output=True)
            except:
                pass


# ==================== 전역 인스턴스 ====================

audio_service: AudioService = None


def init_audio_service() -> AudioService:
    global audio_service
    audio_service = AudioService()
    return audio_service


def get_audio_service() -> AudioService:
    global audio_service
    if audio_service is None:
        audio_service = AudioService()
    return audio_service