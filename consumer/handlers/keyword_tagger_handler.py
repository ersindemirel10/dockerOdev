"""
Anahtar Kelime Etiketleme Handler'ı (Keyword Tagger Handler)

Bu modül, Chain of Responsibility zincirinde KVKK maskeleme handler'larından sonra,
RoleEnricherHandler'dan önce çalışan :class:`KeywordTaggerHandler` sınıfını içerir.

Sorumluluk:
    Log içeriğindeki belirli Türkçe/İngilizce anahtar kelimelere göre
    otomatik kategori etiketi ekler. LLM kullanılmaz, basit string
    eşleştirme ile çalışır.

Etiket Kategorileri:
    - AUTH   : Kimlik doğrulama (giriş, login, şifre, doğrulama, oturum)
    - FINANS : Finansal işlemler (ödeme, fatura, sipariş, transfer, kart)
    - HATA   : Hata durumları (hata, error, başarısız, timeout)
    - UYARI  : Uyarılar (warning, şüpheli, uyarı, alert)
    - SISTEM : Sistem olayları (sistem, session, profil, hesap, api)
    - GONDERICI : Gönderici bilgileri (gönderici id, sender id, gönderen)
    - TRANSACTION : İşlem kayıtları (transaction no, işlem no, txn_id)
    - KRITIK : Kritik durumlar (kritik hata, critical, sistem çökmesi, veri kaybı)
    - MESAJ : Mesaj/bildirim olayları (mesaj, message, bildirim, notification)

Etiket Formatı:
    [TAGS:AUTH] veya [TAGS:FINANS,HATA] (birden fazla etiket varsa)
"""

from .base_handler import BaseLogHandler


class KeywordTaggerHandler(BaseLogHandler):
    """Anahtar kelime bazlı etiketleme handler'ı.

    Log içeriğindeki belirli anahtar kelimelere göre otomatik etiketleme yapar.
    Chain of Responsibility zincirinde KVKK maskeleme handler'larından sonra,
    RoleEnricherHandler'dan önce yer alır.

    Etiketler ``[TAGS:ETIKET1,ETIKET2]`` formatında log satırının sonuna eklenir.
    Hiçbir etiket eşleşmezse log satırı değişmeden zincire iletilir.

    Attributes:
        KEYWORD_TAGS (dict): Etiket adı -> anahtar kelime listesi eşleştirmeleri.
    """

    # Anahtar kelime -> etiket eşleştirmeleri
    # Case-insensitive tarama yapılır (Türkçe karakter desteği dahil)
    KEYWORD_TAGS: dict = {
        'AUTH': [
            'giriş', 'login', 'auth', 'şifre', 'doğrulama', 'oturum',
            'parola', 'logout', 'yetki',
        ],
        'FINANS': [
            'transfer', 'ödeme', 'payment', 'fatura', 'sipariş',
            'kart', 'bakiye', 'hesap hareket', 'para',
            'iban', 'swift', 'eft', 'havale', 'miktar',
        ],
        'HATA': [
            'hata', 'error', '404', 'geçersiz', 'başarısız', 'timeout',
            'bağlantı hatası', 'exception', 'fail',
        ],
        'UYARI': [
            'warning', 'şüpheli', 'uyarı', 'alert', 'dikkat', 'ihlal',
        ],
        'SISTEM': [
            'sistem', 'system', 'session', 'profil', 'hesap', 'api',
            'başlat', 'start', 'yeniden başlat', 'restart', 'güncelle',
            'yapılandır',
        ],
        'GONDERICI': [
            'gönderici id', 'gönderici', 'sender id', 'sender',
            'gönderen',
        ],
        'TRANSACTION': [
            'transaction no', 'transaction', 'işlem no', 'txn_id',
            'txn', 'işlem numarası',
        ],
        'KRITIK': [
            'kritik hata', 'kritik', 'critical', 'sistem çökmesi',
            'veri kaybı', 'data loss', 'acil',
        ],
        'MESAJ': [
            'mesaj', 'message', 'bildirim', 'notification',
            'sms', 'e-posta gönderildi',
        ],
    }

    def __init__(self) -> None:
        """KeywordTaggerHandler başlatılır."""
        super().__init__()

    def _find_tags(self, log_line: str) -> list:
        """Log satırındaki anahtar kelimeleri tarar ve eşleşen etiketleri döndürür.

        Case-insensitive arama yapar. Her kategoriden en fazla bir etiket
        eklenir (kategori başına ilk eşleşen anahtar kelimede durur).

        Args:
            log_line: Taranacak log satırı.

        Returns:
            Eşleşen etiket adları listesi (örn. ``['AUTH', 'FINANS']``).
            Hiçbir eşleşme yoksa boş liste döner.
        """
        tags: list = []
        lower_line = log_line.lower()
        for tag, keywords in self.KEYWORD_TAGS.items():
            for keyword in keywords:
                if keyword.lower() in lower_line:
                    tags.append(tag)
                    break  # Bu kategoriden bir etiket eşleşti, sonraki kategoriye geç
        return tags

    def handle(self, log_line: str) -> str:
        """Log satırını anahtar kelimelere göre etiketler ve zincire iletir.

        İşlem adımları:
        1. Log satırını case-insensitive olarak tüm anahtar kelimelere karşı tara
        2. Eşleşen etiketleri virgülle birleştirerek ``[TAGS:ETIKET1,ETIKET2]`` formatında ekle
        3. Hiçbir eşleşme yoksa satırı değiştirmeden zincire ilet

        Args:
            log_line: Bir önceki handler'dan gelen maskelenmiş log satırı.

        Returns:
            Etiketler eklenmiş veya hiçbir değişiklik yapılmamış log satırı.

        Örnek:
            Girdi::
                "[2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı."

            Çıktı::
                "[2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı. [TAGS:AUTH]"
        """
        # 1. Anahtar kelime taraması yap
        tags = self._find_tags(log_line)

        # 2. Etiketleri ekle (varsa)
        if tags:
            tag_str = ','.join(tags)
            log_line = f"{log_line} [TAGS:{tag_str}]"

        # 3. Zincirdeki sonraki handler'a ilet
        return self._handle_next(log_line)
