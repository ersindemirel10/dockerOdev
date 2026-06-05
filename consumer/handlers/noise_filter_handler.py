# consumer/handlers/noise_filter_handler.py (YENİ)

import time
import re
from .base_handler import BaseLogHandler


class NoiseFilterHandler(BaseLogHandler):
    """Gürültü filtreleme handler'ı - Chain of Responsibility zincirinin İLK halkası."""

    # Desen bazlı filtreleme için anahtar kelime listesi (case-insensitive)
    # Varsayılan: boş liste. İhtiyaca göre genişletilebilir.
    NOISE_PATTERNS: list[str] = [
        # Docker ve sistem seviyesi gürültü desenleri
        'healthcheck', 'health check', 'ping', 'heartbeat',
        'container started', 'container stopped',
        'pulling image', 'image pulled',
        'network connect', 'network disconnect',
        'volume mount', 'attaching to',
    ]

    def __init__(self,
                 dedup_window: int = 60,
                 max_duplicates: int = 5,
                 filter_levels: list[str] | None = None) -> None:
        """
        Args:
            dedup_window: Aynı mesajın tekrar sayılmayacağı zaman penceresi (saniye).
            max_duplicates: Pencere içinde izin verilen maksimum tekrar sayısı.
                            Aşılırsa sonraki tekrarlar gürültü sayılır.
            filter_levels: Filtrelenecek log seviyeleri listesi.
                           Örn: ['INFO', 'WARN', 'DEBUG']
        """
        super().__init__()
        self._dedup_window: int = dedup_window
        self._max_duplicates: int = max_duplicates
        self._filter_levels: list[str] = filter_levels or []
        # Dedup takip: {normalize_mesaj: (tekrar_sayısı, son_görülme_zamanı)}
        self._seen_messages: dict[str, tuple[int, float]] = {}
        self._filtered_count: int = 0
        self._total_processed: int = 0  # Toplam işlenen log sayısı (metrik için)

    # --- Normalizasyon ---

    @staticmethod
    def _normalize_message(log_line: str) -> str:
        """Timestamp prefix'ini kaldırarak mesaj gövdesini normalize eder.

        Girdi:  "[2026-05-19 21:30:00] [INFO] Kullanıcı girişi başarılı..."
        Çıktı:  "[INFO] Kullanıcı girişi başarılı..."
        """
        return re.sub(r'^\[[\d\- :]+\]\s*', '', log_line).strip()

    # --- Strateji Metodları ---

    def _is_noise_by_pattern(self, log_line: str) -> bool:
        """Desen bazlı gürültü kontrolü. Case-insensitive substring eşleşmesi."""
        if not self.NOISE_PATTERNS:
            return False
        lower = log_line.lower()
        return any(pattern.lower() in lower for pattern in self.NOISE_PATTERNS)

    def _is_noise_by_level(self, log_line: str) -> bool:
        """Seviye bazlı gürültü kontrolü — filter_levels listesindeki seviyeleri filtreler.
        
        Ödev gereksinimi: INFO, WARNING gibi önemsiz loglar filtrelenir.
        """
        if not self._filter_levels:
            return False
        for level in self._filter_levels:
            if f'[{level}]' in log_line:
                return True
        return False

    def _is_noise_by_dedup(self, log_line: str) -> bool:
        """Tekrarlayan mesaj bastırma.

        Aynı normalize mesaj, _dedup_window saniye içinde _max_duplicates
        defadan fazla görülürse, sonraki tekrarlar gürültü sayılır.

        Returns:
            True: mesaj gürültü (bastırılacak)
            False: mesaj geçerli (zincire iletilecek)
        """
        key = self._normalize_message(log_line)
        now = time.time()

        if key in self._seen_messages:
            count, last_time = self._seen_messages[key]
            if now - last_time < self._dedup_window:
                if count >= self._max_duplicates:
                    # Pencere içinde maksimum tekrar aşıldı → gürültü
                    return True
                # Pencere içinde, henüz limit aşılmadı → sayacı artır
                self._seen_messages[key] = (count + 1, now)
            else:
                # Pencere dışına çıkıldı → sayacı sıfırla
                self._seen_messages[key] = (1, now)
        else:
            self._seen_messages[key] = (1, now)

        # Periyodik önbellek temizliği (her 100 mesajda bir)
        self._total_processed += 1
        if self._total_processed % 100 == 0:
            self._cleanup_cache()

        return False

    def _cleanup_cache(self) -> None:
        """Süresi geçmiş (_dedup_window * 2) önbellek girişlerini temizler."""
        now = time.time()
        threshold = self._dedup_window * 2
        expired = [
            key for key, (_, ts) in self._seen_messages.items()
            if now - ts > threshold
        ]
        for key in expired:
            del self._seen_messages[key]

    # --- Ana Karar Metodu ---

    def _is_noise(self, log_line: str) -> bool:
        """Tüm gürültü stratejilerini sırayla uygular.
        İlk eşleşen stratejide True döner (short-circuit).
        """
        if self._is_noise_by_pattern(log_line):
            return True
        if self._is_noise_by_level(log_line):
            return True
        if self._is_noise_by_dedup(log_line):
            return True
        return False

    # --- Chain of Responsibility Arayüzü ---

    def handle(self, log_line: str) -> str:
        """Log satırını gürültü kontrolünden geçirir.

        Gürültü ise boş string ("") döndürür — zincir DEVAM ETMEZ.
        Gürültü değilse _handle_next() ile sonraki handler'a iletir.

        Args:
            log_line: İşlenecek ham log satırı.

        Returns:
            Boş string (gürültü) veya zincirdeki sonraki handler'ın çıktısı.
        """
        if self._is_noise(log_line):
            self._filtered_count += 1
            return ""  # Gürültü — zinciri kısa devre yap
        return self._handle_next(log_line)

    # --- Metrik / İstatistik ---

    @property
    def filtered_count(self) -> int:
        """Bu handler tarafından filtrelenen toplam log sayısı."""
        return self._filtered_count
