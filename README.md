# KVKK Uyumlu Docker Log Üretim ve İşleme Sistemi

**Docker tabanlı, Producer-Consumer mimarisi ile çalışan, KVKK (Kişisel Verilerin Korunması Kanunu) uyumlu log yönetim sistemi.**  
Bu sistem; TC kimlik numarası, kredi kartı numarası, telefon, e-posta, IBAN ve SWIFT gibi hassas kişisel verileri otomatik olarak tespit edip **kısmi maskeleme** ile anonimleştirerek log güvenliğini sağlar. Maskelenmiş loglar, rol bazlı formatlarda (HTML, JSON, CSV) ve metrik raporu olarak çıktılanır.

---

## İçindekiler

- [1. Projenin Amacı](#1-projenin-amacı)
- [2. Sistem Mimarisi](#2-sistem-mimarisi)
- [3. Tasarım Kalıpları (Design Patterns)](#3-tasarım-kalıpları-design-patterns)
- [4. Proje Dizin Yapısı](#4-proje-dizin-yapısı)
- [5. Bileşen Detayları](#5-bileşen-detayları)
  - [5.1 Producer (Log Üretici)](#51-producer-log-üretici)
  - [5.2 Consumer (Log İşleyici)](#52-consumer-log-işleyici)
  - [5.3 Handler'lar (Maskeleme Zinciri)](#53-handlerlar-maskeleme-zinciri)
- [6. Veri Akışı](#6-veri-akışı)
- [7. KVKK Maskeleme Detayları](#7-kvkk-maskeleme-detayları)
- [8. Docker Yapılandırması](#8-docker-yapılandırması)
- [9. Kurulum ve Çalıştırma](#9-kurulum-ve-çalıştırma)
- [10. Bağımlılıklar](#10-bağımlılıklar)
- [11. Örnek Çıktılar](#11-örnek-çıktılar)
- [12. Geliştirme Notları](#12-geliştirme-notları)
- [13. Stres Testi — İmplementasyon Raporu](#13-stres-testi--i̇mplementasyon-raporu)
- [14. Lisans / İletişim](#14-lisans--iletişim)

---

## 1. Projenin Amacı

Günümüz yazılım sistemlerinde log kayıtları, uygulama hata ayıklama, denetim (audit) ve güvenlik analizi için vazgeçilmezdir. Ancak bu log kayıtları, farkında olmadan **KVKK (Kişisel Verilerin Korunması Kanunu)** kapsamındaki hassas kişisel verileri içerebilir. Bu durum, hem yasal yükümlülüklere aykırılık teşkil eder hem de veri sızıntısı riskini artırır.

Bu proje, aşağıdaki **dört temel işlevi** yerine getirerek log güvenliğini sağlar:

| İşlev | Açıklama |
|-------|----------|
| **🔍 Filtreleme** | Log satırları içindeki TC kimlik, kredi kartı, telefon, e-posta gibi hassas verileri regex ile tespit eder |
| **🛡️ Maskeleme** | Tespit edilen hassas verileri, özgün maskelerle değiştirerek anonimleştirir |
| **📄 Biçimlendirme** | Maskelenmiş log kayıtlarını rol bazlı formatlarda çıktılar (HTML/JSON/CSV/konsol) |
| **⚡ Performans** | Dosya tabanlı kuyruk mekanizması, daemon thread'ler ve watchdog observer ile kesintisiz ve düşük gecikmeli çalışır |

---

## 2. Sistem Mimarisi

Sistem, **Producer-Consumer** tasarım deseni üzerine inşa edilmiştir. İki ayrı Docker konteyneri, paylaşımlı bir volume ve bridge network üzerinden haberleşir.

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                            DOCKER COMPOSE ORTAMI                                 │
│                                                                                   │
│  ┌────────────────────────────────────┐    ┌──────────────────────────────────────┐│
│  │        log_producer                 │    │        log_consumer                 ││
│  │    (Python 3.11-slim)               │    │    (Python 3.11-slim)               ││
│  │                                    │    │                                      ││
│  │  ┌────────────────────┐            │    │  ┌────────────────────┐              ││
│  │  │ Daemon Log Writer  │────────────┼────┼─▶│  Handler Chain     │              ││
│  │  │ (2-5 sn aralıkla   │            │    │  │  ┌──────────────┐  │              ││
│  │  │  log üretir)       │   yazar    │    │  │  │ TC Kimlik    │  │              ││
│  │  └────────┬───────────┘            │    │  │  ├──────────────┤  │              ││
│  │           │                        │    │  │  │ Kredi Kartı  │  │              ││
│  │           ▼                        │    │  │  ├──────────────┤  │              ││
│  │  ┌────────────────────┐            │    │  │  │ Telefon      │  │              ││
│  │  │   raw_logs.jsonl   │            │    │  │  ├──────────────┤  │              ││
│  │  │  (watchdog izler)   │            │    │  │  │ E-posta      │  │              ││
│  │  └────────┬───────────┘            │    │  │  └──────────────┘  │              ││
│  │           │                        │    │  └────────┬───────────┘              ││
│  │           ▼                        │    │           │                          ││
│  │  ┌────────────────────┐            │    │           ▼                          ││
│  │  │  log_queue.txt     │◄───────────┼────┼───  read_queue()                    ││
│  │  │  (kuyruk dosyası)   │            │    │  (1 sn poll)                         ││
│  │  └────────────────────┘            │    │                                      ││
│  │                                    │    │  ┌──────────────────────────────┐    ││
│  │  ┌────────────────────┐            │    │  │        Observer'lar          │    ││
│  │  │ Watchdog Observer  │            │    │  │  ┌────────────────────────┐  │    ││
│  │  │ (dosya değişikliği │────────────┼────┼──│  │  ConsoleObs.           │  │    ││
│  │  │  algılar)           │  trigger  │    │  │  ├────────────────────────┤  │    ││
│  │  └────────────────────┘            │    │  │  │ HtmlObs. (sys_admin/) │  │    ││
│  │                                    │    │  │  ├────────────────────────┤  │    ││
│  └────────────────────────────────────┘    │  │  │ JsonObs. (dev/)        │  │    ││
│              │                             │  │  ├────────────────────────┤  │    ││
│              └──────────┬──────────────────┘  │  │ CsvObs. (guvenlik/)    │  │    ││
│                         │                     │  ├────────────────────────┤  │    ││
│                ╔════════╧════════════╗        │  │ MetricsObs. (metrics/) │  │    ││
│                ║ shared_logs volume  ║────────┘  └────────────────────────┘  │    ││
│                ║ /shared/logs        ║                                       │    ││
│                ╚════════════════════╝                                       │    ││
│                                                                               │    ││
│                ╔════════════════════════╗                                   │    ││
│                ║  log_network (bridge)  ║                                   │    ││
│                ╚════════════════════════╝                                   │    ││
└──────────────────────────────────────────────────────────────────────────────────┘
```

### Mimari Özet

| Bileşen | Rolü | Teknoloji |
|---------|------|-----------|
| **Producer Konteyneri** | Log üretir, watchdog ile dosya değişikliklerini izler, kuyruğa yazar | Python 3.11, watchdog |
| **Consumer Konteyneri** | Kuyruktan okur, handler zinciri ile maskeler, observer'lara bildirir | Python 3.11, stdlib |
| **Shared Volume** | Ortak dosya sistemi (raw_logs.jsonl, log_queue.txt, output/) | Docker bind mount (`./shared/logs`) |
| **Bridge Network** | Konteynerler arası iletişim | Docker bridge network |
| **Dosya Tabanlı Kuyruk** | Producer → Consumer veri aktarımı | `log_queue.txt` (RabbitMQ/Kafka yok) |

---

## 3. Tasarım Kalıpları (Design Patterns)

Projede **üç** temel tasarım kalıbı kullanılmıştır:

### 3.1 Chain of Responsibility (Sorumluluk Zinciri)

| Özellik | Detay |
|---------|-------|
| **Kullanım Amacı** | Her bir hassas veri tipini (TC, KK, Telefon, E-posta) ayrı bir handler'ın işlemesi ve zincir boyunca iletmesi |
| **Uygulama Yeri** | [`consumer/handlers/`](consumer/handlers/) dizinindeki tüm handler sınıfları |
| **Soyut Sınıf** | [`BaseLogHandler`](consumer/handlers/base_handler.py) — `set_next()` ve `handle()` metodlarını tanımlar |
| **Zincir Kurulumu** | [`LogProcessor._build_handler_chain()`](consumer/log_processor.py) — `tc_handler.set_next(kart_handler).set_next(iban_handler).set_next(swift_handler).set_next(tel_handler).set_next(eposta_handler).set_next(keyword_handler).set_next(role_handler)` |
| **Zincir Sonu** | `RoleEnricherHandler._handle_next()` — son halka olduğu için zenginleştirilmiş log satırını zincire iletir |

```
Gelen Log → [NoiseFilter] → [TC] → [Kredi Kartı] → [IBAN] → [SWIFT] → [Telefon] → [E-posta] → [KeywordTagger] → [RoleEnricher] → Maskelenmiş + Zenginleştirilmiş Log
```

### 3.2 Observer (Gözlemci)

| Özellik | Detay |
|---------|-------|
| **Kullanım Amacı** | Maskelenmiş log satırlarını birden fazla çıktı kanalına (konsol + HTML + JSON + CSV + metrik) eşzamanlı bildirmek |
| **Subject** | [`LogProcessor`](consumer/log_processor.py:19) — `attach()`, `detach()`, `notify()` metodlarını içerir |
| **Soyut Observer** | [`LogObserver`](consumer/observer.py:6) — `update()` abstract metodu |
| **Concrete Observer'lar** | [`ConsoleObserver`](consumer/observer.py:24) (konsola `[PROCESSED]` prefix ile yazar), [`HtmlLogObserver`](consumer/observer.py:36) (`output/sys_admin/logs.html`), [`JsonLogObserver`](consumer/observer.py:95) (`output/dev/logs.json`), [`CsvLogObserver`](consumer/observer.py:146) (`output/guvenlik/logs.csv`), [`MetricsObserver`](consumer/observer.py:200) (`output/metrics/metrics.txt`) |
| **Bildirim Akışı** | `process_line()` → `notify()` → tüm observer'ların `update()` metodu tetiklenir |

### 3.3 Template Method (Şablon Yöntemi) — ✅ Implemente Edildi

| Özellik | Detay |
|---------|-------|
| **Kullanım Amacı** | Maskelenmiş log çıktılarının farklı formatlarda (HTML, JSON, CSV) dışa aktarılması |
| **Mevcut Durum** | ✅ **Implemente Edildi** — [`HtmlLogObserver`](consumer/observer.py:36), [`JsonLogObserver`](consumer/observer.py:95), [`CsvLogObserver`](consumer/observer.py:146) ile rol bazlı çıktı formatları etkin |
| **Uygulama** | [`BaseFileObserver`](consumer/observer.py:21) soyut sınıfı `update()` template metodu ile ortak filtreleme/temizleme akışını tanımlar; her concrete observer `_process_and_write()` abstract metodunu kendi formatında (HTML/JSON/CSV) implemente eder. |

---

## 4. Proje Dizin Yapısı

Proje dosya ve klasörlerinin tam listesi:

```
dockerOdev/
│
├── docker-compose.yml               # Docker Compose orkestrasyon dosyası
├── requirements.txt                  # Python bağımlılıkları (watchdog>=3.0.0)
├── README.md                         # Proje dokümantasyonu (bu dosya)
│
├── producer/                         # Producer konteyner kaynak kodları
│   ├── __init__.py                   # Python paket işaretçisi
│   ├── Dockerfile                    # Producer imaj yapılandırması
│   ├── log_producer.py               # Ana giriş noktası, main() fonksiyonu
│   ├── data_templates.py             # Veri üreteçleri ve log şablonları
│   └── log_event_handler.py          # Watchdog FileSystemEventHandler
│
├── consumer/                         # Consumer konteyner kaynak kodları
│   ├── __init__.py                   # Python paket işaretçisi
│   ├── Dockerfile                    # Consumer imaj yapılandırması
│   ├── log_processor.py              # Ana orkestratör, Subject (Observer)
│   ├── observer.py                   # Observer pattern (LogObserver, ConsoleObserver, HtmlLogObserver, JsonLogObserver, CsvLogObserver, MetricsObserver)
│   │
│   └── handlers/                     # Chain of Responsibility handler'ları
│       ├── __init__.py               # Python paket işaretçisi
│       ├── base_handler.py           # Soyut BaseLogHandler sınıfı
│       ├── tc_kimlik_handler.py      # TC Kimlik No maskeleme (1. halka)
│       ├── kredi_karti_handler.py    # Kredi Kartı maskeleme (2. halka)
│       ├── iban_handler.py               # IBAN maskeleme
│       ├── swift_handler.py              # SWIFT/BIC maskeleme
│       ├── telefon_handler.py        # Telefon maskeleme (3. halka)
│       ├── eposta_handler.py         # E-posta maskeleme (4. halka)
│       └── role_enricher_handler.py  # Rol bazlı zenginleştirme (5. halka - son)
│
├── shared/                           # Paylaşımlı arayüz tanımları ve log dizini
│   ├── .gitkeep                      # Git izleme dosyası
│   ├── interfaces.md                 # Ortak arayüz dokümantasyonu
│   │
│   └── logs/                         # Docker volume mount noktası (shared_logs)
│       ├── .gitkeep                  # Git izleme dosyası
│       │
│       └── output/                   # İşlenmiş log çıktıları
│           ├── sys_admin/            # HTML formatında sistem yöneticisi logları
│           │   └── .gitkeep
│           ├── dev/                  # JSON formatında geliştirici logları
│           │   └── .gitkeep
│           ├── guvenlik/             # CSV formatında güvenlik logları
│           │   └── .gitkeep
│           └── metrics/              # Metrik raporları
│               └── .gitkeep
│
├── tests/                            # Test ve stres testi scriptleri
│   ├── __init__.py                   # Python paket işaretçisi
│   └── stress_test.py                # Stres testi scripti (LIGHT/MEDIUM/HEAVY)
│
├── plans/                            # Planlama dokümanları
│   ├── detayli-plan.md               # Detaylı proje planı
│   ├── keyword-tagger-implementation-plan.md   # Keyword tagger planı
│   ├── noise-filter-implementation-plan.md     # Noise filter planı
│   └── stress-test-implementation-plan.md      # Stres testi planı
│
└── .gitignore                        # Git ignore dosyası
```

---

## 5. Bileşen Detayları

### 5.1 Producer (Log Üretici)

**Producer**, belirtilen log dizinine periyodik olarak (2-5 saniye aralıklarla) KVKK hassas verileri içeren log satırları yazan Docker konteyneridir.

#### Sorumluluklar

1. Ortam değişkenlerinden (`LOG_DIR`, `LOG_FILE`) yapılandırmayı okur
2. Log dizinini oluşturur (`ensure_directory`)
3. **Daemon thread** ile her 2-5 saniyede bir `generate_log_line()` çağırarak `raw_logs.jsonl` dosyasına yazar
4. **Watchdog Observer** ile `raw_logs.jsonl` dosyasındaki değişiklikleri izler
5. `LogEventHandler.on_modified()` tetiklendiğinde yeni satırları okuyup `log_queue.txt` kuyruk dosyasına iletir

#### İlgili Dosyalar

| Dosya | Açıklama |
|-------|----------|
| [`producer/log_producer.py`](producer/log_producer.py) | Ana giriş noktası; `main()`, `start_log_writer()`, `setup_observer()` fonksiyonlarını içerir |
| [`producer/data_templates.py`](producer/data_templates.py) | Veri üreteçleri ve 23 adet log şablonu |
| [`producer/log_event_handler.py`](producer/log_event_handler.py) | Watchdog `FileSystemEventHandler` türevi |

#### Veri Üreteç Fonksiyonları

| Fonksiyon | Ürettiği Veri | Format Örneği |
|-----------|---------------|---------------|
| `generate_tc_kimlik()` | 11 haneli TC Kimlik No (ilk hane 1-9) | `23456789012` |
| `generate_kredi_karti()` | 16 haneli Kredi Kartı No (tire veya boşluklu) | `4532-7891-2345-6789` |
| `generate_telefon()` | 11 haneli cep telefonu (05XX XXX XX XX) | `0532 123 45 67` |
| `generate_eposta()` | Türkçe isim/soyisim havuzundan e-posta | `ali.yilmaz@gmail.com` |
| `generate_iban()` | TR formatında 26 karakterlik IBAN | `TR33 0006 1005 1978 6457 8413 26` |
| `generate_swift()` | Türk bankası SWIFT/BIC kodu | `AKBKTRIS` |
| `generate_miktar()` | Para transferi miktarı (50–100.000 TL) | `12,450.75` |

#### Log Şablonları (LOG_TEMPLATES)

Sistemde toplam **23 adet** log şablonu bulunur, 4 seviyeye dağıtılmıştır:

| Seviye | Adet | Örnek Şablon |
|--------|------|--------------|
| `[INFO]` | 10 | `"Kullanıcı girişi başarılı. TC: {tc}, E-posta: {eposta}"` |
| `[WARN]` | 5 | `"Yüksek tutarlı transfer tespit edildi. IBAN: {iban}, Miktar: {miktar} TL"` |
| `[ERROR]` | 6 | `"404 ERROR - Sayfa bulunamadı. İstek yapan kullanıcı TC: {tc}"` |
| `[DEBUG]` | 2 | `"Session oluşturuldu. Kullanıcı: {tc}, Kart son 4 hane: {kart}"` |

**Log türleri:** `log`, `error`, `transaction`, `access` (erişim) — ödev gereksinimindeki 4 temel tür. Access logları erişim/IP bilgisi içerir. |

Her şablondaki `{tc}`, `{kart}`, `{telefon}`, `{eposta}` placeholder'ları `generate_log_line()` tarafından rastgele verilerle doldurulur.

#### Watchdog Mekanizması

```
┌──────────────┐    on_modified()    ┌──────────────────┐    append    ┌───────────────┐
│  Daemon      │ ────(yazma)─────▶   │  LogEventHandler  │ ──────────▶  │ log_queue.txt │
│  Log Writer  │                     │                    │              │ (kuyruk)      │
│  (thread)    │                     │  _last_position    │              │               │
└──────────────┘                     │  _lock (thread)    │              └───────────────┘
       │                             └──────────────────┘
       │ flush()
       ▼
┌──────────────────┐
│ raw_logs.jsonl   │
└──────────────────┘
```

- Watchdog **yalnızca `.jsonl`** uzantılı dosyaları izler
- Dizin değişiklikleri yok sayılır
- `_last_position` değişkeni ile dosyada en son nereye kadar okunduğu takip edilir
- `threading.Lock` ile race condition önlenir
- Producer yeniden başlatıldığında eski satırlar tekrar okunmaz (mevcut dosya boyutu `_last_position` olarak ayarlanır)

---

### 5.2 Consumer (Log İşleyici)

**Consumer**, producer'ın yazdığı kuyruk dosyasını okuyan, Chain of Responsibility handler zinciri ile hassas verileri maskeleyen ve sonuçları observer'lar aracılığıyla çıktılayan Docker konteyneridir.

#### Sorumluluklar

1. Her 1 saniyede bir `log_queue.txt` kuyruk dosyasını poll eder
2. `read_queue()` ile yeni satırları okur (truncate etmez, `_last_position` ile takip eder)
3. `process_line()` ile her satırı handler zincirinden geçirir
4. `notify()` ile tüm kayıtlı observer'lara maskelenmiş log'u bildirir

#### İlgili Dosyalar

| Dosya | Açıklama |
|-------|----------|
| [`consumer/log_processor.py`](consumer/log_processor.py) | LogProcessor sınıfı (Subject), `_build_handler_chain()`, `process_line()`, `read_queue()`, `run()` |
| [`consumer/observer.py`](consumer/observer.py) | LogObserver (ABC), ConsoleObserver, HtmlLogObserver, JsonLogObserver, CsvLogObserver, MetricsObserver |
| [`consumer/handlers/role_enricher_handler.py`](consumer/handlers/role_enricher_handler.py) | RoleEnricherHandler — zincirin son halkası, log seviyesine göre rol işaretçisi ekler |

#### Observer Yapısı

```python
# consumer/observer.py
class LogObserver(ABC):
    @abstractmethod
    def update(self, log_line: str) -> None: ...
    def on_noise_filtered(self, original_line: str) -> None: ...  # gürültü filtresi hook'u

class BaseFileObserver(LogObserver):  # Template Method: ortak rol filtreleme ve temizleme
    ROLE_PREFIX: str = ''
    def update(self, log_line: str):
        if self.ROLE_PREFIX and not log_line.startswith(self.ROLE_PREFIX):
            return  # rol filtreleme
        clean_line = self._clean_log_line(log_line)
        self._process_and_write(clean_line, log_line)

class HtmlLogObserver(BaseFileObserver):
    ROLE_PREFIX = '{~'  # SYS_YON (DEBUG) logları
    # output/sys_admin/logs.html — CSS stilli HTML

class JsonLogObserver(BaseFileObserver):
    ROLE_PREFIX = '{ '   # DEV (INFO) logları
    # output/dev/logs.json — JSON Lines (timestamp, level, tags, message)

class CsvLogObserver(BaseFileObserver):
    ROLE_PREFIX = '<'    # GUV (WARN/ERROR) logları
    # output/guvenlik/logs.csv — CSV formatı

class MetricsObserver(BaseFileObserver):
    # output/metrics/metrics.txt — Canlı metrik raporu (tüm roller)
    def update(self, log_line):
        level = self._extract_level(log_line)
        self._counts[level] += 1
        tags = self._extract_tags(log_line)
        for tag in tags:
            self._tag_counts[tag] += 1
        ...
```

Observer'lar, [`LogProcessor.run()`](consumer/log_processor.py:129) ana döngüsünde her `process_line()` çağrısı sonrası `notify()` ile tetiklenir. Böylece aynı maskelenmiş log satırı hem konsola, hem HTML dosyasına, hem JSON dosyasına, hem CSV dosyasına, hem de metrik raporuna eşzamanlı yazılır.

**Rol Bazlı Filtreleme:** Handler zincirinin son halkası olan [`RoleEnricherHandler`](consumer/handlers/role_enricher_handler.py), her log satırına seviyesine göre bir rol işaretçisi ekler (SYS_YON `{~`, DEV `{ `, GÜV `< `). Observer'lar, yalnızca kendi rollerine ait işaretçiyi taşıyan logları işler:

| Observer | Filtrelediği Rol | Prefix |
|----------|-----------------|--------|
| `HtmlLogObserver` | **SYS_YON** (`[DEBUG]`) | `{~` |
| `JsonLogObserver` | **DEV** (`[INFO]`) | `{ ` |
| `CsvLogObserver` | **GÜV** (`[WARN]`, `[ERROR]`) | `< ` |
| `ConsoleObserver` | Tüm roller (filtreleme yapmaz) | — |
| `MetricsObserver` | Tüm roller (filtreleme yapmaz) | — |

##### Observer'ların Çıktı Dosyaları

| Observer | Çıktı Dizini | Çıktı Dosyası | Format |
|----------|--------------|---------------|--------|
| `ConsoleObserver` | — (stdout) | Konsol | Düz metin `[PROCESSED]` prefixli |
| `HtmlLogObserver` | `output/sys_admin/` | `logs.html` | HTML (stil eklenmiş tablo) — yalnızca SYS_YON |
| `JsonLogObserver` | `output/dev/` | `logs.json` | JSON Lines — yalnızca DEV |
| `CsvLogObserver` | `output/guvenlik/` | `logs.csv` | CSV (timestamp, level, message) — yalnızca GÜV |
| `MetricsObserver` | `output/metrics/` | `metrics.txt` | Düz metin rapor (sayım ve oranlar) — tüm roller |

#### Kuyruk Yönetimi

`read_queue()` metodu aşağıdaki adımları izler:

1. Kuyruk dosyası var mı kontrol et
2. Dosya boyutunu `_last_position` ile karşılaştır; yeni veri yoksa erken dön
3. `_last_position`'dan itibaren oku (seek)
4. Okunan satırları döndür
5. Son okunan pozisyonu güncelle — **truncate edilmez**, veri kaybı önlenir
6. Dosya dışarıdan küçültülmüşse pozisyonu sıfırla

---

### 5.3 Handler'lar (Maskeleme + Zenginleştirme Zinciri)

Handler'lar, Chain of Responsibility tasarım deseni ile organize edilmiştir. Her handler belirli bir veri tipini regex ile tespit eder ve maskeler. Zincirin son halkası olan `RoleEnricherHandler`, maskelenmiş log satırına seviyesine göre rol işaretçisi ekler.

| Sıra | Handler | İşlevi | Dosya |
|:----:|---------|--------|-------|
| 0. | **NoiseFilterHandler** | Gürültü filtreleme (desen/seviye/dedup) | [`noise_filter_handler.py`](consumer/handlers/noise_filter_handler.py) |
| 1. | **TcKimlikHandler** | TC Kimlik No maskeleme (`12xxxxxxxx1`) | [`tc_kimlik_handler.py`](consumer/handlers/tc_kimlik_handler.py) |
| 2. | **KrediKartiHandler** | Kredi Kartı maskeleme (`5235 xxxx xxxx xxxx`) | [`kredi_karti_handler.py`](consumer/handlers/kredi_karti_handler.py) |
| 3. | **IbanHandler** | IBAN maskeleme (`TR33 **** ... 26`) | [`iban_handler.py`](consumer/handlers/iban_handler.py) |
| 4. | **SwiftHandler** | SWIFT/BIC maskeleme (`AKBKxxIS`) | [`swift_handler.py`](consumer/handlers/swift_handler.py) |
| 5. | **TelefonHandler** | Telefon maskeleme (`0532 xxx xx 67`) | [`telefon_handler.py`](consumer/handlers/telefon_handler.py) |
| 6. | **EpostaHandler** | E-posta maskeleme (`a*******z@gmail.com`) | [`eposta_handler.py`](consumer/handlers/eposta_handler.py) |
| 7. | **KeywordTaggerHandler** | Anahtar kelime bazlı etiketleme (9 kategori) | [`keyword_tagger_handler.py`](consumer/handlers/keyword_tagger_handler.py) |
| 8. | **RoleEnricherHandler** | Rol bazlı zenginleştirme (seviyeye göre işaretçi ekleme) | [`role_enricher_handler.py`](consumer/handlers/role_enricher_handler.py) |

#### Rol İşaretçi Atama Mantığı

| Log Seviyesi | Rol | Prefix | Suffix | Çıktı Formatı | Observer |
|:------------:|:---:|:------:|:------:|:-------------:|----------|
| `[DEBUG]` | **SYS_YON** (Sistem Yönetimi) | `{~` | `~}` | HTML | `HtmlLogObserver` |
| `[INFO]` | **DEV** (Geliştirici) | `{ ` | `}` | JSON | `JsonLogObserver` |
| `[WARN]` | **GÜV** (Güvenlik) | `< ` | `>` | CSV | `CsvLogObserver` |
| `[ERROR]` | **GÜV** (Güvenlik) | `< ` | `>` | CSV | `CsvLogObserver` |

#### Zincir İşleyişi

```
Gelen ham log satırı
       │
       ▼
┌─────────────────────────────────────────────────┐
│ NoiseFilterHandler (Gürültü Filtresi)           │
│                                                 │
│  Desen/Seviye/Dedup kontrolü → Gürültü ise      │
│  boş string döner, ZİNCİR DURUR                 │
│  Değilse zincire devam eder                     │
└──────────┬──────────────────────────────────────┘
           ▼ (gürültü değilse)
┌─────────────────────────────────┐
│ TcKimlikHandler                 │
│ TC bulursa → [TC_KIMLIK_MASKED] │  zincire iletir
└──────────┬──────────────────────┘
           ▼
┌──────────────────────────────────┐
│ KrediKartiHandler                │
│ KK bulursa → [KREDI_KARTI_MASKED]│  zincire iletir
└──────────┬───────────────────────┘
           ▼
┌─────────────────────────────────┐
│ IbanHandler                     │
│ IBAN bulursa → TR33 **** ... 26 │  zincire iletir
└──────────┬──────────────────────┘
           ▼
┌─────────────────────────────────┐
│ SwiftHandler                    │
│ SWIFT bulursa → AKBKxxIS        │  zincire iletir
└──────────┬──────────────────────┘
           ▼
┌─────────────────────────────────┐
│ TelefonHandler                  │
│ Tel bulursa → 0532 xxx xx 67    │  zincire iletir
└──────────┬──────────────────────┘
           ▼
┌─────────────────────────────────┐
│ EpostaHandler                   │
│ E-posta bulursa → [EPOSTA_MASKED]│  zincire iletir
└──────────┬──────────────────────┘
           ▼
┌──────────────────────────────────────────────────────┐
│ KeywordTaggerHandler (Anahtar Kelime Etiketleme)     │
│                                                      │
│  Anahtar kelime bulursa → [TAGS:AUTH,FINANS,...] ekler  │
│  Etiketler: AUTH/FINANS/HATA/UYARI/SISTEM/               │
│  GONDERICI/TRANSACTION/KRITIK/MESAJ                      │
└──────────┬───────────────────────────────────────────┘
           ▼
┌──────────────────────────────────────────────────┐
│ RoleEnricherHandler (Zenginleştirme)             │
│                                                  │
│  [DEBUG] → SYS_YON → {~ ... ~} → HtmlLogObserver│
│  [INFO]  → DEV     → { ... }   → JsonLogObserver│
│  [WARN]  → GÜV     → < ... >   → CsvLogObserver │
│  [ERROR] → GÜV     → < ... >   → CsvLogObserver │
└──────────┬───────────────────────────────────────┘
           ▼
    Rol işaretçileri eklenmiş, zenginleştirilmiş log satırı
    → notify() tüm observer'lara bildirir
    → Her observer kendi rolüne ait logu filtreleyip çıktıya yazar
```

#### BaseLogHandler Soyut Sınıfı

```python
# consumer/handlers/base_handler.py
class BaseLogHandler(ABC):
    def __init__(self):
        self._next_handler: BaseLogHandler | None = None

    def set_next(self, handler) -> BaseLogHandler:
        self._next_handler = handler
        return handler  # zincirleme çağrı için

    @abstractmethod
    def handle(self, log_line: str) -> str: ...

    def _handle_next(self, log_line: str) -> str:
        if self._next_handler is not None:
            return self._next_handler.handle(log_line)
        return log_line
```

Her concrete handler (örn. `TcKimlikHandler`), `handle()` metodunda:
1. `self.PATTERN.sub(self.MASK, log_line)` ile regex değişimini yapar
2. `self._handle_next(masked)` ile sonucu zincirdeki sonraki handler'a iletir

---

#### 5.3.0 NoiseFilterHandler (Gürültü Filtresi)

Zincirin **ilk halkasıdır**. Log satırını KVKK maskeleme, etiketleme veya rol zenginleştirme işlemlerine girmeden önce gürültü kontrolünden geçirir. Üç katmanlı filtreleme stratejisi uygular:

| Strateji | Açıklama | Konfigürasyon |
|----------|----------|---------------|
| **Desen Bazlı** | `NOISE_PATTERNS` listesindeki anahtar kelimeleri içeren logları filtreler | Sınıf değişkeni (Docker sistem desenleri) |
| **Seviye Bazlı** | Belirtilen seviyedeki logları filtreler (örn: `[INFO]`, `[WARN]`) | `NOISE_FILTER_LEVELS=INFO,WARN` |
| **Dedup (Tekrarlayan Mesaj Bastırma)** | Aynı mesaj gövdesi belirli bir zaman penceresi içinde maksimum tekrar sayısını aşarsa filtreler | `NOISE_FILTER_DEDUP_WINDOW=60`, `NOISE_FILTER_MAX_DUPLICATES=5` |

Gürültü tespit edildiğinde handler boş string (`""`) döndürür, zincir devam etmez ve observer'lara bildirim yapılmaz. Sadece `MetricsObserver` filtrelenen log sayısını takip eder.

---

## 6. Veri Akışı

Sistemdeki veri akışı, 5 adımda gerçekleşir:

### Adım 1: Log Üretimi (Producer)

```
Producer.start_log_writer() [daemon thread]
    │
    ├─ generate_log_line() ile rastgele şablon seç
    ├─ placeholder'ları doldur (tc, kart, telefon, eposta)
    ├─ timestamp ekle: [YYYY-AA-GG SS:DD:SS]
    │
    └─ raw_logs.jsonl'a append + flush (2-5 sn'de bir)
```

### Adım 2: Watchdog ile Kuyruğa İletim

```
Watchdog Observer, raw_logs.jsonl'daki değişikliği algılar
    │
    └─ LogEventHandler.on_modified()
         │
         ├─ event.is_directory=False ve .jsonl uzantısı mı?
         ├─ _lock ile thread-safe okuma
         ├─ _last_position'dan itibaren yeni satırları oku
         │
         └─ log_queue.txt'ye append olarak yaz
```

### Adım 3: Consumer Kuyruktan Okuma

```
Consumer.run() [ana döngü, 1 sn poll]
    │
    └─ read_queue()
         │
         ├─ queue dosyası var mı?
         ├─ dosya boyutu > _last_position?
         ├─ seek(_last_position) → readlines()
         ├─ pozisyonu güncelle (truncate etmez)
         └─ satırları döndür
```

### Adım 4: Handler Zincirinde Maskeleme

```
process_line(line)
    │
    └─ _handler_chain.handle(line)
         │
         ├─ NoiseFilterHandler.handle()      → gürültü ise zincir durur, değilse devam
         ├─ TcKimlikHandler.handle()         → regex ile TC ara, maskesini uygula
         ├─ KrediKartiHandler.handle()       → regex ile KK ara, maskesini uygula
         ├─ IbanHandler.handle()             → regex ile IBAN ara, maskesini uygula
         ├─ SwiftHandler.handle()            → regex ile SWIFT ara, maskesini uygula
         ├─ TelefonHandler.handle()          → regex ile telefon ara, maskesini uygula
         ├─ EpostaHandler.handle()           → regex ile e-posta ara, maskesini uygula
         ├─ KeywordTaggerHandler.handle()    → anahtar kelimelerle etiketle ([TAGS:AUTH,...])
         └─ RoleEnricherHandler.handle()     → seviyeye göre rol işaretçisi ekle
              │
              └─ maskelenmiş + zenginleştirilmiş log satırı döner
```

### Adım 5: Observer'lara Bildirim

```
notify(masked_line)
    │
    ├─ ConsoleObserver.update()    → print(f"[PROCESSED] {masked_line}")
    ├─ HtmlLogObserver.update()    → output/sys_admin/logs.html
    ├─ JsonLogObserver.update()    → output/dev/logs.json
    ├─ CsvLogObserver.update()     → output/guvenlik/logs.csv
    └─ MetricsObserver.update()    → output/metrics/metrics.txt
```

### Toplu Akış Diyagramı

```
 Producer                        Consumer
    │                              │
    ├─[2-5sn]── raw_logs.jsonl     │
    │               │              │
    │  Watchdog     │              │
    │  algılar ─────┤              │
    │               ▼              │
    │          log_queue.txt ◀─────┼── read_queue() [1sn poll]
    │               │              │
    │               └──────────────┼── process_line()
    │                              │       │
    │                              │  Handler Chain
    │                              │       │
    │                              │  notify()
    │                              │    ├── Console → stdout
    │                              │    ├── HtmlObs. → output/sys_admin/logs.html
    │                              │    ├── JsonObs. → output/dev/logs.json
    │                              │    ├── CsvObs.  → output/guvenlik/logs.csv
    │                              │    └── Metrics  → output/metrics/metrics.txt
```

---

## 7. KVKK Maskeleme Detayları

Aşağıdaki tablo, her bir hassas veri tipi için kullanılan regex pattern'ini, maskelenmiş halini ve tespit edilen formatları göstermektedir.

| Veri Tipi | Regex Pattern | Maskeleme Formatı | Tespit Ettiği Formatlar |
|-----------|--------------|-------------------|------------------------|
| **TC Kimlik No** | `\b[1-9]{1}[0-9]{10}\b` | `12xxxxxxxx1` (ilk 2 + son 1 hane görünür) | 11 haneli, ilk hanesi 1-9 arası (örn: `23456789012`) |
| **Kredi Kartı No** | `\b(?:\d[ -]*?){13,16}\b` | `5235 xxxx xxxx xxxx` (ilk 4 hane görünür) | 13-16 hane, tireli (`4532-7891-2345-6789`), boşluklu veya bitişik |
| **Telefon** | `\b0[5-7]\d{2}\s?\d{3}\s?\d{2}\s?\d{2}\b` | `0532 xxx xx 67` (ilk 4 + son 2 hane görünür) | 05XX ile başlayan, boşluklu (`0532 123 45 67`) veya boşluksuz |
| **E-posta** | `\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b` | `a*******z@gmail.com` (ilk/son karakter + domain görünür) | Standart e-posta formatı (`ali.yilmaz@gmail.com`) |
| **IBAN** | `\bTR\d{2}[ -]*(?:\d[ -]*){22}\b` | `TR33 **** **** **** **** **** 26` (ilk 4 + son 2) | TR formatı 26 karakter (`TR33 0006 ... 26`) |
| **SWIFT/BIC** | `\b[A-Z]{6}[A-Z0-9]{2,5}\b` | `AKBKxxIS` (ilk 4 + son 2) | 8-11 karakter (`AKBKTRIS`, `ISBKTRIS`) |

### KVKK Uyum Notları

- **Tamamen Uydurma Veriler**: [`data_templates.py`](producer/data_templates.py) içinde üretilen tüm veriler gerçek kişilere ait değildir, rastgele oluşturulmuştur.
- **Veri Sızıntısı Önleme**: Hiçbir hassas veri işlenmemiş (raw) halde kalıcı depolamaya yazılmaz; yalnızca maskelenmiş halleri `output/` altındaki ilgili dosyalarda saklanır (HTML/JSON/CSV/metrik).
- **Gerçek Zamanlı Maskeleme**: Log satırları üretildikten sonra saniyeler içinde tespit edilip maskelenir.

---

## 8. Docker Yapılandırması

### docker-compose.yml

```yaml
version: '3.8'

services:
  producer:
    build:
      context: .
      dockerfile: producer/Dockerfile
    container_name: log_producer
    volumes:
      - ./shared/logs:/shared/logs
    environment:
      - LOG_DIR=/shared/logs
      - LOG_FILE=raw_logs.jsonl
      - PYTHONUNBUFFERED=1
    restart: unless-stopped
    networks:
      - log_network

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
      - NOISE_FILTER_LEVELS=INFO,WARN
      # Stres Testi Konfigürasyonu
      - STRESS_TEST_LEVELS=LIGHT,MEDIUM,HEAVY
      - STRESS_TEST_QUICK=0
    depends_on:
      - producer
    restart: unless-stopped
    networks:
      - log_network

networks:
  log_network:
    driver: bridge
```

### Servis Karşılaştırması

| Özellik | Producer | Consumer |
|---------|----------|----------|
| **Container Adı** | `log_producer` | `log_consumer` |
| **Dockerfile** | [`producer/Dockerfile`](producer/Dockerfile) | [`consumer/Dockerfile`](consumer/Dockerfile) |
| **Entrypoint** | `python log_producer.py` | `python log_processor.py` |
| **Ek Ortam Değişkenleri** | `LOG_DIR`, `LOG_FILE` | `LOG_DIR`, `QUEUE_FILE`, `OUTPUT_DIR` |
| **Başlama Sırası** | 1. (bağımsız) | 2. (`depends_on: producer`) |

### Ortak Yapılandırma

| Parametre | Değer | Açıklama |
|-----------|-------|----------|
| **Base Image** | `python:3.11-slim` | Hafif Python 3.11 imajı |
| **Çalışma Dizini** | `/app` | Kodların kopyalandığı dizin |
| **Volume** | `./shared/logs:/shared/logs` | Bind mount, ortak log dizini |
| **Network** | `log_network` (bridge) | Konteynerler arası iletişim |
| **Restart Policy** | `unless-stopped` | Çökme durumunda otomatik yeniden başlatma |
| **PYTHONUNBUFFERED** | `1` | Python çıktılarının tamponsuz yazılması |

### Consumer Ortam Değişkenleri

| Değişken | Varsayılan | Açıklama |
|----------|------------|----------|
| `NOISE_FILTER_ENABLED` | `true` | Gürültü filtresini etkinleştirir/devre dışı bırakır |
| `NOISE_FILTER_DEDUP_WINDOW` | `60` | Tekrarlayan mesaj bastırma zaman penceresi (saniye) |
| `NOISE_FILTER_MAX_DUPLICATES` | `5` | Pencere içinde izin verilen maksimum tekrar sayısı |

### Dockerfile Detayları

**Producer Dockerfile** ([`producer/Dockerfile`](producer/Dockerfile)):
```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt
COPY producer/ /app/
ENV LOG_DIR=/shared/logs
ENV LOG_FILE=raw_logs.jsonl
ENV PYTHONUNBUFFERED=1
RUN mkdir -p /shared/logs
CMD ["python", "log_producer.py"]
```

**Consumer Dockerfile** ([`consumer/Dockerfile`](consumer/Dockerfile)):
```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt
COPY consumer/ /app/
COPY producer/ /app/producer/
COPY tests/ /app/tests/
ENV PYTHONPATH=/app
ENV LOG_DIR=/shared/logs
ENV QUEUE_FILE=/shared/logs/log_queue.txt
ENV OUTPUT_DIR=/shared/logs/output
ENV PYTHONUNBUFFERED=1
RUN mkdir -p /shared/logs/output/sys_admin \
             /shared/logs/output/dev \
             /shared/logs/output/guvenlik \
             /shared/logs/output/metrics
CMD ["python", "log_processor.py"]
```

---

## 9. Kurulum ve Çalıştırma

### Ön Gereksinimler

| Gereksinim | Sürüm / Açıklama |
|------------|------------------|
| **Docker Desktop** | Windows için Docker Desktop yüklü ve çalışır durumda olmalıdır |
| **Python** | 3.11+ (yalnızca yerel geliştirme için, Docker imajı zaten içerir) |
| **Git** | (Opsiyonel) Versiyon kontrolü için |

### Adım Adım Çalıştırma

**1. Projeyi klonlayın veya indirin:**
```bash
git clone <repo-url>
cd dockerOdev
```

**2. Docker Desktop'ın çalıştığından emin olun.**

**3. Projeyi Docker Compose ile ayağa kaldırın:**
```bash
docker-compose up --build
```

Bu komut:
- `python:3.11-slim` tabanlı imajları build eder
- `watchdog>=3.0.0` bağımlılığını yükler
- `log_producer` ve `log_consumer` konteynerlerini başlatır
- `shared_logs` volume'unu oluşturur ve mount eder
- `log_network` bridge network'ünü oluşturur

**4. Çalışan konteynerleri izleyin:**
```bash
docker-compose logs -f
```

**5. İşlenmiş log çıktılarını görüntüleyin:**
```bash
# Consumer konteynerine bağlanın
docker exec -it log_consumer sh

# Çıktı dizin yapısını inceleyin
ls /shared/logs/output/
ls /shared/logs/output/sys_admin/
ls /shared/logs/output/dev/
ls /shared/logs/output/guvenlik/
ls /shared/logs/output/metrics/

# HTML çıktısını görüntüleyin
cat /shared/logs/output/sys_admin/logs.html

# JSON çıktısını görüntüleyin
cat /shared/logs/output/dev/logs.json

# CSV çıktısını görüntüleyin
cat /shared/logs/output/guvenlik/logs.csv

# Metrik raporunu görüntüleyin
cat /shared/logs/output/metrics/metrics.txt
```

**6. Sistemi durdurun:**
```bash
docker-compose down
```

### Önemli Notlar

- `docker-compose up --build` ilk çalıştırmada imajları build eder. Sonraki çalıştırmalarda `--build` flag'i olmadan da çalışır.
- Consumer, `depends_on: producer` ile tanımlandığı için producer'dan sonra başlar.
- Loglar `shared_logs` volume'unda saklanır; `docker-compose down -v` ile volume dahil temizlenebilir.

---

## 10. Bağımlılıklar

### Python Bağımlılıkları

Proje yalnızca **bir adet** harici kütüphane kullanır:

```
# requirements.txt
watchdog>=3.0.0
```

**watchdog** kütüphanesi, dosya sistemi değişikliklerini (dosya oluşturma, değiştirme, silme) gerçek zamanlı olarak izlemek için kullanılır. Producer konteynerinde `raw_logs.jsonl` dosyasındaki değişiklikleri algılamak için gereklidir.

### Python Standart Kütüphanesi Kullanımı

Aşağıdaki modüller, herhangi bir ek kurulum gerektirmeden Python stdlib'den sağlanır:

| Modül | Kullanım Yeri | Kullanım Amacı |
|-------|---------------|----------------|
| `re` | Handler'lar | Regex pattern'leri ile veri tespiti ve maskeleme |
| `threading` | Producer/Consumer | Daemon thread başlatma, thread-safe lock |
| `abc` | Handler'lar, Observer | Soyut sınıf tanımları (ABC) |
| `os` | Tüm modüller | Dosya/dizin işlemleri, ortam değişkenleri |
| `time` | Producer/Consumer | Periyodik bekleme (sleep) |
| `random` | Producer | Rastgele veri üretimi, rastgele bekleme süresi |
| `logging` | Tüm modüller | Yapılandırılmış loglama |
| `datetime` | Producer, Observer'lar | Zaman damgası oluşturma |
| `typing` | Tüm modüller | Tip belirteçleri (List, Tuple, Optional) |
| `json` | JsonLogObserver | JSON formatında log çıktısı |

---

## 11. Örnek Çıktılar

### Producer Çıktısı (Üretilen Ham Log)

Producer, `raw_logs.jsonl` dosyasına aşağıdaki gibi satırlar yazar:

```
[2026-05-19 21:30:00] [INFO] Kullanıcı girişi başarılı. TC: 23456789012, E-posta: ali.yilmaz@gmail.com
[2026-05-19 21:30:03] [WARN] Ödeme hatası! Kart no: 4532-7891-2345-6789, Telefon: 0532 123 45 67
[2026-05-19 21:30:06] [ERROR] Veritabanı bağlantı hatası. Kullanıcı TC: 12345678901
[2026-05-19 21:30:09] [INFO] Para transferi gerçekleştirildi. Kaynak IBAN: TR33 0006 1005 1978 6457 8413 26, Hedef SWIFT: AKBKTRIS, Miktar: 12,450.75 TL, İşlem yapan TC: 98765432109
[2026-05-19 21:30:12] [DEBUG] Session oluşturuldu. Kullanıcı: 56789012345, Kart son 4 hane: 1111-2222-3333-4444
[2026-05-19 21:30:15] [WARN] Yüksek tutarlı transfer tespit edildi. IBAN: TR55 0006 4002 3456 7890 1234 56, Miktar: 85,000.00 TL, Kullanıcı telefon: 0543 987 65 43
[2026-05-19 21:30:18] [ERROR] 404 ERROR - Sayfa bulunamadı. İstek yapan kullanıcı TC: 78901234567, E-posta: mehmet.sahin@yahoo.com
[2026-05-19 21:30:21] [ERROR] Geçersiz ID ile işlem denemesi. Kullanıcı e-posta: ayse.demir@outlook.com, Telefon: 0505 555 44 33
[2026-05-19 21:30:24] [INFO] Yeni sipariş oluşturuldu. İletişim: 0532 111 22 33, mustafa.kaya@example.com
[2026-05-19 21:30:27] [INFO] Fatura kesildi. TC: 11111111111, Kart: 4444-5555-6666-7777
[2026-05-19 21:30:30] [INFO] Erişim sağlandı. Kullanıcı TC: 23456789012, IP: 192.168.1.42
[2026-05-19 21:30:33] [WARN] Yetkisiz erişim denemesi. Kullanıcı e-posta: ali.veli@gmail.com, IP: 10.0.0.17
[2026-05-19 21:30:36] [ERROR] Erişim engellendi. Geçersiz token. Kullanıcı telefon: 0532 123 45 67
```

### Consumer Çıktısı (Maskelenmiş Log)

Consumer, yukarıdaki satırları aşağıdaki gibi maskeler:

**[INFO] ve [WARN] logları gürültü filtresiyle düşürülür, sadece [ERROR] ve [DEBUG] işlenir:**

```
[PROCESSED] < [2026-05-19 21:30:06] [ERROR] Veritabanı bağlantı hatası. Kullanıcı TC: 12xxxxxxxx1 [TAGS:HATA] >
[PROCESSED] {~ [2026-05-19 21:30:12] [DEBUG] Session oluşturuldu. Kullanıcı: 56xxxxxxxx5 [TAGS:SISTEM] ~}
[PROCESSED] < [2026-05-19 21:30:18] [ERROR] 404 ERROR - Sayfa bulunamadı. İstek yapan kullanıcı TC: 78xxxxxxxx7, E-posta: m*****n@yahoo.com [TAGS:HATA] >
[PROCESSED] {~ [2026-05-19 21:30:24] [DEBUG] API çağrısı yapıldı. Kullanıcı: 43xxxxxxxx1 [TAGS:SISTEM] ~}
[PROCESSED] < [2026-05-19 21:30:30] [ERROR] Erişim engellendi. Geçersiz token. Kullanıcı telefon: 0532 xxx xx 67 [TAGS:HATA] >
```

**HTML Çıktısı** (`output/sys_admin/logs.html`):
Aynı maskelenmiş satırlar, renklendirilmiş HTML div elemanları olarak yazılır. Log seviyesine göre CSS sınıfları atanır (`info`, `warn`, `error`, `debug`).

```html
<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<title>Islenmis Loglar - Sys Admin</title>
<style>
body { font-family: monospace; background: #1e1e1e; color: #d4d4d4; }
.log-entry { border-bottom: 1px solid #333; padding: 8px 0; }
.timestamp { color: #569cd6; }
.info { color: #4ec9b0; }
.warn { color: #dcdcaa; }
.error { color: #f44747; }
</style>
</head>
<body>
<h1>Islenmis Log Kayitlari</h1>
<div id="logs">
<div class="log-entry info"><span class="timestamp">2026-05-19 21:30:00</span> - [INFO] Kullanıcı girişi başarılı. TC: [TC_KIMLIK_MASKED], E-posta: [EPOSTA_MASKED]</div>
<div class="log-entry warn"><span class="timestamp">2026-05-19 21:30:03</span> - [WARN] Ödeme hatası! Kart no: [KREDI_KARTI_MASKED], Telefon: [TELEFON_MASKED]</div>
<div class="log-entry error"><span class="timestamp">2026-05-19 21:30:06</span> - [ERROR] Veritabanı bağlantı hatası. Kullanıcı TC: [TC_KIMLIK_MASKED]</div>
</div>
</body>
</html>
```

**JSON Çıktısı** (`output/dev/logs.json`):
Her satır, timestamp ve level alanlarıyla zenginleştirilmiş bir JSON objesidir (JSON Lines formatı).

```json
{"timestamp": "2026-05-19 21:30:00", "message": "{ [INFO] Kullanıcı girişi başarılı. TC: 23xxxxxxxx2, E-posta: a*******z@gmail.com [TAGS:AUTH,SISTEM] }", "level": "INFO"}
{"timestamp": "2026-05-19 21:30:09", "message": "{ [INFO] Para transferi gerçekleştirildi. Kaynak IBAN: TR33 0006 1005 1978 6457 8413 26, Hedef SWIFT: AKBKTRIS, Miktar: 12,450.75 TL, İşlem yapan TC: 98xxxxxxxx9 [TAGS:FINANS] }", "level": "INFO"}
{"timestamp": "2026-05-19 21:30:27", "message": "{ [INFO] Fatura kesildi. TC: 11xxxxxxxx1, Kart: 4444 xxxx xxxx xxxx [TAGS:FINANS] }", "level": "INFO"}
```

> **Not:** JSON çıktısı yalnızca DEV (Geliştirici) rolüne ait `[INFO]` loglarını içerir. `[WARN]` ve `[ERROR]` logları güvenlik rolüne aittir ve CSV çıktısında yer alır.

**CSV Çıktısı** (`output/guvenlik/logs.csv`):
Timestamp, level ve message sütunlarından oluşan CSV formatı (CSV enjeksiyonuna karşı mesaj alanı quote içine alınır).

```csv
timestamp,level,message
"2026-05-19 21:30:03","WARN","< [WARN] Ödeme hatası! Kart no: 4532 xxxx xxxx xxxx, Telefon: 0532 xxx xx 67 [TAGS:FINANS,UYARI] >"
"2026-05-19 21:30:06","ERROR","< [ERROR] Veritabanı bağlantı hatası. Kullanıcı TC: 12xxxxxxxx1 [TAGS:HATA] >"
"2026-05-19 21:30:18","ERROR","< [ERROR] 404 ERROR - Sayfa bulunamadı. İstek yapan kullanıcı TC: 78xxxxxxxx7, E-posta: m*****n@yahoo.com [TAGS:HATA] >"
```

> **Not:** CSV çıktısı yalnızca GÜV (Güvenlik) rolüne ait `[WARN]` ve `[ERROR]` loglarını içerir.

**Metrik Raporu** (`output/metrics/metrics.txt`):
Her log satırı işlendiğinde güncellenen, canlı metrik raporu.

```
=== Metrik Raporu (2026-06-07 07:18:32) ===
Toplam islenen log: 16053
  INFO : 6911
  WARN : 3482
  ERROR: 4274
  DEBUG: 1386
  DIGER: 0
  Gurultu filtrelenen: 0
--- Etiket Dagilimi ---
  AUTH      : 4111
  FINANS    : 6261
  HATA      : 5665
  UYARI     : 710
  SISTEM    : 3006
  GONDERICI : 715
  TRANSACTION: 0
  KRITIK    : 0
  MESAJ     : 675
  TAGSIZ    : 694
  (Toplam etiket: 21837)
========================================
```

---

## 12. Geliştirme Notları

### Mevcut Durum

Proje, tüm özellikleri tamamlanmış ve çalışır durumdadır:
- ✅ Producer log üretimi (daemon thread + watchdog)
- ✅ Consumer kuyruk okuma ve handler zinciri
- ✅ 4 temel KVKK veri tipinin maskelenmesi (TC, KK, Telefon, E-posta)
- ✅ IBAN ve SWIFT/BIC kodlarının maskelenmesi
- ✅ Observer pattern ile konsol + HTML + JSON + CSV + metrik çıktısı
- ✅ HTML/JSON/CSV Çıktı Formatları — `HtmlLogObserver`, `JsonLogObserver`, `CsvLogObserver` ile implemente edildi
- ✅ Strategy Pattern Implementasyonu — Observer'lar içinde format stratejileri ile etkin
- ✅ Metrik Toplama — `MetricsObserver` ile implemente edildi (seviye bazında sayım)
- ✅ **Rol Bazlı Zenginleştirme** — [`RoleEnricherHandler`](consumer/handlers/role_enricher_handler.py) ile log seviyesine göre (`[DEBUG]`→SYS_YON, `[INFO]`→DEV, `[WARN]`/`[ERROR]`→GÜV) rol işaretçileri eklenir. Observer'lar yalnızca kendi rollerine ait logları çıktıya yazar (rol bazlı filtreleme).
- ✅ **Anahtar Kelime Etiketleme (Keyword Tagging)** — [`KeywordTaggerHandler`](consumer/handlers/keyword_tagger_handler.py) ile log içeriğindeki anahtar kelimelere göre otomatik etiketleme (AUTH, FINANS, HATA, UYARI, SISTEM, GONDERICI, TRANSACTION, KRITIK, MESAJ). Etiketler `[TAGS:AUTH,FINANS]` formatında log satırına eklenir, tüm çıktı formatlarında ve metrik raporunda görünür. [`MetricsObserver`](consumer/observer.py) etiket bazlı istatistik toplar.
- ✅ **Gürültü Filtresi (Noise Filter)** — [`NoiseFilterHandler`](consumer/handlers/noise_filter_handler.py) ile gereksiz/tekrarlayan log satırlarının filtrelenmesi. Desen bazlı (Docker/sistem gürültüleri) ve tekrarlayan mesaj bastırma (deduplication) olmak üzere 2 katmanlı filtreleme stratejisi. Ortam değişkenleriyle (`NOISE_FILTER_ENABLED`, `NOISE_FILTER_DEDUP_WINDOW`, `NOISE_FILTER_MAX_DUPLICATES`) yapılandırılabilir.
- ✅ **Stres Testi Scripti** — [`tests/stress_test.py`](tests/stress_test.py) ile 3 seviyeli (LIGHT: 1K, MEDIUM: 5K, HEAVY: 10K) yük testi. Consumer performansı, çıktı formatları ve metrik doğrulaması. JSON + TXT rapor çıktısı. Ortam değişkenleriyle (`STRESS_TEST_LEVELS`, `STRESS_TEST_QUICK`) yapılandırılabilir.
- ✅ Docker Compose ile çalıştırma

### Geliştirme Önerileri

1. **Mesaj Kuyruğu Entegrasyonu**: Dosya tabanlı kuyruk yerine RabbitMQ veya Kafka gibi bir mesaj kuyruğu sistemi eklenerek ölçeklenebilirlik artırılabilir.
2. **Web Arayüzü**: Maskelenmiş logları görselleştiren bir web dashboard eklenebilir.
3. **Yeni Handler'lar**: Adres, IP adresi, coğrafi konum gibi ek KVKK veri tipleri için yeni handler'lar yazılabilir.
4. **Test Altyapısı**: Birim testleri (unittest/pytest) ve entegrasyon testleri eklenebilir.
5. **CI/CD Pipeline**: GitHub Actions veya benzeri bir CI/CD pipeline'ı ile otomatik test ve deploy süreci oluşturulabilir.
6. **Yapılandırma Yönetimi**: Observer'ların etkin/devre dışı bırakılması için ortam değişkeni tabanlı yapılandırma eklenebilir.

---

## Gürültü Filtresi — İmplementasyon Raporu

### Yapılan Değişiklikler

| Dosya | İşlem | Açıklama |
|-------|-------|----------|
| `consumer/handlers/noise_filter_handler.py` | YENİ | NoiseFilterHandler sınıfı (2 katmanlı filtreleme) |
| `consumer/log_processor.py` | DEĞİŞİKLİK | Zincire NoiseFilterHandler eklendi, boş string handling, ortam değişkeni okuma |
| `consumer/observer.py` | DEĞİŞİKLİK | LogObserver.on_noise_filtered() hook'u, MetricsObserver filtrelenen sayacı |
| `docker-compose.yml` | DEĞİŞİKLİK | 3 yeni ortam değişkeni eklendi |
| `README.md` | DEĞİŞİKLİK | Dokümantasyon güncellendi |

### Filtreleme Stratejileri

| Strateji | Varsayılan | Açıklama |
|----------|------------|----------|
| Desen Bazlı | Docker desenleri | `healthcheck`, `ping`, `heartbeat` gibi Docker/sistem gürültülerini filtreler |
| Dedup | Açık (60sn/5 tekrar) | Aynı mesajın 60 saniye içinde 5'ten fazla tekrarını bastırır |

### Doğrulama Sonuçları

| Test | Sonuç |
|------|-------|
| docker-compose up --build | ✅ Başarılı |
| Producer log üretimi | ✅ Çalışıyor |
| Consumer log işleme | ✅ Çalışıyor |
| Metrik raporunda filtrelenen sayısı | ✅ Görünüyor |
| Hata/exception | ✅ Yok |
| Geriye dönük uyumluluk (`enabled=false`) | ✅ Doğrulandı |

---

## 13. Stres Testi — İmplementasyon Raporu

### Yapılan Değişiklikler

| Dosya | İşlem | Açıklama |
|-------|-------|----------|
| `tests/stress_test.py` | YENİ | 3 seviyeli stres testi scripti (LIGHT: 1K, MEDIUM: 5K, HEAVY: 10K) |
| `tests/__init__.py` | YENİ | Test paketi Python işaretçisi |
| `consumer/Dockerfile` | DEĞİŞİKLİK | `COPY producer/ /app/producer/`, `COPY tests/ /app/tests/`, `ENV PYTHONPATH=/app` eklendi |
| `docker-compose.yml` | DEĞİŞİKLİK | `STRESS_TEST_LEVELS` ve `STRESS_TEST_QUICK` ortam değişkenleri eklendi |
| `README.md` | DEĞİŞİKLİK | Stres testi dokümantasyonu eklendi |

### Mimari

Stres testi, Consumer konteyneri içinde çalışacak şekilde tasarlanmıştır. Producer'dan bağımsız olarak doğrudan `log_queue.txt` kuyruk dosyasına yüksek hacimli log satırları enjekte eder ve Consumer'ın bu yük altındaki davranışını ölçer.

```
┌──────────────────────────────────────────────────────────┐
│               Consumer Konteyneri                        │
│                                                          │
│  ┌──────────────────┐     ┌─────────────────────────┐   │
│  │ stress_test.py   │────▶│ log_queue.txt           │   │
│  │ (log enjekte eder)│     │ (kuyruk dosyası)        │   │
│  └──────────────────┘     └──────────┬──────────────┘   │
│                                      │                  │
│  ┌──────────────────┐               ▼                  │
│  │ log_processor.py │◄──── (poll: 1sn)                  │
│  │ (Handler Chain)  │────▶ Observer'lar                │
│  └──────────────────┘     └──────────┬──────────────┘   │
│                                      │                  │
│                               ┌──────┴──────┐          │
│                               │ output/     │          │
│                               │ metrics.txt  │          │
│                               └─────────────┘          │
└──────────────────────────────────────────────────────────┘
```

### Test Seviyeleri

| Seviye | Log Sayısı | Amaç | Beklenen Süre |
|--------|-----------|------|--------------|
| **LIGHT** | 1.000 | Temel işlevsellik ve hız testi | ~10-30 sn |
| **MEDIUM** | 5.000 | Orta ölçekli yük, gürültü filtresi performansı | ~30-120 sn |
| **HEAVY** | 10.000 | Yüksek yük, stabilite testi | ~60-300 sn |

### Doğrulama Kriterleri (V1-V8)

| Kriter | Açıklama | Tür |
|--------|----------|-----|
| **V1** | Log kaybı olmamalı (gönderilen = işlenen) | Doğruluk |
| **V2** | HTML çıktısı (`output/sys_admin/logs.html`) var olmalı | Çıktı |
| **V3** | JSON çıktısı (`output/dev/logs.json`) var olmalı | Çıktı |
| **V4** | CSV çıktısı (`output/guvenlik/logs.csv`) var olmalı | Çıktı |
| **V5** | Metrik raporu (`output/metrics/metrics.txt`) var olmalı | Çıktı |
| **V6** | İşlem hızı (throughput) = toplam_log / süre >= 10 log/sn | Performans |
| **V7** | Consumer çökmemeli, beklenmeyen hata/exception olmamalı | Stabilite |
| **V8** | Tüm handler'lar en az 1 kez çağrılmış olmalı | Kapsam |

### Kullanım

```bash
# Consumer konteynerine bağlanın
docker exec -it log_consumer sh

# Tüm seviyeleri çalıştır (LIGHT + MEDIUM + HEAVY)
python tests/stress_test.py

# Sadece LIGHT test (hızlı)
python tests/stress_test.py --quick

# Belirli seviyeler
python tests/stress_test.py --levels LIGHT,MEDIUM

# Özel yapılandırma
python tests/stress_test.py --queue-file /shared/logs/log_queue.txt --output-dir /shared/logs/output
```

### Rapor Çıktıları

Test tamamlandığında, `output_dir` altında iki rapor dosyası oluşturulur:

| Dosya | Format | Açıklama |
|-------|--------|----------|
| `stress_test_report.json` | JSON | Makine tarafından okunabilir, tüm metrikler ve doğrulama sonuçları |
| `stress_test_report.txt` | Düz Metin | İnsan tarafından okunabilir, formatlanmış özet rapor |

### Örnek Rapor

```
╔═══════════════════════════════════════════════════════════╗
║           STRES TESTI RAPORU - 2026-05-20 18:00:00       ║
╚═══════════════════════════════════════════════════════════╝

Test Seviyesi: LIGHT (1000 log)
Sure: 12.45 saniye
Throughput: 80.32 log/saniye

Dogrulama:
  ✅ V1 - Log kaybi yok (gonderilen: 1000, islenen: 1000)
  ✅ V2 - HTML ciktisi mevcut
  ✅ V3 - JSON ciktisi mevcut
  ✅ V4 - CSV ciktisi mevcut
  ✅ V5 - Metrik raporu mevcut
  ✅ V6 - Threshold: 80.32 >= 10.00 log/sn
  ✅ V7 - Consumer hatasiz calisti
  ✅ V8 - Tum handler'lar en az 1 kez cagrildi

Sonuc: BASARILI
```

### Ortam Değişkenleri

| Değişken | Varsayılan | Açıklama |
|----------|-----------|----------|
| `QUEUE_FILE` | `/shared/logs/log_queue.txt` | Kuyruk dosyası yolu |
| `OUTPUT_DIR` | `/shared/logs/output` | Consumer çıktı dizini |
| `STRESS_TEST_LEVELS` | `LIGHT,MEDIUM,HEAVY` | Virgülle ayrılmış test seviyeleri |
| `STRESS_TEST_QUICK` | `0` | `1` ise sadece LIGHT test çalışır |

---

## 14. Lisans / İletişim

Bu proje, eğitim ve demonstrasyon amaçlı geliştirilmiştir. KVKK uyumlu log yönetimi konseptini göstermek için tasarlanmıştır.

- **Proje Sahibi**: Docker Odev
- **Amaç**: KVKK Uyumlu Docker Log Üretim ve İşleme Sistemi
- **Kullanılan Teknolojiler**: Python 3.11, Docker, Docker Compose, Watchdog

---

*Bu README, proje kaynak kodları ve mimari analizi temel alınarak otomatik oluşturulmuştur. Son güncelleme: Mayıs 2026.*
