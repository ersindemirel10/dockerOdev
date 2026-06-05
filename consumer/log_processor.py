import os
import time
import logging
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
                 noise_filter_levels: list[str] | None = None) -> None:
        """LogProcessor baslatilir.

        Args:
            log_dir: Log dosyalarinin bulundugu dizin.
            queue_file: Kuyruk dosyasinin tam yolu.
            output_dir: Islenmis loglarin yazilacagi ana cikti dizini.
            noise_filter_enabled: Gürültü filtresinin aktif olup olmadigi.
            noise_filter_dedup_window: Tekrar kontrolu icin zaman penceresi (saniye).
            noise_filter_max_duplicates: Pencerede izin verilen maksimum tekrar sayisi.
            noise_filter_levels: Filtrelenecek log seviyeleri (örn: ['INFO', 'WARN']).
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

    def _build_handler_chain(self) -> BaseLogHandler:
        """Chain of Responsibility zincirini kurar.

        Zincir sirasi:
            NoiseFilterHandler -> TcKimlikHandler -> KrediKartiHandler ->
            TelefonHandler -> EpostaHandler -> KeywordTaggerHandler ->
            RoleEnricherHandler

        Zincir akisi:
            1. Gürültü filtreleme (NoiseFilterHandler) — gürültü ise zincir durur
            2. KVKK veri tipleri maskelenir (TC, KK, Telefon, E-posta)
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

    def read_queue(self) -> List[str]:
        """Kuyruk dosyasindan yeni satirlari okur.
        
        Data loss (veri kaybi) onlemek amaciyla dosya truncate edilmez, 
        sadece son okunan pozisyon (_last_position) guncellenir.
        """
        if not os.path.exists(self.queue_file):
            return []

        with open(self.queue_file, 'r', encoding='utf-8') as f:
            # Dosya sonundaki guncel boyutu oku
            current_size: int = os.fstat(f.fileno()).st_size

            # Eger dosya disaridan (orn. stres testi) kucultulmusse/silinmisse, pozisyonu sifirla
            if current_size < self._last_position:
                self._last_position = 0

            if current_size <= self._last_position:
                return []

            # Kalan kismi oku
            f.seek(self._last_position)
            lines: List[str] = f.readlines()

            # Okuma pozisyonunu guncelle (truncate etme)
            self._last_position = f.tell()

        return [line.strip() for line in lines if line.strip()]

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

    # LogProcessor olustur
    processor = LogProcessor(
        LOG_DIR, QUEUE_FILE, OUTPUT_DIR,
        noise_filter_enabled=NOISE_FILTER_ENABLED,
        noise_filter_dedup_window=NOISE_FILTER_DEDUP_WINDOW,
        noise_filter_max_duplicates=NOISE_FILTER_MAX_DUPLICATES,
        noise_filter_levels=NOISE_FILTER_LEVELS,
    )

    # Observer'lari ekle
    processor.attach(ConsoleObserver())
    processor.attach(HtmlLogObserver(OUTPUT_DIR))
    processor.attach(JsonLogObserver(OUTPUT_DIR))
    processor.attach(CsvLogObserver(OUTPUT_DIR))
    processor.attach(MetricsObserver(OUTPUT_DIR))

    # Ana donguyu baslat
    processor.run()


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    main()
