# Docker Log İşleme Sistemi - Detaylı Mimari Plan

## 1. Proje Genel Bakış

İki Docker konteynerinden oluşan, paylaşımlı volume üzerinden haberleşen bir log üretim ve işleme sistemidir. Producer konteyneri hassas veri içeren loglar üretir, Consumer konteyneri bu logları KVKK uyumlu hale getirip rol bazlı formatlarda çıktı üretir.

---

## 2. Sistem Mimarisi

```mermaid
flowchart TD
    subgraph Docker_Environment
        direction LR
        P[Producer Container - Python]
        C[Consumer Container - Python]
        SV[Shared Volume - /shared/logs]

        P -->|raw logs| RAW[raw_logs.jsonl]
        RAW -->|watchdog| C
        C -->|SYS YON| SYS[output/sys_admin/*.html]
        C -->|DEV| DEV_O[output/dev/*.json]
        C -->|GUV| GUV_O[output/guvenlik/*.csv]
        C -->|metrics| MET[output/metrics/*.json]
        SV --> RAW
    end
```

---

## 3. Dizin Yapısı

```
dockerOdev/
├── docker-compose.yml
├── README.md
├── producer/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── src/
│       ├── __init__.py
│       ├── main.py                    # Giriş noktası, sürekli log üretimi
│       ├── log_generator.py           # Rastgele log üretici
│       ├── data_templates.py          # TC No, CC, e-posta, IBAN, SWIFT şablonları
│       └── models.py                  # Log veri modeli (dataclass)
├── consumer/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── src/
│       ├── __init__.py
│       ├── main.py                    # Giriş noktası, watchdog + işleme döngüsü
│       ├── watchdog_observer.py       # Observer Pattern - dosya izleme
│       ├── log_processor.py           # Ana işlem orkestratörü (Chain of Responsibility)
│       ├── filters/
│       │   ├── __init__.py
│       │   ├── kvkk_filter.py         # KVKK Filtre Modülü (Chain 1)
│       │   └── noise_filter.py        # Gereksiz log temizleme (Chain 4)
│       ├── enrichers/
│       │   ├── __init__.py
│       │   ├── role_enricher.py       # Rol Bazlı İşaretleme (Chain 2)
│       │   └── keyword_tagger.py      # Anahtar kelime etiketleme
│       ├── formatters/
│       │   ├── __init__.py
│       │   ├── formatter_strategy.py  # Strategy Pattern arayüzü
│       │   ├── html_formatter.py      # SYS YÖN -> .html
│       │   ├── csv_formatter.py       # GÜV -> .csv
│       │   └── json_formatter.py      # DEV -> .json
│       └── performance/
│           ├── __init__.py
│           └── metrics_collector.py   # Metrik toplama ve raporlama
├── shared/
│   └── logs/                          # Docker volume mount noktası
│       ├── raw_logs.jsonl
│       └── output/
│           ├── sys_admin/
│           ├── dev/
│           ├── guvenlik/
│           └── metrics/
├── tests/
│   ├── stress_test.py                 # Stres testi scripti
│   └── test_modules.py                # Birim testler
└── plans/
    └── detayli-plan.md
```

---

## 4. Docker Mimarisi

```mermaid
flowchart LR
    subgraph Docker Compose
        P[Producer Service]
        C[Consumer Service]
        V[Shared Volume - shared_logs]
    end

    P -->|mount| V
    C -->|mount| V
    V -->|raw_logs.jsonl| P
    V -->|raw_logs.jsonl| C
```

### docker-compose.yml Yapısı

- **Servis 1 (producer):** `producer/` dizininden build edilir, `shared/logs` volume'üne yazar
- **Servis 2 (consumer):** `consumer/` dizininden build edilir, aynı volume'ü okur ve işler
- **Volume:** `shared_logs` adında named volume, iki konteyner arasında paylaşılır
- **Network:** Varsayılan bridge network yeterlidir

---

## 5. Producer Konteyneri Detayları

### Sorumluluk
Sürekli olarak (belli aralıklarla) hassas veri içeren log kayıtları üretmek ve `shared/logs/raw_logs.jsonl` dosyasına satır satır JSON olarak eklemek.

### Üretilecek Log Tipleri
| Log Tipi | Açıklama | Hassas Veri İçeriği |
|---|---|---|
| `LOGIN` | Kullanıcı girişi | TC Kimlik No, e-posta |
| `TRANSACTION` | Finansal işlem | IBAN, SWIFT, MİKTAR, kredi kartı |
| `ERROR` | Hata logu | E-posta, hata kodu (404, geçersiz ID) |
| `SYSTEM` | Sistem olayı | IP, e-posta |
| `DOCKER_WARNING` | Docker uyarısı | Hassas veri içermez (temizlenecek) |

