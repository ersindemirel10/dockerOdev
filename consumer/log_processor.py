import os
import time
import logging
import fcntl
from contextlib import contextmanager
from typing import List

from observer import (
    LogObserver, ConsoleObserver,
    HtmlLogObserver, JsonLogObserver, CsvLogObserver, MetricsObserver,
)
from handlers.base_handler import BaseLogHandler
from handlers.tc_kimlik_handler import TcKimlikHandler
from handlers.kredi_karti_handler import KrediKartiHandler
from handlers.telefon_handler import TelefonHandler
from handlers.eposta_handler import EpostaHandler
from handlers.keyword_tagger_handler import KeywordTaggerHandler
from handlers.role_enricher_handler import RoleEnricherHandler
from handlers.noise_filter_handler import NoiseFilterHandler
from handlers.iban_handler import IbanHandler
from handlers.swift_handler import SwiftHandler

logger = logging.getLogger(__name__)


class LogProcessor:
    """Consumer'in ana islem sinifi.
    
    - Observer Pattern: Subject rolu — observer'lari yonetir ve notify eder.
    - Chain of Responsibility: Handler zincirini kurar ve log'lari zincirden gecirir.
    
    Veri akisi:
        Kuyruk (dosya) -> Handler Zinciri -> Observer'lara Notify -> Cikti
    """

    def __init__(self, log_dir: str, queue_file: str, output_dir: str,
                 noise_filter_enabled: bool = True,
                 noise_filter_dedup_window: int = 60,
                 noise_filter_max_duplicates: int = 5,
                 noise_filter_levels: list[str] | None = None,
                 max_queue_size_bytes: int = 10485760) -> None:
        """LogProcessor baslatilir.

        Args:
            log_dir: Log dosyalarinin bulundugu dizin.
            queue_file: Kuyruk dosyasinin tam yolu.
            output_dir: Islenmis loglarin yazilacagi ana cikti dizini.
            noise_filter_enabled: Gürültü filtresinin aktif olup olmadigi.
            noise_filter_dedup_window: Tekrar kontrolu icin zaman penceresi (saniye).
            noise_filter_max_duplicates: Pencerede izin verilen maksimum tekrar sayisi.
            noise_filter_levels: Filtrelenecek log seviyeleri (örn: ['INFO', 'WARN']).
            max_queue_size_bytes: Kuyruk dosyasi icin maksimum boyut esigi (bayt).
                                  0 degerinde safe rotation devre disi kalir.
        """
        self.log_dir: str = log_dir
        self.queue_file: str = queue_file
        self.output_dir: str = output_dir
        self._observers: List[LogObserver] = []
        self._noise_filter_enabled: bool = noise_filter_enabled
        self._noise_filter_dedup_window: int = noise_filter_dedup_window
        self._noise_filter_max_duplicates: int = noise_filter_max_duplicates
        self._noise_filter_levels: list[str] = noise_filter_levels or []
        self._noise_filter_handler: NoiseFilterHandler | None = None
        self._handler_chain: BaseLogHandler = self._build_handler_chain()
        self._last_position: int = 0
        self._max_queue_size_bytes: int = max_queue_size_bytes

    def _build_handler_chain(self) -> BaseLogHandler:
        """Chain of Responsibility zincirini kurar.

        Zincir sirasi:
            NoiseFilterHandler -> TcKimlikHandler -> KrediKartiHandler ->
            IbanHandler -> SwiftHandler -> TelefonHandler -> EpostaHandler ->
            KeywordTaggerHandler -> RoleEnricherHandler

        Zincir akisi:
            1. Gürültü filtreleme (NoiseFilterHandler) — gürültü ise zincir durur
            2. KVKK veri tipleri maskelenir (TC, KK, IBAN, SWIFT, Telefon, E-posta)
            3. Anahtar kelime bazli etiketleme yapilir (KeywordTaggerHandler)
            4. En son RoleEnricherHandler log seviyesine gore rol isaretcisi ekler

        Returns:
            Zincirin baslangic handler'i (NoiseFilterHandler veya TcKimlikHandler).
        """
        # Handler'lari olustur
        tc_handler = TcKimlikHandler()
        kart_handler = KrediKartiHandler()
        iban_handler = IbanHandler()
        swift_handler = SwiftHandler()
        tel_handler = TelefonHandler()
        eposta_handler = EpostaHandler()
        keyword_handler = KeywordTaggerHandler()
        role_handler = RoleEnricherHandler()

        # Zinciri kur (NoiseFilterHandler olmadan)
        chain_start: BaseLogHandler = tc_handler
        tc_handler.set_next(kart_handler).set_next(iban_handler).set_next(
            swift_handler).set_next(tel_handler).set_next(
            eposta_handler).set_next(keyword_handler).set_next(role_handler)

        # Gürültü filtresi etkinse zincirin basina ekle
        if self._noise_filter_enabled:
            noise_handler = NoiseFilterHandler(
                dedup_window=self._noise_filter_dedup_window,
                max_duplicates=self._noise_filter_max_duplicates,
                filter_levels=self._noise_filter_levels,
            )
            noise_handler.set_next(tc_handler)
            self._noise_filter_handler = noise_handler
            chain_start = noise_handler

        return chain_start

    def attach(self, observer: LogObserver) -> None:
        """Observer ekler.

        Args:
            observer: Eklenecek LogObserver instance'i.
        """
        self._observers.append(observer)

    def detach(self, observer: LogObserver) -> None:
        """Observer cikarir.

        Args:
            observer: Cikarilacak LogObserver instance'i.
        """
        if observer in self._observers:
            self._observers.remove(observer)

    def notify(self, log_line: str) -> None:
        """Tum kayitli observer'lara islenmis log satirini bildirir.

        Args:
            log_line: Maskelenmis log satiri.
        """
        for observer in self._observers:
            observer.update(log_line)

    def process_line(self, log_line: str) -> str:
        """Bir log satirini Handler Chain'inden gecirip maskeler.

        Args:
            log_line: Kuyruktan okunan ham log satiri.

        Returns:
            Handler zincirinden gecmis, maskelenmis log satiri.
        """
        return self._handler_chain.handle(log_line)

    # ------------------------------------------------------------------
    # Safe Rotation (Kuyruk Dosyasi Boyut Kontrolü)
    # ------------------------------------------------------------------

    def _should_rotate(self) -> bool:
        """Eger kuyruk dosyasi boyutu esigi gecmisse rotation tetiklenir.

        Returns:
            ``True``: Safe rotation gerekli. ``False``: Dosya boyutu esik altinda
            (veya rotation devre disi).
        """
        if self._max_queue_size_bytes <= 0:
            return False
        if not os.path.exists(self.queue_file):
            return False
        return os.path.getsize(self.queue_file) >= self._max_queue_size_bytes

    @contextmanager
    def _queue_lock(self):
        """Cross-process flock (EXCLUSIVE) ile kuyruk dosyasini kilitler.

        Producer ve stress test tarafindaki append islemleri de ayni
        flock mekanizmasini kullandigi icin, rotation sirasinda veri
        yarisi (race condition) onlenir.
        """
        lock_fd = os.open(self.queue_file, os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def _read_stable_tail(self) -> str:
        """``_last_position``'dan EOF'a kadar okur, stabil boyuta ulasana kadar bekler.

        Producer surekli append yaptigi icin dosya boyutu surekli buyuyebilir.
        Bu metod, iki ardisik olcumde dosya boyutu sabitlenene kadar bekler
        (max 5 iterasyon). Boylece dondurme sirasinda yeni yazilan veri
        kaybolmaz.

        Returns:
            ``_last_position`` ile EOF arasindaki ham metin. Kismi satir
            (satir sonu ``\\n`` olmadan biten) icerebilir — ``_rotate_queue``
            tarafinda temizlenir.
        """
        with open(self.queue_file, 'r', encoding='utf-8') as f:
            f.seek(self._last_position)
            prev_size = -1
            max_iterations = 5
            while max_iterations > 0:
                current_size = os.fstat(f.fileno()).st_size
                if prev_size == current_size:
                    break
                prev_size = current_size
                max_iterations -= 1
                if max_iterations > 0:
                    time.sleep(0.01)

            f.seek(self._last_position)
            return f.read()

    def _rotate_queue(self, tail_data: str) -> None:
        """Kuyruk dosyasini guvenli sekilde sifirlar.

        Yalnizca ``\\n`` ile biten TAM satirlari dosyada birakir;
        yarim satiri siler (veri butunlugunu korumak icin en yakin
        tam satir sinirinda keser).

        Args:
            tail_data: ``_read_stable_tail()``'den donen, ilk okumadan
                sonra kuyruga eklenmis olan ham kuyruk verisi.
        """
        # Sadece tam satirlari koru (yarim satir varsa sil)
        if tail_data and not tail_data.endswith('\n'):
            idx = tail_data.rfind('\n')
            if idx != -1:
                tail_data = tail_data[:idx + 1]
            else:
                tail_data = ''

        with open(self.queue_file, 'w', encoding='utf-8') as f:
            if tail_data:
                f.write(tail_data)

        self._last_position = len(tail_data.encode('utf-8')) if tail_data else 0

    def read_queue(self) -> List[str]:
        """Kuyruk dosyasindan yeni satirlari okur; esik asilmissa safe rotation yapar.

        Normal akis:
            1. ``_last_position``'dan itibaren yeni satirlari oku
            2. ``_last_position``'i guncelle
            3. Satirlari dondur

        Safe rotation akisi (dosya boyutu esigi asilmissa):
            1-2. Normal akis
            3. flock EXCLUSIVE al
            4. Stabil boyut dongusu ile kuyruk kuyrugunu oku
            5. Dosyayi sifirla
            6. Kuyruk kuyrugunu geri yaz (sadece tam satirlar)
            7. Flock serbest birak
            8. Ilk okuma + kuyruk satirlarini birlestir, dondur
        """
        if not os.path.exists(self.queue_file):
            return []

        # 1. Normal okuma: _last_position'dan itibaren yeni satirlari oku
        with open(self.queue_file, 'r', encoding='utf-8') as f:
            current_size: int = os.fstat(f.fileno()).st_size

            if current_size < self._last_position:
                self._last_position = 0

            if current_size <= self._last_position:
                return []

            f.seek(self._last_position)
            raw_lines: List[str] = f.readlines()
            self._last_position = f.tell()

        lines: List[str] = [line.strip() for line in raw_lines if line.strip()]

        # 2. Safe rotation: esik asildiysa
        if not self._should_rotate():
            return lines

        tail_lines: List[str] = []
        with self._queue_lock():
            tail_data = self._read_stable_tail()
            if tail_data:
                tail_lines = [l.strip() for l in tail_data.split('\n') if l.strip()]
                lines.extend(tail_lines)
            self._rotate_queue(tail_data)

        return lines

    def run(self, poll_interval: float = 1.0) -> None:
        """Ana islem dongusu.
        
        Kuyrugu belirli araliklarla poll eder, yeni satirlari isler
        ve observer'lara bildirir.

        Args:
            poll_interval: Kuyruk kontrol araligi (saniye).
        """
        logger.info("LogProcessor baslatildi. Queue: %s", self.queue_file)
        while True:
            try:
                lines = self.read_queue()
                for line in lines:
                    processed = self.process_line(line)
                    if processed:
                        # Normal islenmis log — observer'lara bildir
                        self.notify(processed)
                    else:
                        # Gürültü filtresine takildi — sadece metrik observer'a bildir
                        self._notify_noise_filtered(line)
                time.sleep(poll_interval)
            except KeyboardInterrupt:
                logger.info("LogProcessor durduruldu.")
                break
            except Exception as e:
                logger.error("Islem hatasi: %s", e)
                time.sleep(poll_interval)

    def _notify_noise_filtered(self, original_line: str) -> None:
        """Gürültü filtresine takilan log satirini sadece ilgili observer'lara bildirir.

        Args:
            original_line: Filtrelenen ham log satiri.
        """
        for observer in self._observers:
            observer.on_noise_filtered(original_line)


def main() -> None:
    """Uygulama giris noktasi.
    
    Ortam degiskenlerinden yapilandirmalari alir, LogProcessor'i
    olusturur, observer'lari ekler ve ana donguyu baslatir.
    """
    LOG_DIR = os.environ.get('LOG_DIR', '/shared/logs')
    QUEUE_FILE = os.environ.get('QUEUE_FILE', '/shared/logs/log_queue.txt')
    OUTPUT_DIR = os.environ.get('OUTPUT_DIR', '/shared/logs/output')

    # Gürültü filtresi konfigürasyonu
    NOISE_FILTER_ENABLED = os.environ.get('NOISE_FILTER_ENABLED', 'true').lower() == 'true'
    NOISE_FILTER_DEDUP_WINDOW = int(os.environ.get('NOISE_FILTER_DEDUP_WINDOW', '60'))
    NOISE_FILTER_MAX_DUPLICATES = int(os.environ.get('NOISE_FILTER_MAX_DUPLICATES', '5'))
    _levels_raw = os.environ.get('NOISE_FILTER_LEVELS', '')
    NOISE_FILTER_LEVELS = [l.strip() for l in _levels_raw.split(',') if l.strip()] if _levels_raw else None

    # Kuyruk safe rotation konfigürasyonu
    MAX_QUEUE_SIZE_BYTES = int(os.environ.get('MAX_QUEUE_SIZE_BYTES', '10485760'))

    # Çıktı dosyası boyut kontrolü
    MAX_OUTPUT_FILE_SIZE_BYTES = int(os.environ.get(
        'MAX_OUTPUT_FILE_SIZE_BYTES', str(50 * 1024 * 1024)
    ))

    # LogProcessor olustur
    processor = LogProcessor(
        LOG_DIR, QUEUE_FILE, OUTPUT_DIR,
        noise_filter_enabled=NOISE_FILTER_ENABLED,
        noise_filter_dedup_window=NOISE_FILTER_DEDUP_WINDOW,
        noise_filter_max_duplicates=NOISE_FILTER_MAX_DUPLICATES,
        noise_filter_levels=NOISE_FILTER_LEVELS,
        max_queue_size_bytes=MAX_QUEUE_SIZE_BYTES,
    )

    # Observer'lari ekle (cikti dosyasi boyut esigi ile)
    processor.attach(ConsoleObserver())
    processor.attach(HtmlLogObserver(OUTPUT_DIR, MAX_OUTPUT_FILE_SIZE_BYTES))
    processor.attach(JsonLogObserver(OUTPUT_DIR, MAX_OUTPUT_FILE_SIZE_BYTES))
    processor.attach(CsvLogObserver(OUTPUT_DIR, MAX_OUTPUT_FILE_SIZE_BYTES))
    processor.attach(MetricsObserver(OUTPUT_DIR, MAX_OUTPUT_FILE_SIZE_BYTES))

    # Ana donguyu baslat
    processor.run()


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    main()
