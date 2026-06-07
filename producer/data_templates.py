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


def generate_iban() -> str:
    """
    Türkiye formatında rastgele bir IBAN numarası üretir.

    Format: TRXX XXXX XXXX XXXX XXXX XXXX XX (26 karakter)
    - 'TR' ülke kodu ile başlar.
    - 2 haneli kontrol kodu.
    - 5 haneli banka kodu.
    - 1 haneli rezerv.
    - 16 haneli hesap numarası.

    NOT: Tamamen uydurma verilerdir, gerçek IBAN değildir.

    Returns:
        str: IBAN numarası (örn. "TR33 0006 1005 1978 6457 8413 26")
    """
    check = str(random.randint(10, 99))
    bank_codes = ['00061', '00064', '00062', '00046', '00010', '00015', '00099']
    bank = random.choice(bank_codes)
    reserve = str(random.randint(0, 9))
    account = ''.join(str(random.randint(0, 9)) for _ in range(16))
    raw = f"TR{check}{bank}{reserve}{account}"
    # 4'lu gruplara ayır
    formatted = ' '.join(raw[i:i+4] for i in range(0, len(raw), 4))
    return formatted


def generate_swift() -> str:
    """
    Rastgele bir SWIFT/BIC kodu üretir.

    Türkiye'deki büyük bankaların SWIFT kodlarından rastgele seçer.
    NOT: Tamamen örnek amaçlıdır.

    Returns:
        str: SWIFT kodu (örn. "AKBKTRIS")
    """
    swift_codes = [
        'AKBKTRIS',   # Akbank
        'ISBKTRIS',   # İş Bankası
        'GARBTRIS',   # Garanti BBVA
        'YAPITRIS',   # Yapı Kredi
        'QNBKTRIS',   # QNB Finansbank
        'TCZBTRIS',   # Ziraat Bankası
        'TVBATRIS',   # Vakıfbank
        'HABORTR1',   # Halkbank
    ]
    return random.choice(swift_codes)


def generate_miktar() -> str:
    """
    Rastgele bir para transferi miktarı üretir.

    Miktar 50.00 ile 100000.00 TL arasında rastgele seçilir.

    Returns:
        str: Para miktarı (örn. "12,450.75")
    """
    amount = random.uniform(50, 100000)
    return f"{amount:,.2f}"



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

    # Finansal (Transaction) log şablonları
    "[INFO] Para transferi gerçekleştirildi. Kaynak IBAN: {iban}, Hedef SWIFT: {swift}, Miktar: {miktar} TL, İşlem yapan TC: {tc}",
    "[INFO] EFT işlemi başarılı. Gönderen IBAN: {iban}, Alıcı SWIFT: {swift}, Tutar: {miktar} TL",
    "[WARN] Yüksek tutarlı transfer tespit edildi. IBAN: {iban}, Miktar: {miktar} TL, Kullanıcı telefon: {telefon}",

    # Hata (Error) log şablonları — 404 ve geçersiz ID
    "[ERROR] 404 ERROR - Sayfa bulunamadı. İstek yapan kullanıcı TC: {tc}, E-posta: {eposta}",
    "[ERROR] Geçersiz ID ile işlem denemesi. Kullanıcı e-posta: {eposta}, Telefon: {telefon}",

    # Erişim (Access) log şablonları
    "[INFO] Erişim sağlandı. Kullanıcı TC: {tc}, IP: 192.168.1.{ip}",
    "[WARN] Yetkisiz erişim denemesi. Kullanıcı e-posta: {eposta}, IP: 10.0.0.{ip}",
    "[ERROR] Erişim engellendi. Geçersiz token. Kullanıcı telefon: {telefon}",
]

# Gürültü log şablonları — noise filter tarafından yakalanması beklenen Docker/sistem logları
# Bu loglar KVKK verisi içermez; NoiseFilterHandler'ın pattern katmanı tarafından filtrelenir
NOISE_TEMPLATES: List[str] = [
    "[INFO] Docker healthcheck: container log_producer is healthy (status=200)",
    "[INFO] Docker healthcheck: container log_consumer is healthy (status=200)",
    "[INFO] Heartbeat ping from orchestrator — received at {ip}",
    "[WARN] Container healthcheck timeout — retrying ping in 5s",
    "[INFO] Network connect established: bridge log_network → container {ip}",
    "[WARN] Network disconnect detected on bridge log_network — reconnecting",
    "[INFO] Volume mount successful: /shared/logs attached to container",
    "[INFO] Container started — image pulled successfully, ready for requests",
]


# =============================================================================
# 3. LOG SATIRI ÜRETME FONKSİYONLARI (Log Line Generation)
# =============================================================================


def generate_log_line() -> str:
    """
    Rastgele bir LOG_TEMPLATES veya NOISE_TEMPLATES şablonu seçer,
    placeholder'ları ilgili veri üreteç fonksiyonlarıyla doldurur
    ve başına bir timestamp ekleyerek tam bir log satırı döndürür.

    ~%20 olasılıkla gürültü (noise) log şablonu seçilir.
    Bu loglar NoiseFilterHandler tarafından filtrelenir.

    Timestamp formatı: [YYYY-AA-GG SS:DD:SS] (UTC)

    Returns:
        str: Zaman damgalı, verilerle doldurulmuş log satırı.
    """
    if random.random() < 0.35:
        template = random.choice(NOISE_TEMPLATES)
        log_message = template.format(ip=random.randint(1, 254))
    else:
        template = random.choice(LOG_TEMPLATES)
        log_message = template.format(
            tc=generate_tc_kimlik(),
            kart=generate_kredi_karti(),
            telefon=generate_telefon(),
            eposta=generate_eposta(),
            iban=generate_iban(),
            swift=generate_swift(),
            miktar=generate_miktar(),
            ip=random.randint(1, 254),
        )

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
