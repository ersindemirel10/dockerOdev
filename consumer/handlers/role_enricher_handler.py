"""
Rol Bazlı Zenginleştirme Handler'ı (Role Enricher Handler)

Bu modül, Chain of Responsibility zincirinin son halkası olarak çalışan
:class:`RoleEnricherHandler` sınıfını içerir.

Sorumluluk:
    Maskelenmiş log satırına, log seviyesine göre rol işaretçileri ekler.
    Observer'lar bu işaretçilere göre filtreleme yaparak yalnızca kendi
    rollerine ait logları çıktıya yazarlar.

Rol Atama Mantığı:
    - [DEBUG] → SYS_YON (Sistem Yönetimi) → {~ log_satırı ~} → HTML (sys_admin)
    - [INFO]  → DEV (Geliştirici)         → { log_satırı }   → JSON (dev)
    - [WARN]  → GUV (Güvenlik)            → < log_satırı >   → CSV (guvenlik)
    - [ERROR] → GUV (Güvenlik)            → < log_satırı >   → CSV (guvenlik)

Not: Ödev şartnamesine göre:
    - Güvenlik (GUV): <...>
    - Geliştirici (DEV): {...}
    - Sistem Yöneticisi (SYS_YON): {~...~}
"""

from .base_handler import BaseLogHandler


class RoleEnricherHandler(BaseLogHandler):
    """
    Rol Bazlı Zenginleştirme Handler'ı.

    Chain of Responsibility zincirinin **son halkasıdır**.
    Kendisinden önceki handler'lar (TcKimlik, KrediKarti, Telefon, Eposta)
    tarafından maskelenmiş log satırını alır, seviyesine göre bir rol belirler
    ve rol işaretçileri ekleyerek zincire iletir.

    Observer katmanı, bu işaretçileri kullanarak logları role göre filtreler:
        - HtmlLogObserver  → yalnızca SYS_YON (`{~`) içeren logları işler
        - JsonLogObserver  → yalnızca DEV (`{ `) içeren logları işler
        - CsvLogObserver   → yalnızca GUV (`<`) içeren logları işler

    Attributes:
        ROLE_MARKERS (dict): Rol adı → (prefix, suffix) eşleştirmesi.
    """

    # Rol işaretçi tanımları
    # Her rol için bir (prefix, suffix) çifti
    ROLE_MARKERS: dict = {
        'SYS_YON': ('{~', '~}'),    # Sistem Yönetimi → HTML
        'DEV':     ('{', '}'),      # Geliştirici     → JSON
        'GUV':     ('<', '>'),      # Güvenlik        → CSV
    }

    def __init__(self) -> None:
        """RoleEnricherHandler başlatılır."""
        super().__init__()

    def _determine_role(self, log_line: str) -> str:
        """Log seviyesine göre rol belirler.

        Args:
            log_line: Maskelenmiş log satırı.

        Returns:
            Rol adı: ``'SYS_YON'``, ``'DEV'`` veya ``'GUV'``.
            Tanınamayan seviyeler varsayılan olarak ``'DEV'`` kabul edilir.
        """
        if '[DEBUG]' in log_line:
            return 'SYS_YON'
        elif '[INFO]' in log_line:
            return 'DEV'
        elif '[WARN]' in log_line or '[ERROR]' in log_line:
            return 'GUV'
        return 'DEV'  # Bilinmeyen seviyeler varsayılan olarak DEV

    def _get_role_marker(self, role: str) -> tuple[str, str]:
        """Role göre işaretçi çiftini döndürür.

        Args:
            role: Rol adı (``'SYS_YON'``, ``'DEV'``, ``'GUV'``).

        Returns:
            (prefix, suffix) işaretçi çifti.
            Bilinmeyen rol için varsayılan ``('{', '}')`` döner.
        """
        return self.ROLE_MARKERS.get(role, ('{', '}'))

    def handle(self, log_line: str) -> str:
        """Log satırına rol bazlı işaretçi ekler ve zincire iletir.

        İşlem adımları:
        1. Log seviyesini belirle (``[DEBUG]``, ``[INFO]``, ``[WARN]``, ``[ERROR]``)
        2. Seviyeye göre rol ata (SYS_YON, DEV, GUV)
        3. Rol işaretçilerini log satırının başına ve sonuna ekle
        4. Zincirdeki sonraki handler'a ilet (veya zincir sonuysa olduğu gibi döndür)

        Args:
            log_line: Bir önceki handler'dan gelen maskelenmiş log satırı.

        Returns:
            Rol işaretçileri eklenmiş, zenginleştirilmiş log satırı.

        Örnek:
            Girdi::
                "[2026-05-19 21:30:12] [DEBUG] Session oluşturuldu."

            Çıktı::
                "{[~] [2026-05-19 21:30:12] [DEBUG] Session oluşturuldu. [~]}"
        """
        # 1. Log seviyesine göre rol belirle
        role = self._determine_role(log_line)

        # 2. Role ait işaretçileri al
        prefix, suffix = self._get_role_marker(role)

        # 3. Rol işaretçilerini log satırının başına ve sonuna ekle
        #    Format: "{prefix} {orijinal_log} {suffix}"
        enriched = f"{prefix} {log_line} {suffix}"

        # 4. Zincirdeki sonraki handler'a ilet (veya zincir sonuysa döndür)
        return self._handle_next(enriched)
