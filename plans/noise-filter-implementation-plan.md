# Gürültü Filtresi (Noise Filter) — Detaylı İmplementasyon Planı

## 0. Özellik Özeti

**Amaç:** Gereksiz/aşırı sıklıkta tekrar eden (noise) log satırlarının handler zincirine girmeden filtrelenmesi; böylece işlem kaynaklarından tasarruf edilmesi, çıktı dosyalarının şişmesinin önlenmesi ve yalnızca anlamlı logların observer'lara iletilmesi.

**Mevcut Durum:** [`README.md`](../README.md) satır 915'te "Henüz İmplemente Edilmemiş Özellikler" tablosunda `| **Gürültü Filtresi (Noise Filter)** | Gereksiz/siklet log satırlarının filtrelenmesi | Gelecek sürüm |` olarak listelenmiştir.

**Hedef Durum:** Chain of Responsibility zincirinin **ilk halkası** olarak `NoiseFilterHandler` eklenecek; desen bazlı, seviye bazlı ve tekrarlayan mesaj bastırma (deduplication) stratejileriyle gürültü loglar filtrelenecek; `MetricsObserver` filtrelenen log sayısını takip edecek; tüm konfigürasyon ortam değişkenleriyle yönetilecek.

---

## 1. Mimari Entegrasyon Noktası

### 1.1 Mevcut Handler Zinciri (KeywordTaggerHandler dahil)

```
TcKimlikHandler → KrediKartiHandler → TelefonHandler → EpostaHandler → KeywordTaggerHandler → RoleEnricherHandler
```

### 1.2 Yeni Handler Zinciri

```
NoiseFilterHandler → TcKimlikHandler → KrediKartiHandler → TelefonHandler → EpostaHandler → KeywordTaggerHandler → RoleEnricherHandler
```

**Gerekçe:**
- `NoiseFilterHandler`, zincirin **en başında** yer alır. Gürültü olarak değerlendirilen log satırları hiçbir KVKK maskeleme, etiketleme veya rol zenginleştirme işlemine tabi tutulmadan zincirden çıkarılır. Bu sayede CPU ve I/O kaynakları korunur.
- Gürültü filtresi `handle()` metodundan boş string (`""`) döndürdüğünde `_handle_next()` çağrılmaz — zincir kısa devre yapar. `LogProcessor.process_line()` boş string döndüğünü tespit edip `notify()` çağrısını atlar.
- KVKK hassas verileri filtrelenmeden ÖNCE görülür; bu nedenle `NoiseFilterHandler` **kesinlikle** filtrelenen log satırlarını loglamaz, depolamaz veya herhangi bir observer'a iletmez. Yalnızca sayacını artırır.

### 1.3 Filtreleme Stratejileri (4 Katmanlı)

| # | Strateji | Açıklama | Konfigürasyon |
|---|----------|----------|---------------|
| 1 | **Desen Bazlı** | Belirli anahtar kelime/regex pattern'lerine uyan logları filtreler | `NOISE_PATTERNS` sınıf değişkeni (varsayılan: boş liste, genişletilebilir) |
| 2 | **Seviye Bazlı** | `[DEBUG]` seviyesindeki tüm logları toptan filtreler | `NOISE_FILTER_FILTER_DEBUG` ortam değişkeni (`true`/`false`, varsayılan: `false`) |
| 3 | **Tekrarlayan Mesaj Bastırma (Deduplication)** | Aynı mesaj gövdesi (timestamp hariç) belirli bir zaman penceresi içinde tekrar ederse bastırır | `NOISE_FILTER_DEDUP_WINDOW` (saniye, varsayılan: `60`), `NOISE_FILTER_MAX_DUPLICATES` (izin verilen tekrar, varsayılan: `5`) |
| 4 | **Hız Sınırlama (Rate Limiting)** | Belirli bir desenin birim zamanda maksimum N kez geçmesine izin verir | (İlk sürümde opsiyonel, `max_duplicates` ile birleşik) |

### 1.4 Veri Akışı Örneği

```
Girdi (ham):  [2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı. TC: 12345678901
↓ NoiseFilterHandler
  → _normalize_message(): "[INFO] Kullanıcı girişi başarılı. TC: 12345678901"
  → _is_noise_by_pattern(): false
  → _is_noise_by_level(): false (INFO, DEBUG değil)
  → _is_noise_by_dedup(): false (ilk görülme)
  → Gürültü değil, zincire devam
↓ TcKimlikHandler
Maske-1:      [2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı. TC: [TC_KIMLIK_MASKED]
↓ ... (zincir devam eder)
↓ RoleEnricherHandler
Rol eklenmiş: { [2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı. TC: [TC_KIMLIK_MASKED] [TAGS:AUTH] }
↓ notify() → tüm observer'lar

--- AYNI MESAJ 5. KEZ TEKRAR EDERSE ---

Girdi (ham):  [2026-05-20 13:01:00] [INFO] Kullanıcı girişi başarılı. TC: 98765432109
↓ NoiseFilterHandler
  → _normalize_message(): "[INFO] Kullanıcı girişi başarılı. TC: 98765432109"
  → NOT: TC farklı olduğu için normalize mesaj farklıdır, dedup eşleşmez!
  → Gürültü değil, zincire devam
↓ ...

NOT: Deduplication, KVKK verileri maskelenmeden ÖNCE çalıştığı için farklı TC'ler
içeren aynı şablondaki mesajlar FARKLI kabul edilir. Bu istenen bir davranıştır;
asıl tekrarlayan noise, tamamen aynı içerikli mesajlardır. Eğer ileride
maskeleme sonrası dedup istenirse, NoiseFilterHandler zincirde daha sonraya
alınabilir. Bu esneklik mimaride mevcuttur.
```