### Örnek Raw Log Formatı
```json
{"timestamp": "2026-05-19T12:00:00", "type": "LOGIN", "user": "ali@example.com", "tc_no": "12345678901", "ip": "192.168.1.1", "message": "Kullanici giris yapti"}
{"timestamp": "2026-05-19T12:00:01", "type": "TRANSACTION", "iban": "TR330006100519786457841326", "swift": "AKBKTRIS", "amount": 15000.50, "credit_card": "5235123456789012", "message": "Para transferi gerceklesti"}
{"timestamp": "2026-05-19T12:00:02", "type": "ERROR", "code": "404", "user": "veli@example.com", "message": "gecersiz ID: 99999"}
{"timestamp": "2026-05-19T12:00:03", "type": "DOCKER_WARNING", "message": "WARNING: IPv4 forwarding is disabled. Networking will not work."}
```

---

## 6. Consumer Konteyneri Detayları (Ana İşlem Hattı)

### İşlem Zinciri (Chain of Responsibility Pattern)

```mermaid
flowchart TD
    RAW[Raw Log] --> F1[KVKK Filter]
    F1 --> F2[Keyword Tagger]
    F2 --> F3[Role Enricher]
    F3 --> F4[Noise Filter]
    F4 -->|Temiz log| STRAT[Formatter Strategy]
    F4 -->|Gereksiz log| DROP[Dropped]

    STRAT -->|SYS YON| HTML[HTML Formatter]
    STRAT -->|DEV| JSON[JSON Formatter]
    STRAT -->|GUV| CSV[CSV Formatter]

    HTML --> OUT_SYS[output/sys_admin/]
    JSON --> OUT_DEV[output/dev/]
    CSV --> OUT_GUV[output/guvenlik/]
```

### 6.1 KVKK Filtre Modülü (Filtreleme)

Regex bazlı maskeleme yapar:

| Hassas Veri | Regex Deseni | Maskelenmiş Format |
|---|---|---|
| TC Kimlik No | `\b\d{11}\b` | `12xxxxxxxxx` (ilk 2 + 9 x) |
| Kredi Kartı | `\b\d{13,19}\b` | `5235 xxxxxx xxxx` (ilk 4 + maskeli) |
| E-posta | `[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}` | `a***@example.com` (ilk harf + ***@domain) |
| IBAN | `TR\d{22,24}` | `TR33 xxxxxx xxxxxx xxxx` (ilk 4 + maskeli) |
| SWIFT | `[A-Z]{6}[A-Z0-9]{2,5}` | `AKBKXXXX` (ilk 4 + XXXX) |

### 6.2 Rol Bazlı Zenginleştirme (Zenginleştirme)

Her log kaydına `role` alanı eklenir ve log içeriği işaretçilerle zenginleştirilir:

| Rol | İşaretleyici Format | Çıktı Formatı |
|---|---|---|
| SYS YÖN | `{~ içerik ~}` | `.html` |
| GÜV | `< içerik >` | `.csv` |
| DEV | `{ içerik }` | `.json` |

Role atama mantığı:
- **SYS YÖN:** `type=SYSTEM`, `type=DOCKER_WARNING` → sistem yönetimi logları
- **GÜV:** `type=LOGIN`, `type=ERROR` → güvenlik logları
- **DEV:** `type=TRANSACTION`, genel kod hataları → geliştirici logları

### 6.3 Çıktı Biçimlendirme (Strategy Pattern)

```mermaid
classDiagram
    class FormatterStrategy {
        <<interface>>
        +format(log: dict) str
        +get_extension() str
    }

    class HtmlFormatter {
        +format(log: dict) str
        +get_extension() str
    }

    class CsvFormatter {
        +format(log: dict) str
        +get_extension() str
    }

    class JsonFormatter {
        +format(log: dict) str
        +get_extension() str
    }

    FormatterStrategy <|.. HtmlFormatter
    FormatterStrategy <|.. CsvFormatter
    FormatterStrategy <|.. JsonFormatter

    class FormatterContext {
        -strategy: FormatterStrategy
        +set_strategy(strategy: FormatterStrategy)
        +execute_format(log: dict) str
    }

    FormatterContext o-- FormatterStrategy
```

### 6.4 Gereksiz Log Temizleme (Performans)

- Docker'ın kendi uyarı/warning logları (`WARNING:` içerenler)
- Boş veya anlamsız loglar
- Sistemin kendi işleyişiyle ilgisi olmayan loglar

Temizleme sonrası metrik toplanır:
- **Toplam işlenen log:** N
- **Atılan log:** M
- **Temizleme oranı:** (M/N) * 100
- **İşlem süresi:** ms cinsinden

---

## 7. Design Pattern Uygulamaları

### 7.1 Strategy Pattern — Çıktı Formatlama
**Dosya:** [`consumer/src/formatters/formatter_strategy.py`](consumer/src/formatters/formatter_strategy.py)
- `FormatterStrategy` soyut sınıfı
- `HtmlFormatter`, `CsvFormatter`, `JsonFormatter` somut sınıfları
- `FormatterContext` sınıfı runtime'da strateji seçimi yapar

