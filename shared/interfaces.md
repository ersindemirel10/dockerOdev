# Arayüz Sözleşmeleri (Interface Contracts)

Bu doküman, Docker Log İşleme Sistemi'nde kullanılan Design Pattern'lerin arayüz tanımlarını ve sözleşmelerini içerir.

---

## 1. LogEventHandler (Observer Pattern — Subject Tarafı)

**Dosya:** [`producer/log_event_handler.py`](../producer/log_event_handler.py)

**Sorumluluk:** Log dosyasındaki değişiklikleri izler, yeni eklenen satırları okur ve kuyruğa (shared volume üzerinden dosya tabanlı) yazar.

**Temel Sınıf:** `watchdog.events.FileSystemEventHandler`

### Arayüz

```python
class LogEventHandler(FileSystemEventHandler):
    """
    Log dosyasındaki değişiklikleri izleyen event handler.
    Observer Pattern'in Subject tarafı — dosya değişikliklerini gözlemler
    ve yeni satırları işlenmek üzere kuyruğa iletir.
    """

    def on_modified(self, event: FileSystemEvent) -> None:
        """
        Dosya değişikliği algılandığında tetiklenir.
        
        Girdi:  watchdog tarafından sağlanan FileSystemEvent nesnesi
        Çıktı:  None (yeni satırlar queue'ya yazılır)
        
        Davranış:
        1. event.src_path ile değişen dosyanın hedef log dosyası olup olmadığını kontrol eder
        2. Dosyadaki yeni satırları (son okunan offset'ten sonrasını) okur
        3. Her yeni satırı queue'ya ekler (dosya tabanlı kuyruk: shared volume'de .queue dosyası)
        4. Son okunan offset'i günceller
        """
        pass
```

| Özellik | Detay |
|----------|-------|
| Pattern | Observer (Subject) |
| Kullanan | `watchdog.Observer` ile `producer/log_producer.py` içinde |
| Kuyruk Mekanizması | Shared volume üzerinde dosya tabanlı kuyruk (`/shared/logs/log_queue.txt`) |

---

## 2. BaseLogHandler (Chain of Responsibility — Abstract Handler)

**Dosya:** [`consumer/handlers/base_handler.py`](../consumer/handlers/base_handler.py)

**Sorumluluk:** Zincirdeki tüm handler'lar için soyut temel sınıf. Her handler kendi sorumluluğundaki regex filtrelemesini yapar, eşleşme bulamazsa zincirdeki sonraki handler'a iletir.

### Arayüz

```python
from abc import ABC, abstractmethod

class BaseLogHandler(ABC):
    """
    Chain of Responsibility pattern'i için soyut handler sınıfı.
    Her concrete handler, belirli bir KVKK veri tipini regex ile tespit edip maskeler.
    """

    def __init__(self):
        self._next_handler: BaseLogHandler | None = None

    def set_next(self, handler: 'BaseLogHandler') -> 'BaseLogHandler':
        """
        Zincirdeki sonraki handler'ı ayarlar.
        
        Girdi:  handler — sonraki BaseLogHandler örneği
        Çıktı:  handler — zincirleme çağrı için aynı handler döndürülür
        
        Kullanım: h1.set_next(h2).set_next(h3)
        """
        self._next_handler = handler
        return handler

    @abstractmethod
    def handle(self, log_line: str) -> str:
        """
        Log satırını işler. Soyut method — concrete sınıflar tarafından implemente edilir.
        
        Girdi:  log_line — işlenecek ham log satırı (string)
        Çıktı:  str — maskelenmiş log satırı
        
        Davranış:
        1. Regex ile eşleşme ara
        2. Eşleşme varsa: maskele ve sonucu döndür
        3. Eşleşme yoksa ve _next_handler varsa: self._next_handler.handle(log_line) çağır
        4. Eşleşme yoksa ve _next_handler yoksa: log_line'ı olduğu gibi döndür
        """
        pass
```

| Özellik | Detay |
|----------|-------|
| Pattern | Chain of Responsibility |
| Zincir Sırası | NoiseFilter → TcKimlik → KrediKarti → Iban → Swift → Telefon → Eposta → KeywordTagger → RoleEnricher |
| Fallback | Hiçbir handler eşleşmezse log satırı değişmeden döner |

