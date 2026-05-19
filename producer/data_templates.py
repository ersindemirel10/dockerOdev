"""
Log Veri Şablonları (Data Templates)

Bu modül, producer container'ı tarafından kullanılmak üzere:
- Rastgele kişisel veri üreteçleri (TC Kimlik, Kredi Kartı, Telefon, E-posta)
- Log mesaj şablonları (LOG_TEMPLATES)
- Tekil ve toplu log satırı üretme fonksiyonları

İçerir.

NOT: Burada üretilen tüm veriler TAMAMEN UYDURMADIR.
Gerçek kişilere ait hiçbir veri içermez.
KVKK kapsamındaki verilerin maskelenmesi consumer tarafında
Chain of Responsibility handler'ları ile yapılacaktır.
"""

import random
from datetime import datetime
from typing import List


# =============================================================================
# 1. VERİ ÜRETECİ FONKSİYONLAR (Generator Functions)
# =============================================================================


def generate_tc_kimlik() -> str:
    """
    11 haneli, rastgele bir TC Kimlik numarası üretir.

    Turkish Republic Identification Number kuralları:
    - 11 hanelidir.
    - İlk hane 0 olamaz (1-9 arasıdır).
    - Bu fonksiyon yalnızca formatı taklit eder, doğrulama algoritması
      (Luhn benzeri) uygulamaz. Tamamen uydurma veridir.

    Returns:
        str: 11 haneli TC Kimlik numarası (örn. "12345678901")
    """
    # İlk hane 1-9 arası, kalan 10 hane tamamen rastgele
    first_digit = str(random.randint(1, 9))
    other_digits = "".join(str(random.randint(0, 9)) for _ in range(10))
    return first_digit + other_digits


def generate_kredi_karti() -> str:
    """
    16 haneli, rastgele bir kredi kartı numarası üretir.

    Çıktı formatı rastgele olarak tireli (`4532-7891-2345-6789`)
    veya boşluklu (`4532 7891 2345 6789`) olabilir.

    Not: Üretilen numaralar herhangi bir gerçek kart ağına (Visa, Mastercard)
    ait değildir; tamamen rastgele üretilmiş uydurma verilerdir.

    Returns:
        str: 16 haneli kredi kartı numarası (örn. "4532-7891-2345-6789")
    """
    # 16 rastgele hane üret, 4'lü gruplara ayır
    digits = [str(random.randint(0, 9)) for _ in range(16)]
    groups = [
        "".join(digits[0:4]),
        "".join(digits[4:8]),
        "".join(digits[8:12]),
        "".join(digits[12:16]),
    ]

    # Rastgele tire veya boşluk ayracı seç
    separator = random.choice(["-", " "])
    return separator.join(groups)


def generate_telefon() -> str:
    """
    Türkiye formatında rastgele bir cep telefonu numarası üretir.

    Format: 05XX XXX XX XX
    - 05 ile başlar
    3. hane (XX'in ilk hanesi): 3, 4, 5, 6, 7 (Türkiye'deki geçerli operatör kodları)
    - Kalan haneler tamamen rastgele

    Returns:
        str: Telefon numarası (örn. "0532 123 45 67")
    """
    # 05 ile başla
    prefix = "05"
    # 3. hane: operatör kodu (3,4,5,6,7)
    operator = str(random.choice([3, 4, 5, 6, 7]))
    # Kalan 8 hane rastgele (toplam 11 hane)
    remaining = "".join(str(random.randint(0, 9)) for _ in range(8))

    full = prefix + operator + remaining

    # Format: 05XX XXX XX XX
    formatted = (
        f"{full[0:4]} {full[4:7]} {full[7:9]} {full[9:11]}"
    )
    return formatted


def generate_eposta() -> str:
    """
    Rastgele bir e-posta adresi üretir.

    Gerçeğe yakın olması için yaygın Türkçe isim, soyisim
    ve domain havuzundan seçim yapar.

    Returns:
        str: E-posta adresi (örn. "ali.veli@example.com")
    """
    names = [
        "ali", "ayse", "mehmet", "fatma", "mustafa", "zeynep",
        "ahmet", "elif", "can", "ilknur", "emre", "selin",
        "burak", "damla", "tolga", "ece", "onur", "merve",
        "gokhan", "derya", "serkan", "pinar", "kaan", "asli",
    ]

    surnames = [
        "yilmaz", "demir", "celik", "sahin", "yildiz", "ozturk",
        "aydin", "kaya", "arslan", "dogru", "karaca", "acikgoz",
        "ozkan", "kurt", "koc", "sen", "polat", "guven",
    ]

    domains = [
        "gmail.com", "yahoo.com", "outlook.com", "hotmail.com",
        "example.com", "mail.com", "yandex.com", "protonmail.com",
    ]

    name = random.choice(names)
    surname = random.choice(surnames)
    domain = random.choice(domains)

    # Rastgele ayraç seç: nokta, tire veya doğrudan bitişik
    separator = random.choice([".", "-", ""])
    local_part = f"{name}{separator}{surname}"

    return f"{local_part}@{domain}"


