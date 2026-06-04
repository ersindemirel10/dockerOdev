"""
Log Producer — Producer Container Ana Giriş Noktası

Bu modül, log üretim sürecini yöneten :func:`main` fonksiyonunu içerir.

Sorumluluklar:
1. ``LOG_DIR`` ve ``LOG_FILE`` ortam değişkenlerini okuyarak çalışma dizinini belirleme
2. Gerekli dizinleri oluşturma
3. Arka planda periyodik (2-5 sn) log satırları üreten daemon thread başlatma
4. Watchdog Observer ile log dosyası değişikliklerini izleme
5. :class:`LogEventHandler` aracılığıyla yeni satırları kuyruk dosyasına iletme
6. Graceful shutdown (``KeyboardInterrupt``)
"""

import os
import random
import time
import logging
import threading
from typing import Tuple

from watchdog.observers.polling import PollingObserver

from data_templates import generate_log_line
from log_event_handler import LogEventHandler

# ---------------------------------------------------------------------------
# Logger kurulumu
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.DEBUG,
    format='[%(asctime)s] [%(levelname)s] %(name)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
)
logger = logging.getLogger(__name__)


def get_log_paths() -> Tuple[str, str, str]:
    """
    Ortam değişkenlerinden log dizini ve dosya adını okuyarak
    gerekli tam yolları döndürür.

    Returns:
        Tuple[str, str, str]: (log_dir, log_file_path, queue_file_path)

        - ``log_dir``: Log dosyalarının bulunduğu dizin.
        - ``log_file_path``: İzlenen log dosyasının tam yolu.
        - ``queue_file_path``: Kuyruk dosyasının tam yolu.
    """
    log_dir: str = os.getenv('LOG_DIR', '/shared/logs')
    log_file: str = os.getenv('LOG_FILE', 'raw_logs.jsonl')

    log_file_path: str = os.path.join(log_dir, log_file)
    queue_file_path: str = os.path.join(log_dir, 'log_queue.txt')

    return log_dir, log_file_path, queue_file_path


def ensure_directory(log_dir: str) -> None:
    """
    Belirtilen dizini yoksa oluşturur.

    Args:
        log_dir: Oluşturulacak dizinin yolu.
    """
    os.makedirs(log_dir, exist_ok=True)
    logger.info("Log dizini hazır: %s", log_dir)


def start_log_writer(log_file_path: str) -> threading.Thread:
    """
    Arka planda periyodik olarak log satırları üreten daemon thread başlatır.

    Thread her **2-5 saniyede** bir :func:`data_templates.generate_log_line`
    çağırarak yeni bir log satırını belirtilen dosyaya yazar ve
    :meth:`flush` ile diske yansıtır (watchdog'un tespit edebilmesi için).

    Args:
        log_file_path: Yazılacak log dosyasının tam yolu.

    Returns:
        threading.Thread: Başlatılan daemon thread.
    """
    def _write_loop() -> None:
        """Log yazma döngüsü — sonsuza kadar çalışır."""
        logger.info("Log yazma thread'i başlatıldı. Hedef: %s", log_file_path)
        stress_levels = os.getenv('STRESS_TEST_LEVELS', '')
        is_heavy = 'HEAVY' in stress_levels

        while True:
            try:
                log_line: str = generate_log_line()
                with open(log_file_path, 'a', encoding='utf-8') as f:
                    f.write(log_line + '\n')
                    f.flush()  # Watchdog'un tespit edebilmesi için diske yansıt
                logger.debug("Log satırı yazıldı: %s", log_line)
            except Exception as exc:
                logger.error("Log yazma hatası: %s", exc)

            # Stres testi seviyesine gore bekle
            if is_heavy:
                time.sleep(random.uniform(0.05, 0.2))
            else:
                time.sleep(random.uniform(2, 5))

    thread: threading.Thread = threading.Thread(
        target=_write_loop,
        daemon=True,
        name='LogWriterThread',
    )
    thread.start()
    return thread


def setup_observer(
    log_dir: str,
    log_file_path: str,
    queue_file_path: str,
) -> PollingObserver:
    """
    Watchdog Observer kurar ve log dizinini izlemeye başlar.

    - Sadece ``.jsonl`` uzantılı dosyalar izlenir.
    - Dizin değişiklikleri yok sayılır.
    - :class:`LogEventHandler` kullanılarak yeni log satırları
      kuyruk dosyasına (``log_queue.txt``) yönlendirilir.

    Args:
        log_dir: İzlenecek dizin.
        log_file_path: İzlenen log dosyasının tam yolu
            (mevcut dosya boyutunu almak için kullanılır).
        queue_file_path: Kuyruk dosyasının tam yolu.

    Returns:
        Observer: Başlatılmış (henüz ``start()`` çağrılmamış) watchdog observer.
    """
    event_handler: LogEventHandler = LogEventHandler(queue_file_path)

    # ------------------------------------------------------------------
    # Eğer log dosyası zaten varsa, mevcut içeriği tekrar okumamak için
    # dosya sonu pozisyonunu _last_position olarak ayarla.
    # Böylece producer yeniden başlatıldığında eski satırları tekrar
    # kuyruğa eklemez.
    # ------------------------------------------------------------------
    if os.path.exists(log_file_path):
        initial_size: int = os.path.getsize(log_file_path)
        event_handler._last_position = initial_size
        logger.debug(
            "Mevcut log dosyası boyutu: %d bayt — "
            "başlangıç pozisyonu olarak ayarlandı.",
            initial_size,
        )

    observer: PollingObserver = PollingObserver()
    observer.schedule(
        event_handler,
        path=log_dir,
        recursive=False,
    )
    return observer


def main() -> None:
    """
    Ana akış fonksiyonu.

    Sırasıyla:
    1. Ortam değişkenlerini oku ve dizinleri hazırla
    2. Log yazma thread'ini başlat
    3. Watchdog Observer'ı kur ve başlat
    4. ``observer.join()`` ile sonsuza kadar bekle
    5. ``KeyboardInterrupt`` ile graceful shutdown
    """
    logger.info("=" * 60)
    logger.info("Log Producer başlatılıyor...")
    logger.info("=" * 60)

    # ------------------------------------------------------------------
    # 1. Ortam değişkenlerini oku ve dizinleri hazırla
    # ------------------------------------------------------------------
    log_dir, log_file_path, queue_file_path = get_log_paths()
    ensure_directory(log_dir)
    logger.info("Log dosyası  : %s", log_file_path)
    logger.info("Kuyruk dosyası: %s", queue_file_path)

    # ------------------------------------------------------------------
    # 2. Log yazma thread'ini başlat (daemon)
    # ------------------------------------------------------------------
    start_log_writer(log_file_path)

    # ------------------------------------------------------------------
    # 3. Watchdog Observer'ı kur
    # ------------------------------------------------------------------
    observer: PollingObserver = setup_observer(log_dir, log_file_path, queue_file_path)

    # ------------------------------------------------------------------
    # 4. Observer'ı başlat ve sonsuza kadar bekle
    # ------------------------------------------------------------------
    try:
        observer.start()
        logger.info("Watchdog Observer başlatıldı. İzlenen dizin: %s", log_dir)
        observer.join()
    except KeyboardInterrupt:
        # ------------------------------------------------------------------
        # 5. Graceful shutdown
        # ------------------------------------------------------------------
        logger.info("Kapatma sinyali alındı (KeyboardInterrupt).")
        observer.stop()
        logger.info("Observer durduruluyor...")

    observer.join()  # Observer'ın tamamen durmasını bekle
    logger.info("Log Producer kapatıldı.")


if __name__ == "__main__":
    main()