---

## 2. NoiseFilterHandler Sınıf Tasarımı

### 2.1 Sınıf Diyagramı

```python
# consumer/handlers/noise_filter_handler.py (YENİ)

from .base_handler import BaseLogHandler

class NoiseFilterHandler(BaseLogHandler):
    """Gürültü filtreleme handler'ı - Chain of Responsibility zincirinin İLK halkası."""

    # Desen bazlı filtreleme için anahtar kelime listesi (case-insensitive)
    # Varsayılan: boş liste. İhtiyaca göre genişletilebilir.
    NOISE_PATTERNS: list[str] = [
        # Örnek: 'health', 'ping', 'heartbeat', 'alive', 'metric'
        # Mevcut log şablonlarında bu pattern'ler yoktur, geleceğe dönük
    ]

    def __init__(self,
                 dedup_window: int = 60,
                 max_duplicates: int = 5,
                 filter_debug: bool = False) -> None:
        """
        Args:
            dedup_window: Aynı mesajın tekrar sayılmayacağı zaman penceresi (saniye).
            max_duplicates: Pencere içinde izin verilen maksimum tekrar sayısı.
                            Aşılırsa sonraki tekrarlar gürültü sayılır.
            filter_debug: True ise tüm [DEBUG] logları filtrelenir.
        """
        super().__init__()
        self._dedup_window: int = dedup_window
        self._max_duplicates: int = max_duplicates
        self._filter_debug: bool = filter_debug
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
        import re
        return re.sub(r'^\[[\d\- :]+\]\s*', '', log_line).strip()

    # --- Strateji Metodları ---

    def _is_noise_by_pattern(self, log_line: str) -> bool:
        """Desen bazlı gürültü kontrolü. Case-insensitive substring eşleşmesi."""
        if not self.NOISE_PATTERNS:
            return False
        lower = log_line.lower()
        return any(pattern.lower() in lower for pattern in self.NOISE_PATTERNS)

    def _is_noise_by_level(self, log_line: str) -> bool:
        """Seviye bazlı gürültü kontrolü — DEBUG filtreleme."""
        return self._filter_debug and '[DEBUG]' in log_line

    def _is_noise_by_dedup(self, log_line: str) -> bool:
        """Tekrarlayan mesaj bastırma.

        Aynı normalize mesaj, _dedup_window saniye içinde _max_duplicates
        defadan fazla görülürse, sonraki tekrarlar gürültü sayılır.

        Returns:
            True: mesaj gürültü (bastırılacak)
            False: mesaj geçerli (zincire iletilecek)
        """
        import time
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
        import time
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
```

### 2.2 Kontrol Listesi

- [ ] `BaseLogHandler`'dan türetilmiş
- [ ] 3 filtreleme stratejisi (`_is_noise_by_pattern`, `_is_noise_by_level`, `_is_noise_by_dedup`) implemente edilmiş
- [ ] `handle()` metodu: gürültü ise `""` döndürür (zincir durur), değilse `_handle_next()` çağırır
- [ ] `_normalize_message()` timestamp prefix'ini doğru temizliyor
- [ ] Dedup önbelleği periyodik olarak temizleniyor (bellek sızıntısı önleme)
- [ ] `filtered_count` property'si ile filtrelenen log sayısı okunabilir
- [ ] Tüm metotlar Türkçe docstring'li, diğer handler'larla tutarlı
- [ ] Hiçbir yerde filtrelenen log satırı loglanmaz veya depolanmaz (KVKK uyumu)

---

## 3. Ajan Görev Dağılımı (6 Ajan)

### Ajan 1: `consumer/handlers/noise_filter_handler.py` Oluşturma

**Sorumluluk:** Yeni `NoiseFilterHandler` sınıfını yazmak.

**Dosya:** [`consumer/handlers/noise_filter_handler.py`](../consumer/handlers/noise_filter_handler.py) (YENİ)

**Yapılacaklar:**
1. [`BaseLogHandler`](../consumer/handlers/base_handler.py)'dan türetilen `NoiseFilterHandler` sınıfını oluştur
2. Bölüm 2.1'deki sınıf tasarımını birebir implemente et
3. `NOISE_PATTERNS` sınıf değişkenini boş liste olarak tanımla (genişletilebilir)
4. Tüm metotları yukarıdaki tasarıma uygun yaz
5. `__init__.py`'ye gerek yok — handler'lar `log_processor.py`'da doğrudan import ediliyor

**Bağımlılıklar:** Yok (sadece `base_handler.py` ve Python stdlib)

---

### Ajan 2: `consumer/log_processor.py` Zincir Entegrasyonu

**Sorumluluk:** `NoiseFilterHandler`'ı import etmek, handler zincirine **ilk halka** olarak eklemek, gürültü filtresinden dönen boş string'i tespit edip observer bildirimini atlamak.