# =============================================================================
# 2. LOG MESAJ ŞABLONLARI (Log Message Templates)
# =============================================================================

LOG_TEMPLATES: List[str] = [
    # Bilgi (INFO) seviyesi şablonlar
    "[INFO] Kullanıcı girişi başarılı. TC: {tc}, E-posta: {eposta}",
    "[INFO] Yeni sipariş oluşturuldu. İletişim: {telefon}, {eposta}",
    "[INFO] Profil güncellendi. TC: {tc}, Yeni e-posta: {eposta}",
    "[INFO] Şifre sıfırlama bağlantısı gönderildi: {eposta}",
    "[INFO] Hesap oluşturuldu. TC Kimlik: {tc}, Telefon: {telefon}, E-posta: {eposta}",
    "[INFO] SMS doğrulama kodu gönderildi: {telefon}",
    "[INFO] Fatura kesildi. TC: {tc}, Kart: {kart}",

    # Uyarı (WARN) seviyesi şablonlar
    "[WARN] Ödeme hatası! Kart no: {kart}, Telefon: {telefon}",
    "[WARN] Şüpheli işlem tespit edildi. Kart: {kart}, Kullanıcı TC: {tc}",
    "[WARN] Başarısız giriş denemesi. E-posta: {eposta}, TC: {tc}",

    # Hata (ERROR) seviyesi şablonlar
    "[ERROR] Veritabanı bağlantı hatası. Kullanıcı TC: {tc}",
    "[ERROR] Ödeme gateway timeout. Kart: {kart}, Müşteri: {telefon}",
    "[ERROR] Doğrulama başarısız. TC: {tc} ile e-posta: {eposta} eşleşmiyor",

    # Debug seviyesi şablonlar
    "[DEBUG] Session oluşturuldu. Kullanıcı: {tc}, Kart son 4 hane: {kart}",
    "[DEBUG] API çağrısı yapıldı. Kullanıcı: {tc}",
]


# =============================================================================
# 3. LOG SATIRI ÜRETME FONKSİYONLARI (Log Line Generation)
# =============================================================================


def generate_log_line() -> str:
    """
    Rastgele bir LOG_TEMPLATES şablonu seçer, placeholder'ları
    ilgili veri üreteç fonksiyonlarıyla doldurur ve başına bir
    timestamp ekleyerek tam bir log satırı döndürür.

    Timestamp formatı: [YYYY-AA-GG SS:DD:SS] (UTC)

    Returns:
        str: Zaman damgalı, verilerle doldurulmuş log satırı.

    Example:
        "[2026-05-19 19:41:00] [INFO] Kullanıcı girişi başarılı. TC: 12345678901, E-posta: ali.veli@example.com"
    """
    # Rastgele şablon seç
    template = random.choice(LOG_TEMPLATES)

    # Placeholder'ları doldur
    log_message = template.format(
        tc=generate_tc_kimlik(),
        kart=generate_kredi_karti(),
        telefon=generate_telefon(),
        eposta=generate_eposta(),
    )

    # Zaman damgası ekle
    timestamp = datetime.now().strftime("[%Y-%m-%d %H:%M:%S]")
    return f"{timestamp} {log_message}"


def generate_log_batch(count: int = 5) -> List[str]:
    """
    Belirtilen adette rastgele log satırı üretir ve liste olarak döndürür.

    Args:
        count: Üretilecek log satırı sayısı (varsayılan: 5).

    Returns:
        List[str]: Üretilen log satırlarının listesi.
    """
    return [generate_log_line() for _ in range(count)]


# =============================================================================
# 4. TEST / ÖRNEK KULLANIM
# =============================================================================

if __name__ == "__main__":
    print("=== Üretilen Log Satırları (3 adet) ===\n")
    for i, line in enumerate(generate_log_batch(3), start=1):
        print(f"{i}. {line}")
    print("\n=== Tamamlandı ===")