---

## 3. Concrete Handlers (Somut Handler Sınıfları)

Her concrete handler, [`BaseLogHandler`](#2-baseloghandler-chain-of-responsibility--abstract-handler)'dan türetilir ve `handle` methodunu kendi regex'i ile implemente eder.

### 3a. TcKimlikHandler

**Dosya:** [`consumer/handlers/tc_kimlik_handler.py`](../consumer/handlers/tc_kimlik_handler.py)

| Özellik | Detay |
|----------|-------|
| Regex | `\b[1-9]{1}[0-9]{10}\b` |
| Açıklama | 11 haneli, ilk rakamı 0 olmayan TC Kimlik No |
| Maske | `[TC_KIMLIK_MASKED]` |
| Örnek Girdi | `"tc_no": "12345678901"` |
| Örnek Çıktı | `"tc_no": "[TC_KIMLIK_MASKED]"` |

### 3b. KrediKartiHandler

**Dosya:** [`consumer/handlers/kredi_karti_handler.py`](../consumer/handlers/kredi_karti_handler.py)

| Özellik | Detay |
|----------|-------|
| Regex | `\b(?:\d[ -]*?){13,16}\b` |
| Açıklama | 13-16 haneli, boşluk veya tire ile ayrılabilen kredi kartı numarası |
| Maske | `[KREDI_KARTI_MASKED]` |
| Örnek Girdi | `"credit_card": "5235 1234 5678 9012"` |
| Örnek Çıktı | `"credit_card": "[KREDI_KARTI_MASKED]"` |

### 3c. TelefonHandler

**Dosya:** [`consumer/handlers/telefon_handler.py`](../consumer/handlers/telefon_handler.py)

| Özellik | Detay |
|----------|-------|
| Regex | `\b(?:0[5-7][0-9]{1})\s?\d{3}\s?\d{2}\s?\d{2}\b` |
| Açıklama | 05xx ile başlayan, boşluklu veya boşluksuz Türkiye cep telefonu numarası |
| Maske | `[TELEFON_MASKED]` |
| Örnek Girdi | `"phone": "0532 123 45 67"` |
| Örnek Çıktı | `"phone": "[TELEFON_MASKED]"` |

### 3d. EpostaHandler

**Dosya:** [`consumer/handlers/eposta_handler.py`](../consumer/handlers/eposta_handler.py)

| Özellik | Detay |
|----------|-------|
| Regex | `\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b` |
| Açıklama | Standart e-posta adresi formatı |
| Maske | `[EPOSTA_MASKED]` |
| Örnek Girdi | `"user": "ali@example.com"` |
| Örnek Çıktı | `"user": "[EPOSTA_MASKED]"` |

---

## 4. LogObserver (Observer Pattern — Observer Tarafı)

**Dosya:** [`consumer/observer.py`](../consumer/observer.py)

**Sorumluluk:** Observer pattern'inin Observer tarafı. LogProcessor'dan gelen bildirimlerle tetiklenir ve işlenmiş log satırını kendi sorumluluğuna göre işler (örn: dosyaya yazma, metrik toplama).

### Arayüz

```python
from abc import ABC, abstractmethod

class LogObserver(ABC):
    """
    Observer Pattern — gözlemci arayüzü.
    LogProcessor tarafından notify edildiğinde tetiklenir.
    """

    @abstractmethod
    def update(self, log_line: str) -> None:
        """
        Subject (LogProcessor) tarafından yeni bir log satırı işlendiğinde çağrılır.
        
        Girdi:  log_line — Chain of Responsibility'den geçmiş, maskelenmiş log satırı
        Çıktı:  None
        
        Concrete observer'lar bu methodu implemente ederek:
        - Log'u uygun çıktı dosyasına yazabilir
        - Metrik toplayabilir
        - Bildirim gönderebilir
        """
        pass
```

| Özellik | Detay |
|----------|-------|
| Pattern | Observer (Observer tarafı) |
| Concrete Observer'lar | HtmlLogObserver, JsonLogObserver, CsvLogObserver, MetricsObserver |
| Tetikleyici | `LogProcessor.notify()` → tüm kayıtlı observer'larda `update()` çağrılır |

---

## 5. LogProcessor (Consumer Ana Sınıfı)

**Dosya:** [`consumer/log_processor.py`](../consumer/log_processor.py)

**Sorumluluk:** Consumer'ın ana orkestratör sınıfı. Observer'ları yönetir, kuyruktan gelen log satırlarını Chain of Responsibility'den geçirir ve tüm observer'lara bildirir.

### Arayüz

```python
class LogProcessor:
    """
    Consumer'ın ana işlem sınıfı.
    - Observer Pattern: Subject rolü — observer'ları yönetir ve notify eder
    - Chain of Responsibility: Handler zincirini kurar ve log'ları zincirden geçirir
    """

    def __init__(self):
        """Observer listesini ve handler zincirini başlatır."""
        self._observers: list[LogObserver] = []
        self._handler_chain: BaseLogHandler | None = None

    def attach(self, observer: LogObserver) -> None:
        """Observer'ı kaydeder."""
        pass

    def detach(self, observer: LogObserver) -> None:
        """Observer'ın kaydını siler."""
        pass

    def notify(self, log_line: str) -> None:
        """
        Tüm kayıtlı observer'lara işlenmiş log satırını bildirir.
        Her observer.update(log_line) çağrılır.
        """
        pass

    def process_log(self, raw_log: str) -> str:
        """
        Ham log satırını işler:
        1. Handler zincirinden geçirir (KVKK maskeleme)
        2. Tüm observer'lara notify eder
        3. İşlenmiş log'u döndürür
        
        Girdi:  raw_log — kuyruktan okunan ham log satırı
        Çıktı:  str — maskelenmiş log satırı
        """
        pass

    def start(self) -> None:
        """
        Ana işlem döngüsünü başlatır.
        - Kuyruğu dinler
        - Gelen her log satırı için process_log() çağırır
        """
        pass
```

| Özellik | Detay |
|----------|-------|
| Pattern'ler | Observer (Subject) + Chain of Responsibility (Context) |
| Veri Akışı | Kuyruk → Handler Zinciri → Observer'lara Notify → Çıktı Dosyaları |
| Hata Yönetimi | Herhangi bir handler veya observer'da hata oluşursa loglanır, işlem devam eder |

---

## 6. Sistem Veri Akışı

```mermaid
flowchart TD
    A[Log Dosyası] -->|watchdog on_modified| B[LogEventHandler]
    B -->|yeni satır| C[Queue - shared volume]
    C -->|satır okuma| D[LogProcessor.process_log]
    D -->|zincir başlangıcı| E[TcKimlikHandler.handle]
    E -->|next| F[KrediKartiHandler.handle]
    F -->|next| G[TelefonHandler.handle]
    G -->|next| H[EpostaHandler.handle]
    H -->|maskelenmiş log| I[LogProcessor.notify]
    I -->|update| J[Observer 1: HtmlLogObserver]
    I -->|update| K[Observer 2: JsonLogObserver]
    I -->|update| L[Observer 3: CsvLogObserver]
    I -->|update| M[Observer N: MetricsObserver]
```

---

## 7. Pattern Özet Tablosu

| Pattern | Uygulandığı Yer | Dosya(lar) | Rol |
|---------|-----------------|------------|-----|
| **Observer** | Dosya izleme ve log işleme bildirimi | `producer/log_event_handler.py` (Subject), `consumer/observer.py` (Observer), `consumer/log_processor.py` (Subject) | Subject dosya değişikliklerini gözlemler, Observer'lar işlenmiş log'ları alır |
| **Chain of Responsibility** | KVKK veri maskeleme zinciri | `consumer/handlers/base_handler.py`, `tc_kimlik_handler.py`, `kredi_karti_handler.py`, `iban_handler.py`, `swift_handler.py`, `telefon_handler.py`, `eposta_handler.py`, `keyword_tagger_handler.py`, `role_enricher_handler.py` | Her handler kendi regex'ini uygular, eşleşmezse sonrakine iletir |
| **Template Method** | Rol bazlı çıktı formatlama | `consumer/observer.py` (BaseFileObserver) | HTML/JSON/CSV format stratejileri |