**Dosya:** [`consumer/log_processor.py`](../consumer/log_processor.py) (DEĞİŞİKLİK)

**Yapılacak Değişiklikler:**

#### 2a. Import ekleme (satır 16'dan sonra):

```python
from handlers.noise_filter_handler import NoiseFilterHandler
```

#### 2b. `LogProcessor.__init__()` metoduna gürültü filtresi konfigürasyonu ekleme (satır 31-44):

```python
def __init__(self, log_dir: str, queue_file: str, output_dir: str,
             noise_filter_enabled: bool = True,
             noise_filter_dedup_window: int = 60,
             noise_filter_max_duplicates: int = 5,
             noise_filter_filter_debug: bool = False) -> None:
    self.log_dir: str = log_dir
    self.queue_file: str = queue_file
    self.output_dir: str = output_dir
    self._observers: List[LogObserver] = []
    self._noise_filter_enabled: bool = noise_filter_enabled
    self._noise_filter_handler: NoiseFilterHandler | None = None
    self._handler_chain: BaseLogHandler = self._build_handler_chain()
    self._last_position: int = 0
```

#### 2c. `_build_handler_chain()` metodunu güncelleme (satır 46-70):

```python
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
    if self._noise_filter_enabled:
        noise_handler = NoiseFilterHandler(
            dedup_window=self._noise_filter_dedup_window if hasattr(self, '_noise_filter_dedup_window') else 60,
            max_duplicates=self._noise_filter_max_duplicates if hasattr(self, '_noise_filter_max_duplicates') else 5,
            filter_debug=self._noise_filter_filter_debug if hasattr(self, '_noise_filter_filter_debug') else False,
        )
        self._noise_filter_handler = noise_handler
        chain_start = noise_handler
    else:
        chain_start = TcKimlikHandler()

    tc_handler = TcKimlikHandler()
    kart_handler = KrediKartiHandler()
    tel_handler = TelefonHandler()
    eposta_handler = EpostaHandler()
    keyword_handler = KeywordTaggerHandler()
    role_handler = RoleEnricherHandler()

    if self._noise_filter_enabled:
        noise_handler.set_next(tc_handler).set_next(kart_handler).set_next(
            tel_handler).set_next(eposta_handler).set_next(
            keyword_handler).set_next(role_handler)
    else:
        tc_handler.set_next(kart_handler).set_next(tel_handler).set_next(
            eposta_handler).set_next(keyword_handler).set_next(role_handler)

    return chain_start
```

**NOT:** Yukarıdaki kod biraz dağınık. Daha temiz bir yaklaşım:

```python
def _build_handler_chain(self) -> BaseLogHandler:
    # Handler'ları oluştur
    tc_handler = TcKimlikHandler()
    kart_handler = KrediKartiHandler()
    tel_handler = TelefonHandler()
    eposta_handler = EpostaHandler()
    keyword_handler = KeywordTaggerHandler()
    role_handler = RoleEnricherHandler()

    # Zinciri kur (NoiseFilterHandler olmadan)
    chain_start: BaseLogHandler = tc_handler
    tc_handler.set_next(kart_handler).set_next(tel_handler).set_next(
        eposta_handler).set_next(keyword_handler).set_next(role_handler)

    # Gürültü filtresi etkinse zincirin başına ekle
    if self._noise_filter_enabled:
        noise_handler = NoiseFilterHandler(
            dedup_window=self._noise_filter_dedup_window,
            max_duplicates=self._noise_filter_max_duplicates,
            filter_debug=self._noise_filter_filter_debug,
        )
        noise_handler.set_next(tc_handler)
        self._noise_filter_handler = noise_handler
        chain_start = noise_handler

    return chain_start
```

#### 2d. `run()` metodunda gürültü filtresi handling'i (satır 141-163):

```python
def run(self, poll_interval: float = 1.0) -> None:
    logger.info("LogProcessor baslatildi. Queue: %s", self.queue_file)
    while True:
        try:
            lines = self.read_queue()
            for line in lines:
                processed = self.process_line(line)
                if processed:
                    # Normal işlenmiş log — observer'lara bildir
                    self.notify(processed)
                else:
                    # Gürültü filtresine takıldı — sadece metrik observer'a bildir
                    self._notify_noise_filtered(line)
            time.sleep(poll_interval)
        except KeyboardInterrupt:
            logger.info("LogProcessor durduruldu.")
            break
        except Exception as e:
            logger.error("Islem hatasi: %s", e)
            time.sleep(poll_interval)
```

#### 2e. Yeni `_notify_noise_filtered()` metodu ekleme:

```python
def _notify_noise_filtered(self, original_line: str) -> None:
    """Gürültü filtresine takılan log satırını sadece ilgili observer'lara bildirir.

    Args:
        original_line: Filtrelenen ham log satırı.
    """
    for observer in self._observers:
        observer.on_noise_filtered(original_line)
```

#### 2f. `main()` fonksiyonunda ortam değişkenlerinden konfigürasyon okuma (satır 166-192):

