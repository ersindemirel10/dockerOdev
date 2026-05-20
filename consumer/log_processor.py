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

logger = logging.getLogger(__name__)


class LogProcessor:
    """Consumer'in ana islem sinifi.
    
    - Observer Pattern: Subject rolu — observer'lari yonetir ve notify eder.
    - Chain of Responsibility: Handler zincirini kurar ve log'lari zincirden gecirir.
    
    Veri akisi:
        Kuyruk (dosya) -> Handler Zinciri -> Observer'lara Notify -> Cikti
    """

    def __init__(self, log_dir: str, queue_file: str, output_dir: str) -> None:
        """LogProcessor baslatilir.

        Args:
            log_dir: Log dosyalarinin bulundugu dizin.
            queue_file: Kuyruk dosyasinin tam yolu.
            output_dir: Islenmis loglarin yazilacagi ana cikti dizini.
        """
        self.log_dir: str = log_dir
        self.queue_file: str = queue_file
        self.output_dir: str = output_dir
        self._observers: List[LogObserver] = []
        self._handler_chain: BaseLogHandler = self._build_handler_chain()
        self._last_position: int = 0

    def _build_handler_chain(self) -> BaseLogHandler:
        """Chain of Responsibility zincirini kurar.

        Zincir sirasi:
            TcKimlikHandler -> KrediKartiHandler -> TelefonHandler -> EpostaHandler
            -> KeywordTaggerHandler -> RoleEnricherHandler

        Zincir akisi:
            1. KVKK veri tipleri maskelenir (TC, KK, Telefon, E-posta)
            2. Anahtar kelime bazli etiketleme yapilir (KeywordTaggerHandler)
            3. En son RoleEnricherHandler log seviyesine gore rol isaretcisi ekler

        Returns:
            Zincirin baslangic handler'i (TcKimlikHandler).
        """
        tc_handler = TcKimlikHandler()
        kart_handler = KrediKartiHandler()
        tel_handler = TelefonHandler()
        eposta_handler = EpostaHandler()
        keyword_handler = KeywordTaggerHandler()
        role_handler = RoleEnricherHandler()

        tc_handler.set_next(kart_handler).set_next(tel_handler).set_next(
            eposta_handler).set_next(keyword_handler).set_next(role_handler)
        return tc_handler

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
        """Kuyruk dosyasindan yeni satirlari okur ve dosyayi temizler.

        Okunan satirlar islendikten sonra dosya sifirlanir (truncate).
        Producer sadece append modunda yazdigi icin truncate guvenlidir;
        O_APPEND ile acilan dosyaya yazilan veri her zaman dosya sonuna
        eklenir, truncate sonrasi da dogru konuma yazilir.

        Returns:
            Okunan yeni log satirlari listesi.
        """
        if not os.path.exists(self.queue_file):
            return []

        with open(self.queue_file, 'r+', encoding='utf-8') as f:
            # Dosya sonundaki guncel boyutu oku
            current_size: int = os.fstat(f.fileno()).st_size

            if current_size <= self._last_position:
                return []

            # Kalan kismi oku
            f.seek(self._last_position)
            lines: List[str] = f.readlines()

            # Kuyrugu temizle — okunan satirlar islendi.
            f.seek(0)
            f.truncate(0)
            self._last_position = 0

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
                    self.notify(processed)
                time.sleep(poll_interval)
            except KeyboardInterrupt:
                logger.info("LogProcessor durduruldu.")
                break
            except Exception as e:
                logger.error("Islem hatasi: %s", e)
                time.sleep(poll_interval)


def main() -> None:
    """Uygulama giris noktasi.
    
    Ortam degiskenlerinden yapilandirmalari alir, LogProcessor'i
    olusturur, observer'lari ekler ve ana donguyu baslatir.
    """
    LOG_DIR = os.environ.get('LOG_DIR', '/shared/logs')
    QUEUE_FILE = os.environ.get('QUEUE_FILE', '/shared/logs/log_queue.txt')
    OUTPUT_DIR = os.environ.get('OUTPUT_DIR', '/shared/logs/output')

    # LogProcessor olustur
    processor = LogProcessor(LOG_DIR, QUEUE_FILE, OUTPUT_DIR)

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
