"""
Log Event Handler — Watchdog Observer Event Handler

Bu modül, watchdog kütüphanesi ile dosya sistemi olaylarını
(özellikle dosya değişikliklerini) yakalamak için kullanılan
:class:`LogEventHandler` sınıfını içerir.

Bu sınıf, producer tarafında log dosyasına yazılan yeni satırları
algılayıp bir kuyruk dosyasına (``log_queue.txt``) iletmekten sorumludur.
"""

import os
import threading
import logging
import fcntl
from typing import List

from watchdog.events import FileSystemEventHandler

logger = logging.getLogger(__name__)


class LogEventHandler(FileSystemEventHandler):
    """
    Watchdog Filesystem Event Handler — Log dosyası değişikliklerini izler.

    :class:`watchdog.events.FileSystemEventHandler` sınıfından türetilir.
    :meth:`on_modified` olayı tetiklendiğinde, ilgili ``.log`` dosyasındaki
    son okunan konumdan (``_last_position``) itibaren yeni satırları okur
    ve belirtilen kuyruk dosyasına (``queue_file``) iletir.

    Attributes:
        queue_file (str): Kuyruk dosyasının tam yolu.
        _last_position (int): Log dosyasında en son okunan bayt konumu.
        _lock (threading.Lock): Dosya okuma/yazma işlemlerinde
            yarış durumunu (race condition) önlemek için re-entrant lock.
    """

    def __init__(self, queue_file_path: str) -> None:
        """
        Args:
            queue_file_path: Kuyruk dosyasının tam yolu
                (örn. ``/var/log/app/log_queue.txt``).
        """
        super().__init__()
        self.queue_file: str = queue_file_path
        self._last_position: int = 0
        self._lock: threading.Lock = threading.Lock()

    def on_modified(self, event) -> None:
        """
        Bir dosya veya dizin değiştiğinde tetiklenir.

        Yalnızca:
        - Dizin değişikliği olmayan (``event.is_directory = False``)
        - ``.jsonl`` uzantılı dosyalar (``event.src_path.endswith('.jsonl')``)

        için işlem yapar. Log dosyasındaki yeni satırları okuyup
        kuyruk dosyasına ekler (append).

        Args:
            event: :class:`watchdog.events.FileModifiedEvent` —
                dosya sistemi değişiklik olayı.
        """
        # ------------------------------------------------------------------
        # Filtre 1: Dizin değişikliklerini yok say
        # ------------------------------------------------------------------
        if event.is_directory:
            return

        # ------------------------------------------------------------------
        # Filtre 2: Sadece .jsonl uzantılı dosyaları işle
        # ------------------------------------------------------------------
        src_path: str = event.src_path
        if not src_path.endswith('.jsonl'):
            return

        logger.debug("Dosya değişikliği algılandı: %s", src_path)

        # ------------------------------------------------------------------
        # Lock ile race condition koruması altında oku ve yaz
        # ------------------------------------------------------------------
        with self._lock:
            try:
                # Log dosyasını aç ve son okunan konuma git
                with open(src_path, 'r', encoding='utf-8') as log_file:
                    log_file.seek(self._last_position)

                    # Yeni satırları oku
                    new_lines: List[str] = log_file.readlines()

                    if new_lines:
                        # Yeni satırları queue dosyasına append modunda yaz
                        # flock ile cross-process koruma (consumer safe rotation ile yarışı önler)
                        with open(self.queue_file, 'a', encoding='utf-8') as queue_f:
                            fcntl.flock(queue_f.fileno(), fcntl.LOCK_EX)
                            try:
                                for line in new_lines:
                                    queue_f.write(line)
                                    logger.debug(
                                        "Queue'ya yazıldı: %s",
                                        line.rstrip('\n'),
                                    )
                            finally:
                                fcntl.flock(queue_f.fileno(), fcntl.LOCK_UN)

                    # Okuma pozisyonunu güncelle
                    self._last_position = log_file.tell()

            except FileNotFoundError:
                logger.warning(
                    "Dosya bulunamadı: %s — atlanıyor.", src_path,
                )
            except PermissionError:
                logger.error(
                    "Dosya okuma/yazma izni hatası: %s", src_path,
                )
            except Exception as exc:
                logger.error(
                    "Beklenmeyen hata: %s — %s", src_path, exc,
                )