```python
def main() -> None:
    LOG_DIR = os.environ.get('LOG_DIR', '/shared/logs')
    QUEUE_FILE = os.environ.get('QUEUE_FILE', '/shared/logs/log_queue.txt')
    OUTPUT_DIR = os.environ.get('OUTPUT_DIR', '/shared/logs/output')

    # Gürültü filtresi konfigürasyonu
    NOISE_FILTER_ENABLED = os.environ.get('NOISE_FILTER_ENABLED', 'true').lower() == 'true'
    NOISE_FILTER_DEDUP_WINDOW = int(os.environ.get('NOISE_FILTER_DEDUP_WINDOW', '60'))
    NOISE_FILTER_MAX_DUPLICATES = int(os.environ.get('NOISE_FILTER_MAX_DUPLICATES', '5'))
    NOISE_FILTER_FILTER_DEBUG = os.environ.get('NOISE_FILTER_FILTER_DEBUG', 'false').lower() == 'true'

    processor = LogProcessor(
        LOG_DIR, QUEUE_FILE, OUTPUT_DIR,
        noise_filter_enabled=NOISE_FILTER_ENABLED,
        noise_filter_dedup_window=NOISE_FILTER_DEDUP_WINDOW,
        noise_filter_max_duplicates=NOISE_FILTER_MAX_DUPLICATES,
        noise_filter_filter_debug=NOISE_FILTER_FILTER_DEBUG,
    )

    processor.attach(ConsoleObserver())
    processor.attach(HtmlLogObserver(OUTPUT_DIR))
    processor.attach(JsonLogObserver(OUTPUT_DIR))
    processor.attach(CsvLogObserver(OUTPUT_DIR))
    processor.attach(MetricsObserver(OUTPUT_DIR))

    processor.run()
```

**Kontrol Listesi:**
- [ ] `NoiseFilterHandler` import edildi
- [ ] `LogProcessor.__init__()` gürültü filtresi parametrelerini kabul ediyor
- [ ] `_build_handler_chain()` zincirin başına `NoiseFilterHandler` ekliyor (opsiyonel)
- [ ] `run()` metodu boş string dönen loglar için `_notify_noise_filtered()` çağırıyor
- [ ] `_notify_noise_filtered()` metodu eklendi
- [ ] `main()` ortam değişkenlerinden konfigürasyonu okuyor
- [ ] `noise_filter_enabled=false` olduğunda sistem orijinal davranışında çalışıyor (geriye dönük uyumluluk)
- [ ] Docstring'ler güncellendi

---

### Ajan 3: `consumer/observer.py` LogObserver ve MetricsObserver Geliştirmesi

**Sorumluluk:** `LogObserver` soyut sınıfına `on_noise_filtered()` hook'unu eklemek, `MetricsObserver`'a filtrelenen log sayacı ve metrik raporu güncellemesi eklemek.

**Dosya:** [`consumer/observer.py`](../consumer/observer.py) (DEĞİŞİKLİK)

**Yapılacak Değişiklikler:**

#### 3a. `LogObserver` soyut sınıfına `on_noise_filtered` hook'u ekleme (satır 6-21):

```python
class LogObserver(ABC):
    """Observer Pattern icin soyut gozlemci sinifi."""

    @abstractmethod
    def update(self, log_line: str) -> None:
        """Subject (LogProcessor) tarafindan yeni bir log satiri islendiginde cagrilir."""
        pass

    def on_noise_filtered(self, original_line: str) -> None:
        """Gürültü filtresine takılan log satırı için opsiyonel hook.

        Varsayılan implementasyon hiçbir şey yapmaz. Concrete observer'lar
        isterse override ederek filtrelenen loglarla ilgili işlem yapabilir
        (örn: metrik toplama).

        Args:
            original_line: Gürültü filtresine takılan orijinal log satırı.
                           KVKK uyumu için bu satır KESİNLİKLE loglanmamalı
                           veya kalıcı depolamaya yazılmamalıdır.
        """
        pass
```

#### 3b. `MetricsObserver.__init__()` — yeni sayaç ekleme (satır 277-287):

```python
def __init__(self, output_dir: str) -> None:
    self.output_dir: str = os.path.join(output_dir, 'metrics')
    os.makedirs(self.output_dir, exist_ok=True)
    self.metrics_file: str = os.path.join(self.output_dir, 'metrics.txt')
    self._counts: dict = {"INFO": 0, "WARN": 0, "ERROR": 0, "DEBUG": 0, "UNKNOWN": 0}
    self._tag_counts: dict = {"AUTH": 0, "FINANS": 0, "HATA": 0, "UYARI": 0, "SISTEM": 0, "TAGSIZ": 0}
    self._noise_filtered: int = 0  # YENİ: Gürültü filtresine takılan log sayısı
```

#### 3c. `MetricsObserver`'a `on_noise_filtered()` metodu ekleme:

```python
def on_noise_filtered(self, original_line: str) -> None:
    """Gürültü filtresine takılan logları sayar.

    KVKK uyumu gereği orijinal log satırını KESİNLİKLE depolamaz,
    yalnızca sayacı artırır.

    Args:
        original_line: Filtrelenen orijinal log satırı (kullanılmaz).
    """
    self._noise_filtered += 1
```

#### 3d. `MetricsObserver.update()` içindeki metrik raporuna filtrelenen sayısını ekleme (satır 355-372):