### 7.2 Chain of Responsibility Pattern — İşlem Hattı
**Dosya:** [`consumer/src/log_processor.py`](consumer/src/log_processor.py)
- `BaseHandler` soyut sınıfı
- `KvkkFilterHandler` → `KeywordTaggerHandler` → `RoleEnricherHandler` → `NoiseFilterHandler` zinciri
- Her handler log'u işler ve bir sonrakine iletir (veya `NoiseFilterHandler`'da zinciri kırar)

### 7.3 Observer Pattern — Dosya İzleme
**Dosya:** [`consumer/src/watchdog_observer.py`](consumer/src/watchdog_observer.py)
- `watchdog` kütüphanesi kullanılarak `raw_logs.jsonl` dosyasındaki değişiklikler izlenir
- Yeni log satırları eklendiğinde `LogProcessor` tetiklenir
- `Subject` (dosya) → `Observer` (LogProcessor) ilişkisi

---

## 8. Anahtar Kelime Bazlı Etiketleme

LLM kullanılmaz, basit anahtar kelime eşleştirme ile etiketleme:

| Anahtar Kelime | Etiket |
|---|---|
| `giris`, `login`, `auth` | `AUTH` |
| `transfer`, `ödeme`, `payment`, `IBAN` | `FINANS` |
| `hata`, `error`, `404`, `gecersiz` | `HATA` |
| `warning`, `WARNING` | `UYARI` |
| `sistem`, `system`, `başlat`, `start` | `SISTEM` |

Etiketler `tags: ["AUTH", "FINANS"]` şeklinde log kaydına eklenir.

---

## 9. Stres Testi ve Performans Kanıtı

### Stres Testi Scripti ([`tests/stress_test.py`](tests/stress_test.py))
- 1000, 5000, 10000 log üretir
- Consumer'ın işlem süresini ölçer
- Temizlenen log sayısını ve oranını raporlar
- Sonuçları `shared/logs/output/metrics/` altına kaydeder

### Performans Metrik Raporu
```json
{
  "test_run": "2026-05-19T12:00:00",
  "total_logs": 10000,
  "processed_logs": 8500,
  "dropped_logs": 1500,
  "drop_ratio": 0.15,
  "processing_time_ms": 2340,
  "avg_time_per_log_ms": 0.275
}
```

---

## 10. Teknoloji Seçimleri

| Bileşen | Teknoloji | Gerekçe |
|---|---|---|
| Dil | Python 3.11+ | Metin işleme, regex, Docker uyumu |
| Container | Docker + Docker Compose | Ödev gereksinimi |
| Dosya İzleme | watchdog | Observer Pattern uygulaması |
| Veri Formatı | JSON Lines (.jsonl) | Streaming okuma/yazma, satır bazlı işlem |
| Regex | Python `re` modülü | KVKK maskeleme |
| Test | Python `unittest` / `pytest` | Birim ve stres testleri |

---

## 11. Uygulama Sırası (Execution Order)

Bu sıralama, birbirine bağımlılıkları göz önünde bulundurarak en verimli geliştirme akışını sağlar:

```
Adım 1:  Proje dizin yapısı + docker-compose.yml
Adım 2:  Dockerfile'lar (producer + consumer)
Adım 3:  Producer: data_templates.py + models.py
Adım 4:  Producer: log_generator.py + main.py
Adım 5:  Consumer: KVKK Filter Modülü
Adım 6:  Consumer: Keyword Tagger Modülü
Adım 7:  Consumer: Role Enricher Modülü
Adım 8:  Consumer: Formatter Strategy Pattern (HTML/CSV/JSON)
Adım 9:  Consumer: Noise Filter (Performans Modülü)
Adım 10: Consumer: log_processor.py (Chain of Responsibility birleştirme)
Adım 11: Consumer: watchdog_observer.py (Observer Pattern)
Adım 12: Consumer: main.py + metrics_collector.py
Adım 13: Stres testi scripti
Adım 14: README.md + dokümantasyon
```

---

## 12. Beklenen Çıktılar

Proje çalıştırıldığında (`docker-compose up`):

1. **Producer** her 2-5 saniyede bir rastgele log üretir → `shared/logs/raw_logs.jsonl`
2. **Consumer** yeni logları algılar, işler ve:
   - `shared/logs/output/sys_admin/` altına HTML dosyaları
   - `shared/logs/output/dev/` altına JSON dosyaları
   - `shared/logs/output/guvenlik/` altına CSV dosyaları
   - `shared/logs/output/metrics/` altına performans metrikleri yazar
3. Hassas veriler maskelenmiş halde çıktıya yansır
4. Gereksiz Docker logları temizlenmiş olur
5. Stres testi ile performans iyileşmesi kanıtlanır