`update()` metodunun dosya yazma kısmına aşağıdaki satır eklenmeli:

```python
with open(self.metrics_file, 'w', encoding='utf-8') as f:
    f.write(f"=== Metrik Raporu ({timestamp}) ===\n")
    f.write(f"Toplam islenen log: {total}\n")
    f.write(f"  INFO : {self._counts['INFO']}\n")
    f.write(f"  WARN : {self._counts['WARN']}\n")
    f.write(f"  ERROR: {self._counts['ERROR']}\n")
    f.write(f"  DEBUG: {self._counts['DEBUG']}\n")
    f.write(f"  DIGER: {self._counts['UNKNOWN']}\n")
    f.write(f"  Gurultu filtrelenen: {self._noise_filtered}\n")  # YENİ SATIR
    f.write(f"--- Etiket Dagilimi ---\n")
    f.write(f"  AUTH  : {self._tag_counts['AUTH']}\n")
    # ... (mevcut etiket satırları aynen kalır)
```

**Kontrol Listesi:**
- [ ] `LogObserver` base sınıfına `on_noise_filtered()` hook'u eklendi (varsayılan: no-op)
- [ ] `MetricsObserver._noise_filtered` sayacı eklendi
- [ ] `MetricsObserver.on_noise_filtered()` sayacı artırıyor, log satırını depolamıyor
- [ ] Metrik raporuna `Gurultu filtrelenen: N` satırı eklendi
- [ ] Diğer observer'lar (`ConsoleObserver`, `HtmlLogObserver`, `JsonLogObserver`, `CsvLogObserver`) etkilenmedi — `on_noise_filtered()` varsayılan no-op davranışıyla çalışır

---

### Ajan 4: `docker-compose.yml` Ortam Değişkeni Ekleme

**Sorumluluk:** Consumer servisine gürültü filtresi ortam değişkenlerini eklemek.

**Dosya:** [`docker-compose.yml`](../docker-compose.yml) (DEĞİŞİKLİK)

**Yapılacak Değişiklikler:**

Consumer servisinin `environment` bölümüne aşağıdaki satırlar eklenecek:

```yaml
  consumer:
    build:
      context: .
      dockerfile: consumer/Dockerfile
    container_name: log_consumer
    volumes:
      - ./shared/logs:/shared/logs
    environment:
      - LOG_DIR=/shared/logs
      - QUEUE_FILE=/shared/logs/log_queue.txt
      - OUTPUT_DIR=/shared/logs/output
      - PYTHONUNBUFFERED=1
      # Gürültü Filtresi Konfigürasyonu
      - NOISE_FILTER_ENABLED=true
      - NOISE_FILTER_DEDUP_WINDOW=60
      - NOISE_FILTER_MAX_DUPLICATES=5
      - NOISE_FILTER_FILTER_DEBUG=false
    depends_on:
      - producer
    restart: unless-stopped
    networks:
      - log_network
```

**Kontrol Listesi:**
- [ ] 4 yeni ortam değişkeni eklendi
- [ ] Varsayılan değerler dokümante edildi
- [ ] Producer servisi etkilenmedi

---

### Ajan 5: Entegrasyon Testi ve Doğrulama

**Sorumluluk:** Sistemi `docker-compose up --build` ile çalıştırmak, gürültü filtresinin doğru çalıştığını doğrulamak.

**Test Adımları:**

#### 5.1 Build ve başlatma:
```bash
cd c:\Users\ersin\OneDrive\Masaüstü\dockerOdev
docker-compose down -v 2>nul
docker-compose up --build -d
```

#### 5.2 Konsol çıktısı doğrulama (60 saniye bekle, dedup window dolsun):
```bash
docker-compose logs -f --tail 30 consumer
```
Beklenen: `[PROCESSED]` satırları normal şekilde akmalı. Tekrarlayan aynı mesajlar zamanla azalmalı (dedup etkisi).

#### 5.3 Dosya çıktıları doğrulama:
```bash
docker exec log_consumer cat /shared/logs/output/sys_admin/logs.html
docker exec log_consumer cat /shared/logs/output/dev/logs.json
docker exec log_consumer cat /shared/logs/output/guvenlik/logs.csv
docker exec log_consumer cat /shared/logs/output/metrics/metrics.txt
```

#### 5.4 Beklenen doğrulama kriterleri:

| # | Kontrol Noktası | Beklenen Sonuç |
|---|-----------------|----------------|
| 1 | Sistem başlatılabiliyor | `docker-compose up --build` hatasız çalışır |
| 2 | Producer log üretiyor | `docker-compose logs producer` log akışı gösterir |
| 3 | Consumer log işliyor | `docker-compose logs consumer` `[PROCESSED]` satırları gösterir |
| 4 | HTML çıktısı normal | `sys_admin/logs.html` rol bazlı logları içerir |
| 5 | JSON çıktısı normal | `dev/logs.json` rol bazlı logları içerir |
| 6 | CSV çıktısı normal | `guvenlik/logs.csv` rol bazlı logları içerir |
| 7 | Metrik raporunda filtrelenen sayısı | `metrics/metrics.txt` içinde `Gurultu filtrelenen: N` satırı ve N > 0 |
| 8 | Hiçbir hata/exception | Consumer ve producer loglarında `ERROR` veya traceback olmamalı |
| 9 | `noise_filter_enabled=false` testi | Ortam değişkeni `false` yapıldığında sistem orijinal davranışında çalışır |
| 10 | Dedup çalışıyor | Aynı şablondaki loglar uzun süre sonra azalır (tekrarlayanlar filtrelenir) |

#### 5.5 DEBUG filtreleme testi (opsiyonel):
```bash
# docker-compose.yml'da NOISE_FILTER_FILTER_DEBUG=true yapıp yeniden başlat
docker-compose down
# docker-compose.yml'ı düzenle: NOISE_FILTER_FILTER_DEBUG=true
docker-compose up --build -d
# 30 saniye bekle
docker exec log_consumer cat /shared/logs/output/metrics/metrics.txt
# Beklenen: DEBUG sayısı 0 olmalı, filtrelenen sayısı artmalı
```

#### 5.6 Sistemi durdur (test sonrası):
```bash
docker-compose down
```

**Kontrol Listesi:**
- [ ] `docker-compose up --build` başarıyla çalışıyor
- [ ] Producer ve consumer hatasız çalışıyor
- [ ] Tüm çıktı dosyaları normal formatta
- [ ] Metrik raporunda `Gurultu filtrelenen:` satırı var ve > 0
- [ ] DEBUG filtreleme testi (opsiyonel) başarılı
- [ ] Hata logu yok

---

### Ajan 6: README.md Güncelleme ve Final Rapor

**Sorumluluk:** "Henüz İmplemente Edilmemiş Özellikler" tablosundan Gürültü Filtresi'ni çıkarmak, "Mevcut Durum" bölümüne eklemek, handler zinciri dokümantasyonunu güncellemek, yeni ortam değişkenlerini dokümante etmek.

**Dosya:** [`README.md`](../README.md) (DEĞİŞİKLİK)

**Yapılacak Değişiklikler:**

#### 6a. "Mevcut Durum" bölümüne (satır ~907) yeni madde ekle:

```markdown
- ✅ **Gürültü Filtresi (Noise Filter)** — [`NoiseFilterHandler`](consumer/handlers/noise_filter_handler.py) ile gereksiz/tekrarlayan log satırlarının filtrelenmesi. Desen bazlı, seviye bazlı (DEBUG filtreleme) ve tekrarlayan mesaj bastırma (deduplication) olmak üzere 3 katmanlı filtreleme stratejisi. Ortam değişkenleriyle (`NOISE_FILTER_ENABLED`, `NOISE_FILTER_DEDUP_WINDOW`, `NOISE_FILTER_MAX_DUPLICATES`, `NOISE_FILTER_FILTER_DEBUG`) yapılandırılabilir.
```

#### 6b. "Henüz İmplemente Edilmemiş Özellikler" tablosundan (satır ~913-916) Gürültü Filtresi satırını kaldır:

```markdown
| **Stres Testi Scripti** | Yüksek hacimli log üretimi için test scripti | Gelecek sürüm |
```

#### 6c. Handler tablosuna (satır ~372-379) `NoiseFilterHandler` satırı ekle:

```markdown
| Sıra | Handler | İşlevi | Dosya |
|:----:|---------|--------|-------|
| 0. | **NoiseFilterHandler** | Gürültü filtreleme (desen/seviye/dedup) | [`noise_filter_handler.py`](consumer/handlers/noise_filter_handler.py) |
| 1. | **TcKimlikHandler** | TC Kimlik No maskeleme | ... |
```
(Diğer handler'ların sıra numaraları 1-7 olarak güncellenecek)

#### 6d. Zincir işleyiş diyagramına (satır ~392-435) `NoiseFilterHandler` ekle:

```text
Gelen ham log satırı
       │
       ▼
┌─────────────────────────────────────────────────┐
│ NoiseFilterHandler (Gürültü Filtresi)           │
│                                                 │
│  Desen/Seyiye/Dedup kontrolü → Gürültü ise      │
│  boş string döner, ZİNCİR DURUR                 │
│  Değilse zincire devam eder                     │
└──────────┬──────────────────────────────────────┘
           ▼ (gürültü değilse)
┌─────────────────────────────────┐
│ TcKimlikHandler                 │
│ TC bulursa → [TC_KIMLIK_MASKED] │  zincire iletir
...
```

#### 6e. Yeni alt bölüm ekle: "5.3.0 NoiseFilterHandler (Gürültü Filtresi)":

Handler'lar bölümüne (Bölüm 5.3), `NoiseFilterHandler` için yeni bir alt bölüm eklenecek. İçerik:

```markdown
#### 5.3.0 NoiseFilterHandler (Gürültü Filtresi)

Zincirin **ilk halkasıdır**. Log satırını KVKK maskeleme, etiketleme veya rol zenginleştirme işlemlerine girmeden önce gürültü kontrolünden geçirir. Üç katmanlı filtreleme stratejisi uygular:

| Strateji | Açıklama | Konfigürasyon |
|----------|----------|---------------|
| **Desen Bazlı** | `NOISE_PATTERNS` listesindeki anahtar kelimeleri içeren logları filtreler | Sınıf değişkeni (varsayılan: boş) |
| **Seviye Bazlı** | `[DEBUG]` seviyesindeki tüm logları filtreler | `NOISE_FILTER_FILTER_DEBUG=true` |
| **Dedup (Tekrarlayan Mesaj Bastırma)** | Aynı mesaj gövdesi belirli bir zaman penceresi içinde maksimum tekrar sayısını aşarsa filtreler | `NOISE_FILTER_DEDUP_WINDOW=60`, `NOISE_FILTER_MAX_DUPLICATES=5` |

Gürültü tespit edildiğinde handler boş string (`""`) döndürür, zincir devam etmez ve observer'lara bildirim yapılmaz. Sadece `MetricsObserver` filtrelenen log sayısını takip eder.
```

#### 6f. "Docker Yapılandırması" bölümüne (satır ~580) Consumer ortam değişkenleri tablosuna gürültü filtresi değişkenlerini ekle:

Consumer ortam değişkenleri tablosuna 4 yeni satır:

| Değişken | Varsayılan | Açıklama |
|----------|------------|----------|
| `NOISE_FILTER_ENABLED` | `true` | Gürültü filtresini etkinleştirir/devre dışı bırakır |
| `NOISE_FILTER_DEDUP_WINDOW` | `60` | Tekrarlayan mesaj bastırma zaman penceresi (saniye) |
| `NOISE_FILTER_MAX_DUPLICATES` | `5` | Pencere içinde izin verilen maksimum tekrar sayısı |
| `NOISE_FILTER_FILTER_DEBUG` | `false` | `true` ise tüm `[DEBUG]` logları filtrelenir |

#### 6g. Final Rapor Formatı:

```markdown
## Gürültü Filtresi — İmplementasyon Raporu

### Yapılan Değişiklikler

| Dosya | İşlem | Açıklama |
|-------|-------|----------|
| `consumer/handlers/noise_filter_handler.py` | YENİ | NoiseFilterHandler sınıfı (3 katmanlı filtreleme) |
| `consumer/log_processor.py` | DEĞİŞİKLİK | Zincire NoiseFilterHandler eklendi, boş string handling, ortam değişkeni okuma |
| `consumer/observer.py` | DEĞİŞİKLİK | LogObserver.on_noise_filtered() hook'u, MetricsObserver filtrelenen sayacı |
| `docker-compose.yml` | DEĞİŞİKLİK | 4 yeni ortam değişkeni eklendi |
| `README.md` | DEĞİŞİKLİK | Dokümantasyon güncellendi |

### Filtreleme Stratejileri

| Strateji | Varsayılan | Açıklama |
|----------|------------|----------|
| Desen Bazlı | Kapalı (boş liste) | Belirli anahtar kelimeleri içeren logları filtreler |
| Seviye Bazlı | Kapalı (`false`) | `[DEBUG]` loglarını toptan filtreler |
| Dedup | Açık (60sn/5 tekrar) | Tekrarlayan mesajları bastırır |

### Doğrulama Sonuçları

| Test | Sonuç |
|------|-------|
| docker-compose up --build | ✅ Başarılı |
| Producer log üretimi | ✅ Çalışıyor |
| Consumer log işleme | ✅ Çalışıyor |
| Metrik raporunda filtrelenen sayısı | ✅ Görünüyor |
| Dedup çalışıyor | ✅ Doğrulandı |
| Hata/exception | ✅ Yok |
| Geriye dönük uyumluluk (`enabled=false`) | ✅ Doğrulandı |
```

**Kontrol Listesi:**
- [ ] "Gürültü Filtresi" Mevcut Durum bölümüne eklendi
- [ ] "Henüz İmplemente Edilmemiş" tablosundan kaldırıldı
- [ ] Handler tablosu güncellendi (sıra numaraları 0-7)
- [ ] Zincir işleyiş diyagramı güncellendi
- [ ] Yeni alt bölüm eklendi (5.3.0 NoiseFilterHandler)
- [ ] Docker yapılandırması bölümüne yeni ortam değişkenleri eklendi
- [ ] Final rapor yazıldı

---

## 4. Bağımlılık Grafiği (Ajanlar Arası)

```mermaid
flowchart TD
    A1[Ajan 1: noise_filter_handler.py oluştur] --> A2[Ajan 2: log_processor.py entegrasyon]
    A1 --> A3[Ajan 3: observer.py geliştirme]
    A2 --> A4[Ajan 4: docker-compose.yml güncelleme]
    A3 --> A4
    A4 --> A5[Ajan 5: Entegrasyon testi ve doğrulama]
    A5 --> A6[Ajan 6: README.md güncelleme + final rapor]
```

Ajan 1 tamamlandıktan sonra Ajan 2 ve Ajan 3 **paralel** olarak yürütülebilir. Ajan 4 (docker-compose.yml), 1+2+3'ten bağımsızdır ve paralel yapılabilir. Ajan 5, 1+2+3+4 tamamlandıktan sonra başlar. Ajan 6, tüm testler başarılı olduktan sonra çalışır (baş mühendis onayıyla).

---

## 5. Geriye Dönük Uyumluluk (Backward Compatibility)

| Husus | Değerlendirme |
|-------|---------------|
| Mevcut handler'lar | **Etkilenmez** — yalnızca zincirin başına yeni halka eklenir; mevcut handler'ların iç mantığı değişmez |
| Observer'lar | **Minimal etki** — `LogObserver` base sınıfına varsayılanı no-op olan `on_noise_filtered()` hook'u eklenir. `ConsoleObserver`, `HtmlLogObserver`, `JsonLogObserver`, `CsvLogObserver` hiçbir değişiklik gerektirmez |
| MetricsObserver | **Geliştirilir** — yeni `_noise_filtered` sayacı ve metrik raporu satırı eklenir; mevcut metrik formatı korunur |
| Docker yapılandırması | **Geriye dönük uyumlu** — yeni ortam değişkenlerinin tamamının varsayılan değerleri mevcuttur; eski `docker-compose.yml` ile de çalışır |
| requirements.txt | **Değişiklik yok** — yeni harici kütüphane gerekmez (sadece Python stdlib: `re`, `time`) |
| Log formatı | **Tamamen uyumlu** — filtrelenen loglar observer'lara hiç ulaşmaz; geçen logların formatı değişmez |
| `noise_filter_enabled=false` | **Tam uyumluluk** — gürültü filtresi devre dışı bırakıldığında sistem tam olarak eski davranışında çalışır |

---

## 6. Risk Değerlendirmesi

| Risk | Olasılık | Etki | Azaltma |
|------|----------|------|---------|
| Dedup önbelleğinin aşırı büyümesi (memory leak) | Düşük | Orta | `_cleanup_cache()` metodu her 100 mesajda bir periyodik olarak çalışır; `_dedup_window * 2` saniyeden eski girişleri temizler |
| KVKK verilerinin filtrelenmiş loglarda sızması | Düşük | Yüksek | `NoiseFilterHandler` filtrelenen logları **kesinlikle** loglamaz/depolamaz. `on_noise_filtered()` hook'u KVKK uyarısı içeren docstring'e sahiptir. Code review'da bu husus özellikle kontrol edilmeli |
| Dedup penceresinin yanlış ayarlanması (çok kısa = hiç filtrelemez, çok uzun = yanlış pozitif) | Orta | Düşük | Varsayılan değerler (60sn/5 tekrar) makul seviyede. Ortam değişkenleriyle kolayca ayarlanabilir |
| `NOISE_FILTER_FILTER_DEBUG=true` iken önemli debug loglarının kaybolması | Düşük | Düşük | Varsayılan `false`. Kullanıcı bilinçli olarak etkinleştirir. README'de uyarı eklenecek |
| Handler zincirinde `handle()` → `""` dönüşünün `process_line()` tarafından yanlış yorumlanması | Düşük | Orta | `run()` metodunda `if processed:` kontrolü ile boş string ayrımı net. Birim test ile doğrulanacak |
| Zincir başlangıcının `TcKimlikHandler` yerine `NoiseFilterHandler` olmasıyla oluşabilecek import/döngü sorunu | Yok | Yok | `NoiseFilterHandler` sadece `BaseLogHandler`'a bağımlı; döngüsel bağımlılık yok |

---

## 7. Örnek Metrik Raporu Çıktısı (Güncellenmiş)

```
=== Metrik Raporu (2026-05-20 14:30:00) ===
Toplam islenen log: 42
  INFO : 20
  WARN : 8
  ERROR: 7
  DEBUG: 5
  DIGER: 2
  Gurultu filtrelenen: 15
--- Etiket Dagilimi ---
  AUTH  : 8
  FINANS: 12
  HATA  : 7
  UYARI : 4
  SISTEM: 10
  TAGSIZ: 1
  (Toplam etiket: 42)
========================================
```

---

## 8. Önemli Notlar ve Uyarılar

1. **KVKK Güvenliği:** `NoiseFilterHandler`, ham (maskelenmemiş) log satırlarını görür. Bu nedenle:
   - `_is_noise()` ve alt metotlarında log satırı hiçbir şekilde `print()`, `logger.info()` veya dosyaya yazma işlemine tabi tutulmaz.
   - `on_noise_filtered()` hook'unu implemente eden observer'lar orijinal satırı depolamamalıdır. `MetricsObserver` sadece sayacı artırır.
   - Bu husus code review sırasında MUTLAKA kontrol edilmelidir.

2. **Handler Sırası Esnekliği:** Eğer ileride maskelenmiş loglar üzerinde dedup yapılmak istenirse, `NoiseFilterHandler` zincirde `EpostaHandler`'dan sonraya (KVKK maskeleme sonrası) alınabilir. Mimari bu esnekliği destekler.

3. **Performans:** Her log satırı için `_normalize_message()` regex işlemi yapılır. 15 log şablonu ve saniyede ~0.2 log üretimi ile performans etkisi ölçülemeyecek kadar düşüktür.

4. **İlk Sürüm Kapsamı:** `NOISE_PATTERNS` boş liste olarak başlar. İleride ihtiyaç duyuldukça desenler eklenebilir. Stres testi veya yüksek hacimli log senaryolarında dedup stratejisi en etkili filtreleme olacaktır.

---

*Hazırlayan: Baş Mimar (Architect Mode)*  
*Tarih: 2026-05-20*  
*Referans Şablon: [`plans/keyword-tagger-implementation-plan.md`](keyword-tagger-implementation-plan.md)*
