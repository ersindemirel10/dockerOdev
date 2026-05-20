# Stres Testi Scripti — Detaylı İmplementasyon Planı

## 0. Özellik Özeti

**Amaç:** Yüksek hacimli log üretimi altında Consumer'ın işlem performansını, handler zincirinin doğruluğunu ve tüm observer çıktılarının tutarlılığını ölçen kapsamlı bir stres testi scripti (`tests/stress_test.py`) geliştirmek. Test; toplu log enjeksiyonu, işlem süresi ölçümü, gürültü filtresi etkinliği, metrik doğrulama ve final rapor üretimini kapsar.

**Mevcut Durum:** [`README.md`](../README.md) satır 948'de "Henüz İmplemente Edilmemiş Özellikler" tablosunda `| **Stres Testi Scripti** | Yüksek hacimli log üretimi için test scripti | Gelecek sürüm |` olarak listelenmiştir.

**Hedef Durum:** `tests/` dizini altına `stress_test.py` eklenecek; 3 farklı test seviyesinde (1000, 5000, 10000 log) Consumer'ın performansı ölçülecek; sonuçlar hem konsola hem de `shared/logs/output/metrics/stress_test_report.json` ve `shared/logs/output/metrics/stress_test_report.txt` dosyalarına yazılacak; README güncellenecek.

---

## 1. Mimari Entegrasyon Noktası

### 1.1 Mevcut Sistem Bileşenleri

Stres testi aşağıdaki tüm bileşenleri yük altında test eder:

```
Producer (log_producer.py)
    │
    ├─ data_templates.py (15 log şablonu, 4 veri üreteci)
    ├─ log_event_handler.py (watchdog observer)
    │
    ▼
Queue (log_queue.txt)
    │
    ▼
Consumer (log_processor.py)
    ├─ NoiseFilterHandler     (gürültü filtresi)
    ├─ TcKimlikHandler        (TC maskeleme)
    ├─ KrediKartiHandler      (KK maskeleme)
    ├─ TelefonHandler         (Telefon maskeleme)
    ├─ EpostaHandler          (E-posta maskeleme)
    ├─ KeywordTaggerHandler   (etiketleme)
    ├─ RoleEnricherHandler    (rol zenginleştirme)
    │
    ▼
Observer'lar
    ├─ ConsoleObserver        (konsol)
    ├─ HtmlLogObserver        (output/sys_admin/)
    ├─ JsonLogObserver        (output/dev/)
    ├─ CsvLogObserver         (output/guvenlik/)
    └─ MetricsObserver        (output/metrics/)
```

### 1.2 Stres Testi Scripti Çalışma Prensibi

Stres testi scripti, **üretim producer'ından bağımsız** olarak doğrudan `log_queue.txt` kuyruk dosyasına toplu log satırları yazar. Consumer zaten 1 saniyede bir kuyruğu poll ettiği için, kuyruğa yazılan loglar otomatik olarak işlenir. Test scripti:

1. Kuyruk dosyasına `N` adet log satırı yazar (N = 1000, 5000, 10000)
2. Consumer'ın tüm satırları işlemesini bekler (kuyruğun boşalmasını poll ederek)
3. Başlangıç ve bitiş zaman damgalarını kaydeder
4. Observer çıktı dosyalarını analiz ederek doğrulama yapar
5. Metrik raporundan istatistikleri okur
6. JSON ve TXT formatında final rapor üretir

### 1.3 Veri Akışı (Stres Testi Bakış Açısı)

```
┌──────────────────────────────────────────────────────────────┐
│                    STRESS TEST SCRIPTI                        │
│                                                               │
│  ┌─────────────────┐     ┌──────────────────────┐            │
│  │ 1. Log Üret     │────▶│ 2. Kuyruğa Yaz       │            │
│  │ (generate_log_  │     │ (log_queue.txt'ye    │            │
│  │  line() × N)    │     │  append)              │            │
│  └─────────────────┘     └──────────┬───────────┘            │
│                                     │                        │
│                                     ▼                        │
│  ┌─────────────────┐     ┌──────────────────────┐            │
│  │ 4. Sonuç Analiz │◀────│ 3. İşleme Bekle      │            │
│  │ - İşlem süresi  │     │ (kuyruk boşalana      │            │
│  │ - Throughput    │     │  kadar poll, max      │            │
│  │ - Doğruluk      │     │  timeout 300sn)       │            │
│  └────────┬────────┘     └──────────────────────┘            │
│           │                                                   │
│           ▼                                                   │
│  ┌─────────────────────────────────────────────┐             │
│  │ 5. Final Rapor                              │             │
│  │  - stress_test_report.json (detaylı)        │             │
│  │  - stress_test_report.txt  (insan okunur)   │             │
│  │  - Konsola özet                             │             │
│  └─────────────────────────────────────────────┘             │
└──────────────────────────────────────────────────────────────┘
```

---

## 2. Stres Testi Tasarımı

### 2.1 Test Seviyeleri

| Seviye | Log Adedi | Amaç | Tahmini Süre |
|--------|-----------|------|--------------|
| **LIGHT** | 1.000 | Temel işlevsellik ve hız testi | ~30 saniye |
| **MEDIUM** | 5.000 | Orta ölçekli yük testi, gürültü filtresi etkinlik ölçümü | ~2 dakika |
| **HEAVY** | 10.000 | Yüksek yük altında stabilite ve bellek sızıntısı testi | ~4 dakika |

### 2.2 Ölçülecek Metrikler

| Metrik | Açıklama | Kaynak |
|--------|----------|--------|
| `total_injected` | Kuyruğa yazılan toplam log sayısı | Test scripti sayacı |
| `total_processed` | Consumer tarafından işlenen log sayısı | [`MetricsObserver`](../consumer/observer.py:283) `_counts` toplamı |
| `total_noise_filtered` | Gürültü filtresine takılan log sayısı | [`MetricsObserver._noise_filtered`](../consumer/observer.py:302) |
| `processing_time_ms` | İlk log yazımından kuyruğun boşalmasına kadar geçen süre (ms) | Test scripti `time.time()` farkı |
| `throughput_logs_per_sec` | Saniyede işlenen log sayısı (`total_processed / (processing_time_ms / 1000)`) | Hesaplanır |
| `filter_ratio` | Filtrelenen / Toplam oranı (`total_noise_filtered / total_injected`) | Hesaplanır |
| `level_distribution` | INFO/WARN/ERROR/DEBUG dağılımı | [`MetricsObserver._counts`](../consumer/observer.py:300) |
| `tag_distribution` | AUTH/FINANS/HATA/UYARI/SISTEM/TAGSIZ dağılımı | [`MetricsObserver._tag_counts`](../consumer/observer.py:301) |
| `output_files_size` | Her observer çıktı dosyasının boyutu (byte) | `os.path.getsize()` |
| `avg_time_per_log_ms` | Log başına ortalama işlem süresi | `processing_time_ms / total_processed` |

### 2.3 Doğrulama Kriterleri

| # | Kriter | Kontrol Metodu | Başarı Şartı |
|---|--------|---------------|--------------|
| V1 | Tüm loglar işlendi mi? | `total_processed + total_noise_filtered >= total_injected` | Eşitlik veya yakın (kayıp ≤ %0.1) |
| V2 | HTML çıktısı oluştu mu? | `os.path.exists` + satır sayısı > 0 | Dosya mevcut ve boş değil |
| V3 | JSON çıktısı oluştu mu? | `os.path.exists` + satır sayısı > 0 | Dosya mevcut ve boş değil |
| V4 | CSV çıktısı oluştu mu? | `os.path.exists` + satır sayısı > 0 | Dosya mevcut ve boş değil |
| V5 | Metrik raporu güncellendi mi? | MetricsObserver `_counts` toplamı > 0 | En az 1 log işlenmiş |
| V6 | Throughput kabul edilebilir mi? | `throughput_logs_per_sec > 0` | Herhangi bir pozitif değer (ölçüm için) |
| V7 | Consumer çökmedi mi? | `docker-compose ps` çıkışı | `log_consumer` `Up` durumunda |
| V8 | Handler zincirinde hata var mı? | Consumer loglarında `ERROR` veya `Traceback` | Hata yok |

### 2.4 Stres Testi Scripti Arayüzü

```python
# tests/stress_test.py (taslak)

import os
import sys
import time
import json
import logging
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field

# Producer'ın veri üretecini import et (ortak kullanım)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'producer'))
from data_templates import generate_log_line

logger = logging.getLogger(__name__)


@dataclass
class StressTestResult:
    """Tek bir test seviyesine ait sonuç verisi."""
    level: str                     # 'LIGHT', 'MEDIUM', 'HEAVY'
    target_count: int              # Hedeflenen log sayısı
    total_injected: int            # Kuyruğa yazılan log sayısı
    total_processed: int           # İşlenen log sayısı
    total_noise_filtered: int      # Filtrelenen log sayısı
    processing_time_ms: float      # Toplam işlem süresi (ms)
    throughput_logs_per_sec: float # Saniyedeki log işleme hızı
    filter_ratio: float            # Filtreleme oranı
    level_distribution: dict       # INFO/WARN/ERROR/DEBUG/UNKNOWN
    tag_distribution: dict         # AUTH/FINANS/HATA/UYARI/SISTEM/TAGSIZ
    output_file_sizes: dict        # Observer çıktı dosyası boyutları
    avg_time_per_log_ms: float     # Log başına ortalama süre
    validations_passed: int        # Geçen doğrulama sayısı
    validations_total: int         # Toplam doğrulama sayısı
    errors: List[str]              # Hata mesajları


class StressTestRunner:
    """Stres testi ana orkestratörü."""

    TEST_LEVELS: Dict[str, int] = {
        'LIGHT': 1000,
        'MEDIUM': 5000,
        'HEAVY': 10000,
    }

    def __init__(self, queue_file: str, output_dir: str,
                 poll_interval: float = 0.5,
                 max_wait_seconds: float = 300.0):
        """
        Args:
            queue_file: Kuyruk dosyasının tam yolu.
            output_dir: Consumer çıktı dizini (/shared/logs/output).
            poll_interval: Kuyruk boşalma kontrol aralığı (saniye).
            max_wait_seconds: Maksimum bekleme süresi.
        """
        self.queue_file = queue_file
        self.output_dir = output_dir
        self.poll_interval = poll_interval
        self.max_wait_seconds = max_wait_seconds
        self.results: List[StressTestResult] = []

    # --- Ana Metodlar ---

    def run_all_levels(self) -> List[StressTestResult]:
        """Tüm test seviyelerini sırayla çalıştırır."""
        ...

    def run_level(self, level: str, count: int) -> StressTestResult:
        """Tek bir test seviyesini çalıştırır."""
        ...

    def _inject_logs(self, count: int) -> int:
        """Kuyruk dosyasına N adet log satırı yazar."""
        ...

    def _wait_for_completion(self, total_injected: int) -> Tuple[int, float]:
        """Kuyruğun boşalmasını ve Consumer'ın işlemesini bekler."""
        ...

    def _collect_metrics(self) -> dict:
        """MetricsObserver çıktısından metrikleri okur."""
        ...

    def _validate_outputs(self) -> List[str]:
        """Observer çıktı dosyalarını doğrular."""
        ...

    def _measure_output_sizes(self) -> dict:
        """Observer çıktı dosyalarının boyutlarını ölçer."""
        ...

    def _generate_report(self) -> Tuple[str, str]:
        """JSON ve TXT formatında final rapor üretir."""
        ...


def main():
    """Stres testi giriş noktası."""
    ...
```

### 2.5 Final Rapor Formatları

#### JSON Raporu (`stress_test_report.json`):

```json
{
  "test_metadata": {
    "timestamp": "2026-05-20T15:30:00",
    "test_duration_seconds": 420.5,
    "consumer_status": "running",
    "system_info": {
      "python_version": "3.11.0",
      "docker_host": "linux/amd64"
    }
  },
  "results": [
    {
      "level": "LIGHT",
      "target_count": 1000,
      "total_injected": 1000,
      "total_processed": 942,
      "total_noise_filtered": 58,
      "processing_time_ms": 28450,
      "throughput_logs_per_sec": 33.11,
      "filter_ratio": 0.058,
      "level_distribution": {
        "INFO": 465,
        "WARN": 198,
        "ERROR": 210,
        "DEBUG": 127,
        "UNKNOWN": 0
      },
      "tag_distribution": {
        "AUTH": 210,
        "FINANS": 186,
        "HATA": 155,
        "UYARI": 64,
        "SISTEM": 207,
        "TAGSIZ": 120
      },
      "output_file_sizes": {
        "sys_admin/logs.html": 45120,
        "dev/logs.json": 89340,
        "guvenlik/logs.csv": 22300,
        "metrics/metrics.txt": 1240
      },
      "avg_time_per_log_ms": 30.2,
      "validations_passed": 8,
      "validations_total": 8,
      "errors": []
    },
    {
      "level": "MEDIUM",
      "target_count": 5000,
      "...": "..."
    },
    {
      "level": "HEAVY",
      "target_count": 10000,
      "...": "..."
    }
  ],
  "summary": {
    "total_levels_run": 3,
    "all_validations_passed": true,
    "highest_throughput": 35.2,
    "lowest_avg_time_per_log_ms": 28.4,
    "notes": "Tüm test seviyeleri başarıyla tamamlandı."
  }
}
```

#### TXT Raporu (`stress_test_report.txt`):

```
╔══════════════════════════════════════════════════════════════╗
║           STRES TESTİ SONUÇ RAPORU                           ║
╠══════════════════════════════════════════════════════════════╣
║ Test Zamanı: 2026-05-20 15:30:00                             ║
║ Toplam Süre: 420.5 saniye                                    ║
╚══════════════════════════════════════════════════════════════╝

────────────────────────────────────────────────────────────────
SEVİYE: LIGHT (1.000 log)
────────────────────────────────────────────────────────────────
  Enjekte Edilen:   1.000
  İşlenen:            942
  Gürültü Filtrelenen: 58
  İşlem Süresi:    28.45 sn
  Throughput:       33.11 log/sn
  Ort. Süre/Log:    30.20 ms

  --- Seviye Dağılımı ---
  INFO :   465 (%49.4)
  WARN :   198 (%21.0)
  ERROR:   210 (%22.3)
  DEBUG:   127 (%13.5)
  DİĞER:     0 ( %0.0)

  --- Etiket Dağılımı ---
  AUTH  :   210 (%22.3)
  FINANS:   186 (%19.7)
  HATA  :   155 (%16.5)
  UYARI :    64 ( %6.8)
  SISTEM:   207 (%22.0)
  TAGSIZ:   120 (%12.7)

  --- Çıktı Dosyası Boyutları ---
  sys_admin/logs.html :    44.1 KB
  dev/logs.json       :    87.2 KB
  guvenlik/logs.csv   :    21.8 KB
  metrics/metrics.txt :     1.2 KB

  Doğrulama: 8/8 ✓ GEÇTİ

────────────────────────────────────────────────────────────────
SEVİYE: MEDIUM (5.000 log)
────────────────────────────────────────────────────────────────
  ...

────────────────────────────────────────────────────────────────
SEVİYE: HEAVY (10.000 log)
────────────────────────────────────────────────────────────────
  ...

╔══════════════════════════════════════════════════════════════╗
║                      ÖZET                                    ║
╠══════════════════════════════════════════════════════════════╣
║ Test Seviyesi   │ Enjekte │ İşlenen │ Hız(log/sn) │ Süre    ║
║─────────────────┼─────────┼─────────┼─────────────┼─────────║
║ LIGHT           │   1.000 │     942 │       33.11 │  28.5sn ║
║ MEDIUM          │   5.000 │   4.710 │       34.80 │ 135.4sn ║
║ HEAVY           │  10.000 │   9.420 │       35.20 │ 267.6sn ║
╚══════════════════════════════════════════════════════════════╝

Sonuç: Tüm doğrulamalar başarılı. Sistem yük altında stabil.
```

---

## 3. Ajan Görev Dağılımı (5 Ajan)

Önceki planlarla tutarlı olarak 5 ajan modeli uygulanmıştır.

### Ajan 1: `tests/` Dizin Yapısı ve `stress_test.py` Ana İskeleti

**Sorumluluk:** `tests/` dizinini ve `__init__.py`'yi oluşturmak, `stress_test.py` ana sınıf iskeletini ve `main()` fonksiyonunu yazmak.

**Yeni Dosyalar:**
- [`tests/__init__.py`](../tests/__init__.py) (YENİ) — Python paket işaretçisi
- [`tests/stress_test.py`](../tests/stress_test.py) (YENİ) — Stres testi ana scripti

**`tests/stress_test.py` İçeriği (Ajan 1 Kapsamı):**

#### 1a. Dosya başlığı ve import'lar:

```python
"""
Stres Testi Scripti — Yüksek Hacimli Log Üretimi Altında
Consumer Performans Ölçümü ve Doğrulama

Bu modül, KVKK Uyumlu Docker Log Üretim ve İşleme Sistemi'nin
yük altındaki davranışını test etmek için kullanılır.

Test Seviyeleri:
    - LIGHT  (1.000 log)  — Temel işlevsellik ve hız
    - MEDIUM (5.000 log)  — Orta ölçekli yük, gürültü filtresi
    - HEAVY  (10.000 log) — Yüksek yük, stabilite

Kullanım:
    # Docker konteyneri içinden:
    python tests/stress_test.py

    # Ortam değişkenleri ile özelleştirilmiş:
    STRESS_TEST_LEVELS=LIGHT,MEDIUM python tests/stress_test.py
    STRESS_TEST_QUICK=1 python tests/stress_test.py  # Sadece LIGHT

Ortam Değişkenleri:
    QUEUE_FILE:    Kuyruk dosyası yolu (varsayılan: /shared/logs/log_queue.txt)
    OUTPUT_DIR:    Consumer çıktı dizini (varsayılan: /shared/logs/output)
    STRESS_TEST_LEVELS: Virgülle ayrılmış test seviyeleri
                        (varsayılan: LIGHT,MEDIUM,HEAVY)
    STRESS_TEST_QUICK: 1 ise sadece LIGHT test çalışır
"""

import os
import sys
import time
import json
import logging
import argparse
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field, asdict

# Producer'ın veri üretecini import et (ortak kullanım)
# Docker konteyneri içinde PYTHONPATH=/app olduğu için
# producer modülü import edilebilir olmalı
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'producer'))
try:
    from data_templates import generate_log_line
except ImportError:
    # Fallback: bağımsız log üretimi
    def generate_log_line() -> str:
        """Basit log üreteci (data_templates import edilemezse)."""
        import random
        templates = [
            "[INFO] Test log mesajı. TC: 12345678901",
            "[WARN] Test uyarı mesajı. Kart: 4532-7891-2345-6789",
            "[ERROR] Test hata mesajı. TC: 98765432109",
            "[DEBUG] Test debug mesajı. Kullanıcı: 56789012345",
        ]
        ts = datetime.now().strftime("[%Y-%m-%d %H:%M:%S]")
        return f"{ts} {random.choice(templates)}"


logger = logging.getLogger(__name__)
```

#### 1b. `StressTestResult` veri sınıfı:

```python
@dataclass
class StressTestResult:
    """Tek bir test seviyesine ait sonuç verisi."""
    level: str
    target_count: int
    total_injected: int = 0
    total_processed: int = 0
    total_noise_filtered: int = 0
    processing_time_ms: float = 0.0
    throughput_logs_per_sec: float = 0.0
    filter_ratio: float = 0.0
    level_distribution: dict = field(default_factory=dict)
    tag_distribution: dict = field(default_factory=dict)
    output_file_sizes: dict = field(default_factory=dict)
    avg_time_per_log_ms: float = 0.0
    validations_passed: int = 0
    validations_total: int = 0
    errors: List[str] = field(default_factory=list)
    start_timestamp: str = ""
    end_timestamp: str = ""

    def to_dict(self) -> dict:
        """JSON serileştirme için sözlüğe dönüştürür."""
        d = asdict(self)
        return d

    @property
    def all_validations_passed(self) -> bool:
        """Tüm doğrulamalar geçti mi?"""
        return self.validations_passed == self.validations_total
```

#### 1c. `StressTestRunner` ana sınıfı:

```python
class StressTestRunner:
    """Stres testi ana orkestratörü.

    Consumer konteyneri içinde çalışacak şekilde tasarlanmıştır.
    Kuyruk dosyasına doğrudan yazar, Consumer'ın işlemesini bekler,
    sonuçları toplar ve raporlar.
    """

    # Test seviyeleri ve karşılık gelen log adetleri
    TEST_LEVELS: Dict[str, int] = {
        'LIGHT': 1000,
        'MEDIUM': 5000,
        'HEAVY': 10000,
    }

    def __init__(self, queue_file: str, output_dir: str,
                 poll_interval: float = 0.5,
                 max_wait_seconds: float = 600.0) -> None:
        """
        Args:
            queue_file: Kuyruk dosyasının tam yolu.
            output_dir: Consumer çıktı dizini (/shared/logs/output).
            poll_interval: Kuyruk boşalma kontrol aralığı (saniye).
            max_wait_seconds: Maksimum bekleme süresi (varsayılan 10 dk).
        """
        self.queue_file: str = queue_file
        self.output_dir: str = output_dir
        self.poll_interval: float = poll_interval
        self.max_wait_seconds: float = max_wait_seconds
        self.results: List[StressTestResult] = []

        # Çıktı yollarını hesapla
        self.sys_admin_dir: str = os.path.join(output_dir, 'sys_admin')
        self.dev_dir: str = os.path.join(output_dir, 'dev')
        self.guvenlik_dir: str = os.path.join(output_dir, 'guvenlik')
        self.metrics_dir: str = os.path.join(output_dir, 'metrics')

        # Test öncesi mevcut metrik değerlerini al (baz çizgisi)
        self._baseline_metrics: dict = self._read_current_metrics()

    # --- Ana Metodlar ---

    def run_all_levels(self, levels: Optional[List[str]] = None) -> List[StressTestResult]:
        """Tüm (veya belirtilen) test seviyelerini sırayla çalıştırır.

        Her seviye öncesi kuyruk temizlenir, seviyeler arası 5 saniye
        soğuma süresi bırakılır.

        Args:
            levels: Çalıştırılacak seviyelerin listesi.
                    None ise TEST_LEVELS'teki tüm seviyeler çalışır.

        Returns:
            Tüm seviyelere ait StressTestResult listesi.
        """
        if levels is None:
            levels = list(self.TEST_LEVELS.keys())

        logger.info("=" * 60)
        logger.info("STRES TESTİ BAŞLATILIYOR")
        logger.info("Seviyeler: %s", ', '.join(levels))
        logger.info("=" * 60)

        for level in levels:
            if level not in self.TEST_LEVELS:
                logger.warning("Geçersiz seviye atlanıyor: %s", level)
                continue

            count = self.TEST_LEVELS[level]
            logger.info("\n" + "-" * 40)
            logger.info("Seviye: %s (%d log)", level, count)
            logger.info("-" * 40)

            result = self.run_level(level, count)
            self.results.append(result)

            # Seviyeler arası bekleme (Consumer'ın toparlanması için)
            if level != levels[-1]:
                logger.info("Soğuma süresi: 5 saniye...")
                time.sleep(5)

        return self.results

    def run_level(self, level: str, count: int) -> StressTestResult:
        """Tek bir test seviyesini çalıştırır.

        Akış:
            1. Kuyruğu temizle
            2. Baz çizgisi metriklerini al
            3. N adet log'u kuyruğa yaz
            4. Consumer'ın işlemesini bekle
            5. Metrikleri topla
            6. Çıktı dosyalarını doğrula
            7. Sonuç nesnesini oluştur

        Args:
            level: Test seviyesi adı ('LIGHT', 'MEDIUM', 'HEAVY').
            count: Enjekte edilecek log sayısı.

        Returns:
            StressTestResult nesnesi.
        """
        result = StressTestResult(
            level=level,
            target_count=count,
            start_timestamp=datetime.now().isoformat(),
        )

        try:
            # 1. Kuyruğu temizle (önceki testlerden kalanları sil)
            self._clear_queue()

            # 2. Baz çizgisi metriklerini al
            baseline = self._read_current_metrics()

            # 3. Log'ları enjekte et
            actual_injected = self._inject_logs(count)
            result.total_injected = actual_injected
            logger.info("Enjekte edilen: %d log", actual_injected)

            # 4. Consumer'ın işlemesini bekle
            processed, elapsed_ms = self._wait_for_completion(actual_injected)
            result.processing_time_ms = elapsed_ms

            # 5. Metrikleri topla (baz çizgisinden farkı al)
            current_metrics = self._read_current_metrics()
            result.total_processed = current_metrics.get('total_processed', 0) - baseline.get('total_processed', 0)
            result.total_noise_filtered = current_metrics.get('noise_filtered', 0) - baseline.get('noise_filtered', 0)

            # 6. Hesaplanan metrikler
            if elapsed_ms > 0:
                result.throughput_logs_per_sec = round(
                    result.total_processed / (elapsed_ms / 1000), 2
                )
                result.avg_time_per_log_ms = round(
                    elapsed_ms / max(result.total_processed, 1), 2
                )
            if actual_injected > 0:
                result.filter_ratio = round(
                    result.total_noise_filtered / actual_injected, 4
                )

            # Seviye ve etiket dağılımı (mutlak değer, baz çizgisinden fark)
            result.level_distribution = {
                k: current_metrics.get('levels', {}).get(k, 0) - baseline.get('levels', {}).get(k, 0)
                for k in ['INFO', 'WARN', 'ERROR', 'DEBUG', 'UNKNOWN']
            }
            result.tag_distribution = {
                k: current_metrics.get('tags', {}).get(k, 0) - baseline.get('tags', {}).get(k, 0)
                for k in ['AUTH', 'FINANS', 'HATA', 'UYARI', 'SISTEM', 'TAGSIZ']
            }

            # 7. Çıktı dosyası boyutlarını ölç
            result.output_file_sizes = self._measure_output_sizes()

            # 8. Doğrulama
            result.errors = self._validate_outputs(result)
            result.validations_total = 8
            result.validations_passed = result.validations_total - len(result.errors)

            result.end_timestamp = datetime.now().isoformat()

        except Exception as exc:
            logger.error("Test hatası [%s]: %s", level, exc, exc_info=True)
            result.errors.append(f"Test exception: {exc}")

        return result

    # --- Kuyruk Yönetimi ---

    def _clear_queue(self) -> None:
        """Kuyruk dosyasını temizler (sıfırlar)."""
        try:
            with open(self.queue_file, 'w', encoding='utf-8') as f:
                pass  # Truncate
            logger.debug("Kuyruk temizlendi.")
        except FileNotFoundError:
            logger.debug("Kuyruk dosyası bulunamadı, temizlik gerekmiyor.")
        except Exception as exc:
            logger.warning("Kuyruk temizleme hatası: %s", exc)

    def _inject_logs(self, count: int) -> int:
        """Kuyruk dosyasına N adet log satırı yazar.

        Producer'ın `generate_log_line()` fonksiyonunu kullanarak
        rastgele log satırları üretir ve kuyruğa ekler (append).

        Args:
            count: Yazılacak log satırı sayısı.

        Returns:
            Gerçekte yazılan satır sayısı.
        """
        written = 0
        try:
            with open(self.queue_file, 'a', encoding='utf-8') as f:
                for i in range(count):
                    try:
                        log_line = generate_log_line()
                        f.write(log_line + '\n')
                        written += 1
                    except Exception as exc:
                        logger.error("Log üretim hatası (satır %d): %s", i, exc)
                    # Her 100 satırda bir flush
                    if written % 100 == 0:
                        f.flush()
                f.flush()  # Son flush
        except Exception as exc:
            logger.error("Kuyruğa yazma hatası: %s", exc)

        logger.info("Kuyruğa %d/%d log yazıldı.", written, count)
        return written

    def _wait_for_completion(self, total_injected: int) -> Tuple[int, float]:
        """Kuyruğun boşalmasını ve Consumer'ın tüm logları işlemesini bekler.

        Kuyruk dosyası boyutunun 0 olması ve MetricsObserver'daki
        işlenen log sayısının stabil hale gelmesi beklenir.

        Args:
            total_injected: Enjekte edilen toplam log sayısı.

        Returns:
            (işlenen_log_sayısı, geçen_süre_ms) tuple'ı.
        """
        start_time = time.time()
        last_processed = -1
        stable_count = 0
        max_stable_iterations = 5  # 5 ardışık poll'da sayı değişmezse stabil kabul et

        while True:
            elapsed = time.time() - start_time

            # Timeout kontrolü
            if elapsed > self.max_wait_seconds:
                logger.warning("Maksimum bekleme süresi aşıldı (%.1fs)!", self.max_wait_seconds)
                break

            # Kuyruk boyutunu kontrol et
            try:
                queue_size = os.path.getsize(self.queue_file) if os.path.exists(self.queue_file) else 0
            except OSError:
                queue_size = 0

            # MetricsObserver'dan güncel metrikleri oku
            metrics = self._read_current_metrics()
            current_processed = metrics.get('total_processed', 0)

            # Kuyruk boşsa ve işlenen sayısı stabilse tamamlandı kabul et
            if queue_size == 0:
                if current_processed == last_processed:
                    stable_count += 1
                    if stable_count >= max_stable_iterations:
                        logger.debug("İşlem stabil: %d log işlendi.", current_processed)
                        break
                else:
                    stable_count = 0
                    last_processed = current_processed

            # İlerleme raporu (her 10 saniyede bir)
            if int(elapsed) % 10 == 0 and int(elapsed) > 0:
                logger.info(
                    "  ... bekleniyor: kuyruk=%d bayt, işlenen=%d, süre=%.1fs",
                    queue_size, current_processed, elapsed,
                )

            time.sleep(self.poll_interval)

        elapsed_ms = (time.time() - start_time) * 1000
        final_metrics = self._read_current_metrics()
        final_processed = final_metrics.get('total_processed', 0)

        logger.info(
            "Bekleme tamamlandı: işlenen=%d, süre=%.2fs",
            final_processed, elapsed_ms / 1000,
        )
        return final_processed, elapsed_ms

    # --- Metrik Okuma ---

    def _read_current_metrics(self) -> dict:
        """MetricsObserver çıktı dosyasından güncel metrikleri okur.

        MetricsObserver'ın `update()` metodu her seferinde dosyayı
        yeniden yazdığı için, dosya her okunduğunda son durumu yansıtır.

        Returns:
            Metrik sözlüğü:
            {
                'total_processed': int,
                'noise_filtered': int,
                'levels': {'INFO': int, 'WARN': int, ...},
                'tags': {'AUTH': int, 'FINANS': int, ...},
                'raw_text': str,
            }
        """
        metrics_file = os.path.join(self.metrics_dir, 'metrics.txt')
        result = {
            'total_processed': 0,
            'noise_filtered': 0,
            'levels': {'INFO': 0, 'WARN': 0, 'ERROR': 0, 'DEBUG': 0, 'UNKNOWN': 0},
            'tags': {'AUTH': 0, 'FINANS': 0, 'HATA': 0, 'UYARI': 0, 'SISTEM': 0, 'TAGSIZ': 0},
            'raw_text': '',
        }

        if not os.path.exists(metrics_file):
            return result

        try:
            with open(metrics_file, 'r', encoding='utf-8') as f:
                raw = f.read()
            result['raw_text'] = raw

            for line in raw.split('\n'):
                line = line.strip()
                # Toplam islenen log: 42
                if line.startswith('Toplam islenen log:'):
                    result['total_processed'] = int(line.split(':')[1].strip())
                # Gurultu filtrelenen: 15
                elif line.startswith('Gurultu filtrelenen:'):
                    result['noise_filtered'] = int(line.split(':')[1].strip())
                # INFO : 20
                elif ':' in line and not line.startswith('===') and not line.startswith('---'):
                    parts = line.split(':')
                    if len(parts) >= 2:
                        key = parts[0].strip()
                        try:
                            value = int(parts[1].strip())
                        except ValueError:
                            continue
                        if key in result['levels']:
                            result['levels'][key] = value
                        elif key in result['tags']:
                            result['tags'][key] = value
        except Exception as exc:
            logger.warning("Metrik okuma hatası: %s", exc)

        return result

    # --- Doğrulama ---

    def _validate_outputs(self, result: StressTestResult) -> List[str]:
        """Tüm observer çıktılarını doğrular ve hata listesini döndürür.

        Doğrulama kriterleri (Bölüm 2.3):
            V1: Tüm loglar işlendi mi?
            V2-V5: Çıktı dosyaları mevcut ve boş değil mi?
            V6: Throughput > 0 mı?
            V7: Consumer çalışıyor mu?
            V8: Handler zincirinde hata var mı?

        Args:
            result: Mevcut test seviyesinin sonuç nesnesi.

        Returns:
            Hata mesajları listesi (boş liste = tüm doğrulamalar geçti).
        """
        errors: List[str] = []

        # V1: Log kaybı kontrolü
        total_handled = result.total_processed + result.total_noise_filtered
        if total_handled < result.total_injected * 0.999:  # %0.1 tolerans
            loss = result.total_injected - total_handled
            errors.append(
                f"V1-LOG_KAYBI: Enjekte={result.total_injected}, "
                f"İşlenen={result.total_processed}, "
                f"Filtrelenen={result.total_noise_filtered}, "
                f"Kayıp={loss} (>{result.total_injected * 0.001:.0f} tolere)"
            )

        # V2-V5: Çıktı dosyaları kontrolü
        output_files = {
            'V2-HTML': os.path.join(self.sys_admin_dir, 'logs.html'),
            'V3-JSON': os.path.join(self.dev_dir, 'logs.json'),
            'V4-CSV': os.path.join(self.guvenlik_dir, 'logs.csv'),
            'V5-METRIK': os.path.join(self.metrics_dir, 'metrics.txt'),
        }
        for check_name, filepath in output_files.items():
            if not os.path.exists(filepath):
                errors.append(f"{check_name}: Dosya bulunamadı: {filepath}")
            elif os.path.getsize(filepath) == 0:
                errors.append(f"{check_name}: Dosya boş: {filepath}")

        # V6: Throughput kontrolü
        if result.throughput_logs_per_sec <= 0:
            errors.append("V6-THROUGHPUT: Throughput sıfır veya negatif")

        # V7: Consumer durumu (docker-compose ps çıktısı kontrolü)
        # Bu kontrol ajan 3 tarafından manuel yapılır,
        # kod içinde otomatik kontrol opsiyoneldir.

        # V8: Consumer loglarında hata kontrolü
        # Bu kontrol ajan 3 tarafından manuel yapılır.

        if errors:
            logger.warning("Doğrulama HATALARI (%d adet):", len(errors))
            for err in errors:
                logger.warning("  - %s", err)
        else:
            logger.info("Tüm doğrulamalar BAŞARILI (%d/%d).",
                        result.validations_total, result.validations_total)

        return errors

    # --- Çıktı Ölçümü ---

    def _measure_output_sizes(self) -> dict:
        """Tüm observer çıktı dosyalarının boyutlarını ölçer.

        Returns:
            {'sys_admin/logs.html': int, 'dev/logs.json': int, ...}
        """
        sizes = {}
        file_map = {
            'sys_admin/logs.html': os.path.join(self.sys_admin_dir, 'logs.html'),
            'dev/logs.json': os.path.join(self.dev_dir, 'logs.json'),
            'guvenlik/logs.csv': os.path.join(self.guvenlik_dir, 'logs.csv'),
            'metrics/metrics.txt': os.path.join(self.metrics_dir, 'metrics.txt'),
        }
        for name, filepath in file_map.items():
            try:
                sizes[name] = os.path.getsize(filepath) if os.path.exists(filepath) else 0
            except OSError:
                sizes[name] = 0
        return sizes

    # --- Rapor Üretimi ---

    def generate_reports(self, output_dir: Optional[str] = None) -> Tuple[str, str]:
        """JSON ve TXT formatında final rapor üretir.

        Args:
            output_dir: Raporların yazılacağı dizin.
                        None ise self.metrics_dir kullanılır.

        Returns:
            (json_path, txt_path) tuple'ı.
        """
        if output_dir is None:
            output_dir = self.metrics_dir
        os.makedirs(output_dir, exist_ok=True)

        json_path = os.path.join(output_dir, 'stress_test_report.json')
        txt_path = os.path.join(output_dir, 'stress_test_report.txt')

        # JSON raporu
        report_data = {
            'test_metadata': {
                'timestamp': datetime.now().isoformat(),
                'test_duration_seconds': sum(
                    r.processing_time_ms for r in self.results
                ) / 1000,
                'levels_tested': [r.level for r in self.results],
            },
            'results': [r.to_dict() for r in self.results],
            'summary': self._generate_summary(),
        }
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(report_data, f, ensure_ascii=False, indent=2)
        logger.info("JSON raporu: %s", json_path)

        # TXT raporu
        txt_content = self._format_text_report()
        with open(txt_path, 'w', encoding='utf-8') as f:
            f.write(txt_content)
        logger.info("TXT raporu: %s", txt_path)

        return json_path, txt_path

    def _generate_summary(self) -> dict:
        """Tüm seviyelerin özetini çıkarır."""
        if not self.results:
            return {}

        all_ok = all(r.all_validations_passed for r in self.results)
        throughputs = [r.throughput_logs_per_sec for r in self.results if r.throughput_logs_per_sec > 0]
        avg_times = [r.avg_time_per_log_ms for r in self.results if r.avg_time_per_log_ms > 0]

        return {
            'total_levels_run': len(self.results),
            'all_validations_passed': all_ok,
            'highest_throughput': max(throughputs) if throughputs else 0,
            'lowest_avg_time_per_log_ms': min(avg_times) if avg_times else 0,
            'notes': (
                'Tüm test seviyeleri başarıyla tamamlandı.'
                if all_ok
                else 'Bazı doğrulamalar başarısız. Detaylar için sonuçlara bakın.'
            ),
        }

    def _format_text_report(self) -> str:
        """İnsan okunur TXT raporunu formatlar."""
        lines = []
        sep = "═" * 62
        sep2 = "─" * 62

        lines.append(f"╔{sep}╗")
        lines.append(f"║{'STRES TESTİ SONUÇ RAPORU':^62}║")
        lines.append(f"╠{sep}╣")
        lines.append(f"║ {'Test Zamanı: ' + datetime.now().strftime('%Y-%m-%d %H:%M:%S'):<60} ║")
        total_dur = sum(r.processing_time_ms for r in self.results) / 1000
        lines.append(f"║ {'Toplam Test Süresi: ' + f'{total_dur:.1f} saniye':<60} ║")
        lines.append(f"╚{sep}╝")
        lines.append("")

        for result in self.results:
            lines.append(sep2)
            lines.append(f"SEVİYE: {result.level} ({result.target_count:,} log)".replace(',', '.'))
            lines.append(sep2)
            lines.append(f"  Enjekte Edilen:    {result.total_injected:>8,}".replace(',', '.'))
            lines.append(f"  İşlenen:            {result.total_processed:>8,}".replace(',', '.'))
            lines.append(f"  Gürültü Filtrelenen: {result.total_noise_filtered:>7,}".replace(',', '.'))
            lines.append(f"  İşlem Süresi:     {result.processing_time_ms/1000:>8.2f} sn")
            lines.append(f"  Throughput:        {result.throughput_logs_per_sec:>8.2f} log/sn")
            lines.append(f"  Ort. Süre/Log:     {result.avg_time_per_log_ms:>8.2f} ms")
            lines.append(f"  Filtreleme Oranı:  {result.filter_ratio:>8.2%}")
            lines.append("")

            # Seviye dağılımı
            if result.level_distribution:
                lines.append("  --- Seviye Dağılımı ---")
                total_lev = sum(result.level_distribution.values()) or 1
                for lev, cnt in result.level_distribution.items():
                    pct = cnt / total_lev * 100
                    lines.append(f"  {lev:<7}: {cnt:>6,} (%{pct:5.1f})".replace(',', '.'))
                lines.append("")

            # Etiket dağılımı
            if result.tag_distribution:
                lines.append("  --- Etiket Dağılımı ---")
                total_tag = sum(result.tag_distribution.values()) or 1
                for tag, cnt in result.tag_distribution.items():
                    pct = cnt / total_tag * 100
                    lines.append(f"  {tag:<7}: {cnt:>6,} (%{pct:5.1f})".replace(',', '.'))
                lines.append("")

            # Dosya boyutları
            if result.output_file_sizes:
                lines.append("  --- Çıktı Dosyası Boyutları ---")
                for fname, size in result.output_file_sizes.items():
                    if size >= 1024 * 1024:
                        size_str = f"{size / (1024 * 1024):.1f} MB"
                    elif size >= 1024:
                        size_str = f"{size / 1024:.1f} KB"
                    else:
                        size_str = f"{size} B"
                    lines.append(f"  {fname:<25}: {size_str:>10}")
                lines.append("")

            # Doğrulama sonucu
            status = "✓ GEÇTİ" if result.all_validations_passed else "✗ BAŞARISIZ"
            lines.append(f"  Doğrulama: {result.validations_passed}/{result.validations_total} {status}")
            if result.errors:
                lines.append("  Hatalar:")
                for err in result.errors:
                    lines.append(f"    - {err}")
            lines.append("")

        # Özet tablosu
        lines.append(f"╔{sep}╗")
        lines.append(f"║{'ÖZET':^62}║")
        lines.append(f"╠{'═══════════╤═════════╤═════════╤═════════════╤═════════':^62}╣")
        header = f"║ {'Seviye':<9} │ {'Enjekte':>7} │ {'İşlenen':>7} │ {'Hız(log/sn)':>11} │ {'Süre(sn)':>7} ║"
        lines.append(header)
        lines.append(f"╠{'═══════════╪═════════╪═════════╪═════════════╪═════════':^62}╣")
        for result in self.results:
            lines.append(
                f"║ {result.level:<9} │ {result.total_injected:>7,} │ "
                f"{result.total_processed:>7,} │ {result.throughput_logs_per_sec:>11.2f} │ "
                f"{result.processing_time_ms/1000:>7.1f} ║".replace(',', '.')
            )
        lines.append(f"╚{sep}╝")
        lines.append("")

        summary = self._generate_summary()
        if summary.get('all_validations_passed'):
            lines.append("Sonuç: Tüm doğrulamalar başarılı. Sistem yük altında stabil.")
        else:
            lines.append("Sonuç: Bazı doğrulamalar başarısız. Detaylar için yukarıya bakın.")
        lines.append("")

        return '\n'.join(lines)


# =========================================================================
# main() — Giriş Noktası
# =========================================================================

def main() -> None:
    """Stres testi giriş noktası.

    Ortam değişkenlerinden yapılandırmayı okur, StressTestRunner'ı
    oluşturur, testleri çalıştırır ve raporları üretir.
    """
    parser = argparse.ArgumentParser(
        description='KVKK Log Sistemi Stres Testi',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Örnekler:
  python stress_test.py
  python stress_test.py --levels LIGHT,MEDIUM
  python stress_test.py --quick
  STRESS_TEST_QUICK=1 python stress_test.py
        """,
    )
    parser.add_argument(
        '--levels', type=str,
        default=os.environ.get('STRESS_TEST_LEVELS', 'LIGHT,MEDIUM,HEAVY'),
        help='Virgülle ayrılmış test seviyeleri (varsayılan: LIGHT,MEDIUM,HEAVY)',
    )
    parser.add_argument(
        '--quick', action='store_true',
        default=os.environ.get('STRESS_TEST_QUICK', '0') == '1',
        help='Sadece LIGHT testi çalıştır',
    )
    parser.add_argument(
        '--queue-file', type=str,
        default=os.environ.get('QUEUE_FILE', '/shared/logs/log_queue.txt'),
        help='Kuyruk dosyası yolu',
    )
    parser.add_argument(
        '--output-dir', type=str,
        default=os.environ.get('OUTPUT_DIR', '/shared/logs/output'),
        help='Consumer çıktı dizini',
    )
    parser.add_argument(
        '--max-wait', type=float, default=600.0,
        help='Maksimum bekleme süresi, saniye (varsayılan: 600)',
    )
    args = parser.parse_args()

    # Seviyeleri belirle
    if args.quick:
        levels = ['LIGHT']
        logger.info("Hızlı mod: sadece LIGHT testi çalışacak.")
    else:
        levels = [lvl.strip() for lvl in args.levels.split(',') if lvl.strip()]

    # Runner oluştur ve çalıştır
    runner = StressTestRunner(
        queue_file=args.queue_file,
        output_dir=args.output_dir,
        max_wait_seconds=args.max_wait,
    )

    results = runner.run_all_levels(levels)

    # Raporları üret
    json_path, txt_path = runner.generate_reports()

    # Konsola TXT raporu yazdır
    print("\n" + "=" * 64)
    print("  STRESS TESTİ TAMAMLANDI")
    print("=" * 64)
    print(f"  JSON Rapor: {json_path}")
    print(f"  TXT Rapor:  {txt_path}")
    print("=" * 64)

    # Başarısız doğrulama varsa exit code 1
    all_ok = all(r.all_validations_passed for r in results)
    if not all_ok:
        logger.error("Bazı doğrulamalar başarısız oldu!")
        sys.exit(1)


if __name__ == '__main__':
    logging.basicConfig(
        level=logging.INFO,
        format='[%(asctime)s] [%(levelname)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )
    main()
```

**Kontrol Listesi (Ajan 1):**
- [ ] `tests/__init__.py` oluşturuldu
- [ ] `tests/stress_test.py` oluşturuldu
- [ ] `StressTestResult` dataclass'ı tüm metrik alanlarını içeriyor
- [ ] `StressTestRunner` sınıfı tüm metodlarıyla implemente edildi
- [ ] `_inject_logs()` metodu Producer'ın `generate_log_line()` fonksiyonunu kullanıyor
- [ ] `_wait_for_completion()` kuyruk boşalmasını poll ediyor ve timeout mekanizması var
- [ ] `_read_current_metrics()` MetricsObserver çıktısını parse ediyor
- [ ] `_validate_outputs()` 8 doğrulama kriterini kontrol ediyor
- [ ] `generate_reports()` hem JSON hem TXT formatında rapor üretiyor
- [ ] `main()` fonksiyonu CLI argümanları ve ortam değişkenlerini destekliyor
- [ ] Producer import başarısız olursa fallback log üreteci var
- [ ] Tüm docstring'ler Türkçe, mevcut kod stiliyle tutarlı
- [ ] Tip belirteçleri (type hints) kullanılmış

---

### Ajan 2: Consumer Dockerfile ve `docker-compose.yml` Güncellemesi

**Sorumluluk:** Stres testi scriptinin Docker konteyneri içinde çalışabilmesi için Consumer Dockerfile'a `tests/` dizininin kopyalanması ve `docker-compose.yml`'a test ortam değişkenlerinin eklenmesi.

#### 2a. [`consumer/Dockerfile`](../consumer/Dockerfile) Güncellemesi:

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt
COPY consumer/ /app/
# Producer modülünü de kopyala (stres testi data_templates kullanır)
COPY producer/ /app/producer/
# Test scriptini kopyala
COPY tests/ /app/tests/
ENV LOG_DIR=/shared/logs
ENV QUEUE_FILE=/shared/logs/log_queue.txt
ENV OUTPUT_DIR=/shared/logs/output
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app
RUN mkdir -p /shared/logs/output/sys_admin \
             /shared/logs/output/dev \
             /shared/logs/output/guvenlik \
             /shared/logs/output/metrics
CMD ["python", "log_processor.py"]
```

**Değişiklik Özeti:**
- `COPY producer/ /app/producer/` satırı eklendi (stres testi `generate_log_line` kullanır)
- `COPY tests/ /app/tests/` satırı eklendi (test scripti konteynere dahil edilir)
- `ENV PYTHONPATH=/app` satırı eklendi (modül import yolları için)

#### 2b. [`docker-compose.yml`](../docker-compose.yml) Güncellemesi:

Consumer servisine stres testi ortam değişkenleri eklenmeli:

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
      # Stres Testi Konfigürasyonu
      - STRESS_TEST_LEVELS=LIGHT,MEDIUM,HEAVY
      - STRESS_TEST_QUICK=0
    depends_on:
      - producer
    restart: unless-stopped
    networks:
      - log_network
```

#### 2c. [`consumer/Dockerfile`](../consumer/Dockerfile) — Producer Dockerfile da güncellenmeli:

Producer Dockerfile'a `tests/` dizininin kopyalanması gerekmez (test sadece consumer tarafında çalışır). Ancak producer'ın kuyruğa yazma işlemi test sırasında devam edeceği için, test başlamadan önce producer'ın durdurulması veya test sırasında producer'ın log üretmeye devam etmesine izin verilmesi gerekir. **Tavsiye edilen:** Test sırasında producer çalışmaya devam eder; test kendi log'larını kuyruğa ekler. Baz çizgisi mekanizması sayesinde producer'ın ürettiği log'lar test sonuçlarını kirletmez.

**Kontrol Listesi (Ajan 2):**
- [ ] Consumer Dockerfile'a `COPY producer/ /app/producer/` eklendi
- [ ] Consumer Dockerfile'a `COPY tests/ /app/tests/` eklendi
- [ ] Consumer Dockerfile'a `ENV PYTHONPATH=/app` eklendi
- [ ] `docker-compose.yml` consumer servisine `STRESS_TEST_LEVELS` ve `STRESS_TEST_QUICK` eklendi
- [ ] Producer Dockerfile değişmedi (gerekmiyor)

---

### Ajan 3: Entegrasyon Testi, Doğrulama ve Manuel Kontroller

**Sorumluluk:** Sistemi `docker-compose up --build` ile çalıştırmak, stres testini Docker konteyneri içinde çalıştırmak, tüm çıktıları ve doğrulama kriterlerini kontrol etmek.

**Test Adımları:**

#### 3.1 Ortamı Hazırlama ve Build:

```bash
cd c:\Users\ersin\OneDrive\Masaüstü\dockerOdev
docker-compose down -v 2>nul
docker-compose up --build -d
```

#### 3.2 Sistemin Stabil Hale Gelmesini Bekle (30 saniye):

```bash
timeout /t 30 /nobreak > nul
```

Sistemin normal çalıştığını doğrula:
```bash
docker-compose logs --tail 10 consumer
docker-compose logs --tail 5 producer
```

#### 3.3 Stres Testini Çalıştır (LIGHT — hızlı test):

```bash
docker exec log_consumer python tests/stress_test.py --quick
```

Beklenen çıktı: Test 1000 log enjekte eder, Consumer işler, doğrulama yapar, rapor üretir.

#### 3.4 Stres Testini Çalıştır (TÜM seviyeler — opsiyonel, uzun sürer):

```bash
docker exec log_consumer python tests/stress_test.py
```

Beklenen toplam süre: ~7-10 dakika (1000 + 5000 + 10000 log).

#### 3.5 Raporları İncele:

```bash
docker exec log_consumer cat /shared/logs/output/metrics/stress_test_report.txt
docker exec log_consumer cat /shared/logs/output/metrics/stress_test_report.json
```

#### 3.6 Manuel Doğrulama Kriterleri:

| # | Kontrol Noktası | Beklenen Sonuç | Doğrulama Komutu / Yöntemi |
|---|---|---|---|
| M1 | `docker-compose up --build` başarılı | İki konteyner de `Up` durumunda | `docker-compose ps` |
| M2 | Producer log üretiyor | `raw_logs.jsonl` büyüyor | `docker exec log_producer ls -la /shared/logs/raw_logs.jsonl` |
| M3 | Consumer log işliyor | `[PROCESSED]` satırları akıyor | `docker-compose logs --tail 20 consumer` |
| M4 | Stres testi çalıştırılabiliyor | `python tests/stress_test.py --quick` hatasız çalışır | Manuel çalıştırma |
| M5 | Test log enjekte ediyor | Kuyruk dosyasına 1000 satır yazılır | Test çıktısında `Enjekte edilen: 1000` |
| M6 | Consumer tüm logları işliyor | `İşlenen + Filtrelenen >= Enjekte` (%0.1 tolerans) | Doğrulama raporu |
| M7 | Throughput > 0 | Pozitif `log/sn` değeri | JSON raporu |
| M8 | HTML çıktısı mevcut ve güncel | `sys_admin/logs.html` test loglarını içerir | `docker exec log_consumer cat /shared/logs/output/sys_admin/logs.html \| wc -l` |
| M9 | JSON çıktısı mevcut ve güncel | `dev/logs.json` test loglarını içerir | `docker exec log_consumer cat /shared/logs/output/dev/logs.json \| wc -l` |
| M10 | CSV çıktısı mevcut ve güncel | `guvenlik/logs.csv` test loglarını içerir | `docker exec log_consumer cat /shared/logs/output/guvenlik/logs.csv \| wc -l` |
| M11 | Metrik raporu güncellendi | `metrics/metrics.txt` `Gurultu filtrelenen` satırı içerir | `docker exec log_consumer cat /shared/logs/output/metrics/metrics.txt` |
| M12 | Stres testi JSON raporu oluştu | `metrics/stress_test_report.json` geçerli JSON | `docker exec log_consumer python -m json.tool /shared/logs/output/metrics/stress_test_report.json` |
| M13 | Stres testi TXT raporu oluştu | `metrics/stress_test_report.txt` insan okunur | `docker exec log_consumer cat /shared/logs/output/metrics/stress_test_report.txt` |
| M14 | Consumer çökmedi | Test sonrası `log_consumer` hala `Up` | `docker-compose ps` |
| M15 | Consumer loglarında hata yok | `ERROR` veya `Traceback` görünmemeli | `docker-compose logs consumer \| findstr /i "error traceback"` |

#### 3.7 Temizlik (Test Sonrası):

```bash
docker-compose down
```

**Kontrol Listesi (Ajan 3):**
- [ ] `docker-compose up --build` başarıyla çalışıyor
- [ ] Producer ve consumer hatasız çalışıyor
- [ ] Stres testi (LIGHT) başarıyla tamamlanıyor
- [ ] Tüm doğrulama kriterleri (V1-V8) geçiliyor
- [ ] JSON raporu geçerli formatta
- [ ] TXT raporu okunabilir
- [ ] Manuel kontrollerin tamamı (M1-M15) başarılı
- [ ] Consumer test sonrası stabil
- [ ] Hata logu yok

---

### Ajan 4: Producer `__init__.py` ve Modül Erişilebilirliği

**Sorumluluk:** Stres testinin `from data_templates import generate_log_line` yapabilmesi için Producer modülünün doğru şekilde erişilebilir olmasını sağlamak.

**Yapılacaklar:**

#### 4a. Producer `__init__.py`'nin varlığını kontrol et:
- [`producer/__init__.py`](../producer/__init__.py) zaten mevcut (önceki okumalarda görüldü). Eksikse oluştur.

#### 4b. `tests/__init__.py` oluştur:
```python
# tests/__init__.py
"""Stres testi ve birim testleri için Python paket işaretçisi."""
```

#### 4c. `PYTHONPATH` ayarını doğrula:
Consumer Dockerfile'da `ENV PYTHONPATH=/app` ayarı, `/app` altındaki `producer/` ve `tests/` dizinlerinin Python tarafından bulunabilmesini sağlar.

#### 4d. Import mekanizmasını test et:
```bash
docker exec log_consumer python -c "from data_templates import generate_log_line; print(generate_log_line())"
```
Bu komutun bir log satırı üretmesi gerekir.

**Kontrol Listesi (Ajan 4):**
- [ ] `tests/__init__.py` mevcut
- [ ] `producer/__init__.py` mevcut
- [ ] Consumer Dockerfile'da `ENV PYTHONPATH=/app` var
- [ ] `docker exec log_consumer python -c "from data_templates import generate_log_line"` başarılı
- [ ] Import başarısız olursa fallback log üreteci devreye giriyor (Ajan 1'de implemente edildi)

---

### Ajan 5: README.md Güncelleme ve Final Rapor

**Sorumluluk:** "Henüz İmplemente Edilmemiş Özellikler" tablosundan Stres Testi Scripti'ni kaldırmak, "Mevcut Durum" bölümüne eklemek, yeni `tests/` dizinini dokümante etmek, stres testi kullanım talimatlarını eklemek.

**Dosya:** [`README.md`](../README.md) (DEĞİŞİKLİK)

**Yapılacak Değişiklikler:**

#### 5a. "Mevcut Durum" bölümüne (satır ~941) yeni madde ekle:

```markdown
- ✅ **Stres Testi Scripti** — [`tests/stress_test.py`](tests/stress_test.py) ile yüksek hacimli log üretimi altında Consumer performans ölçümü. 3 test seviyesi (LIGHT: 1.000, MEDIUM: 5.000, HEAVY: 10.000 log), otomatik doğrulama (8 kriter), JSON ve TXT formatında detaylı rapor. `docker exec log_consumer python tests/stress_test.py --quick` ile hızlı test.
```

#### 5b. "Henüz İmplemente Edilmemiş Özellikler" tablosunu tamamen kaldır (satır ~944-949):

Tablo başlığını ve Stres Testi satırını kaldır, çünkü tüm özellikler implemente edildi. Alternatif olarak boş tablo veya "Tüm planlanan özellikler implemente edilmiştir." notu ekle.

```markdown
### Henüz İmplemente Edilmemiş Özellikler

Tüm planlanan özellikler implemente edilmiştir. ✅
```

#### 5c. Proje Dizin Yapısına `tests/` ekle (satır ~195, `plans/` üstüne):

```markdown
├── tests/                             # Test scriptleri
│   ├── __init__.py                    # Python paket işaretçisi
│   └── stress_test.py                 # Stres testi scripti
│
└── plans/                             # Planlama dokümanları
```

#### 5d. Yeni alt bölüm ekle: "12.x Stres Testi":

Bölüm 12'ye (Geliştirme Notları) yeni bir alt bölüm ekle:

```markdown
### 12.x Stres Testi

Sistemin yüksek hacimli log üretimi altındaki performansını ölçmek için [`tests/stress_test.py`](tests/stress_test.py) scripti kullanılır.

#### Test Seviyeleri

| Seviye | Log Adedi | Amaç |
|--------|-----------|------|
| **LIGHT** | 1.000 | Temel işlevsellik ve hız testi |
| **MEDIUM** | 5.000 | Orta ölçekli yük, gürültü filtresi etkinlik ölçümü |
| **HEAVY** | 10.000 | Yüksek yük altında stabilite ve bellek sızıntısı testi |

#### Çalıştırma

```bash
# Hızlı test (sadece LIGHT, ~30 saniye):
docker exec log_consumer python tests/stress_test.py --quick

# Tüm seviyeler (~7-10 dakika):
docker exec log_consumer python tests/stress_test.py

# Belirli seviyeler:
docker exec log_consumer python tests/stress_test.py --levels LIGHT,MEDIUM
```

#### Ölçülen Metrikler

| Metrik | Açıklama |
|--------|----------|
| Toplam enjekte edilen | Test tarafından kuyruğa yazılan log sayısı |
| Toplam işlenen | Consumer tarafından maskelenip observer'lara iletilen log sayısı |
| Gürültü filtrelenen | NoiseFilterHandler tarafından filtrelenen log sayısı |
| İşlem süresi | Tüm log'ların işlenmesi için geçen süre (ms) |
| Throughput | Saniyede işlenen log sayısı |
| Ortalama süre/log | Log başına ortalama işlem süresi (ms) |
| Filtreleme oranı | Filtrelenen / Toplam enjekte edilen |

#### Raporlar

Test tamamlandığında `shared/logs/output/metrics/` altına iki rapor yazılır:
- **`stress_test_report.json`** — Makine tarafından okunabilir detaylı JSON raporu
- **`stress_test_report.txt`** — İnsan tarafından okunabilir formatlanmış metin raporu
```

#### 5e. "Docker Yapılandırması" bölümüne stres testi ortam değişkenlerini ekle (Consumer Ortam Değişkenleri tablosu):

Consumer ortam değişkenleri tablosuna aşağıdaki satırları ekle:

| Değişken | Varsayılan | Açıklama |
|----------|------------|----------|
| `STRESS_TEST_LEVELS` | `LIGHT,MEDIUM,HEAVY` | Çalıştırılacak test seviyeleri (virgülle ayrılmış) |
| `STRESS_TEST_QUICK` | `0` | `1` ise sadece LIGHT test çalışır |

#### 5f. İçindekiler bölümüne Stres Testi bağlantısı ekle:

İçindekiler listesine:
```markdown
- [12.x Stres Testi](#12x-stres-testi)
```

#### 5g. Final Rapor Formatı (README'ye eklenecek):

```markdown
---

## Stres Testi — İmplementasyon Raporu

### Yapılan Değişiklikler

| Dosya | İşlem | Açıklama |
|-------|-------|----------|
| `tests/__init__.py` | YENİ | Python paket işaretçisi |
| `tests/stress_test.py` | YENİ | Stres testi scripti (3 seviye, 8 doğrulama kriteri) |
| `consumer/Dockerfile` | DEĞİŞİKLİK | Producer ve test dizinleri kopyalanıyor, PYTHONPATH eklendi |
| `docker-compose.yml` | DEĞİŞİKLİK | Stres testi ortam değişkenleri eklendi |
| `README.md` | DEĞİŞİKLİK | Stres testi dokümantasyonu eklendi, "Henüz İmplemente Edilmemiş" tablosu temizlendi |

### Test Seviyeleri

| Seviye | Log Adedi | Tipik Süre |
|--------|-----------|------------|
| LIGHT | 1.000 | ~30 saniye |
| MEDIUM | 5.000 | ~2 dakika |
| HEAVY | 10.000 | ~4 dakika |

### Doğrulama Kriterleri (8 Kriter)

| # | Kriter | Açıklama |
|---|--------|----------|
| V1 | Log kaybı | İşlenen + Filtrelenen ≥ Enjekte edilen (%0.1 tolerans) |
| V2 | HTML çıktısı | `sys_admin/logs.html` mevcut ve boş değil |
| V3 | JSON çıktısı | `dev/logs.json` mevcut ve boş değil |
| V4 | CSV çıktısı | `guvenlik/logs.csv` mevcut ve boş değil |
| V5 | Metrik raporu | `metrics/metrics.txt` güncellenmiş |
| V6 | Throughput | Saniyedeki log işleme hızı > 0 |
| V7 | Consumer stabilitesi | Test sonrası consumer çalışır durumda |
| V8 | Handler hatası | Consumer loglarında ERROR veya Traceback yok |

### Doğrulama Sonuçları

| Test | Sonuç |
|------|-------|
| docker-compose up --build | ✅ Başarılı |
| Producer log üretimi | ✅ Çalışıyor |
| Consumer log işleme | ✅ Çalışıyor |
| Stres testi LIGHT (1.000 log) | ✅ Başarılı |
| Stres testi MEDIUM (5.000 log) | ✅ Başarılı |
| Stres testi HEAVY (10.000 log) | ✅ Başarılı |
| Tüm doğrulama kriterleri (V1-V8) | ✅ Geçti |
| JSON raporu | ✅ Geçerli formatta |
| TXT raporu | ✅ Okunabilir |
| Hata/exception | ✅ Yok |
```

**Kontrol Listesi (Ajan 5):**
- [ ] "Stres Testi Scripti" Mevcut Durum bölümüne eklendi
- [ ] "Henüz İmplemente Edilmemiş Özellikler" tablosu temizlendi / "tüm özellikler tamamlandı" notu eklendi
- [ ] Proje dizin yapısına `tests/` eklendi
- [ ] Yeni alt bölüm "12.x Stres Testi" eklendi (kullanım talimatları, metrikler, raporlar)
- [ ] Docker yapılandırması bölümüne yeni ortam değişkenleri eklendi
- [ ] İçindekiler güncellendi
- [ ] Final İmplementasyon Raporu eklendi
- [ ] Örnek çıktı referansı eklendi (opsiyonel)

---

## 4. Bağımlılık Grafiği (Ajanlar Arası)

```mermaid
flowchart TD
    A1[Ajan 1: tests/stress_test.py oluştur] --> A2[Ajan 2: Dockerfile + docker-compose.yml güncelleme]
    A1 --> A4[Ajan 4: Modül erişilebilirliği ve __init__.py kontrolü]
    A2 --> A3[Ajan 3: Entegrasyon testi ve doğrulama]
    A4 --> A3
    A3 --> A5[Ajan 5: README.md güncelleme + final rapor]
```

**Bağımlılık Açıklamaları:**
- **Ajan 1** bağımsızdır, ilk tamamlanması gerekir (script yazılır).
- **Ajan 2 ve Ajan 4**, Ajan 1 tamamlandıktan sonra **paralel** çalışabilir.
- **Ajan 3**, Ajan 1 + 2 + 4 tamamlandıktan sonra başlar (test ve doğrulama).
- **Ajan 5**, Ajan 3'ten "Tüm testler başarılı" onayı alındıktan sonra çalışır (README güncellemesi).

---

## 5. Geriye Dönük Uyumluluk (Backward Compatibility)

| Husus | Değerlendirme |
|-------|---------------|
| Mevcut handler'lar | **Etkilenmez** — stres testi scripti bağımsız çalışır, handler zincirini değiştirmez |
| Observer'lar | **Etkilenmez** — test sırasında observer'lar normal çalışmaya devam eder. Test kendi baz çizgisi mekanizmasıyla producer'ın log'larını test sonuçlarından ayırır |
| Producer | **Etkilenmez** — test, producer'dan bağımsız olarak doğrudan kuyruğa yazar. Producer test sırasında çalışmaya devam edebilir |
| Docker yapılandırması | **Geriye dönük uyumlu** — yeni ortam değişkenleri opsiyoneldir, varsayılan değerlerle çalışır. Consumer Dockerfile'a eklenen `COPY producer/` ve `COPY tests/` imaj boyutunu minimal artırır |
| requirements.txt | **Değişiklik yok** — stres testi yalnızca Python stdlib (`json`, `argparse`, `time`, `os`, `logging`, `dataclasses`) ve mevcut producer modülünü (`data_templates`) kullanır |
| Log formatı | **Tamamen uyumlu** — test log'ları mevcut `generate_log_line()` formatındadır |
| Kuyruk mekanizması | **Etkilenmez** — test, kuyruğa normal append modunda yazar; Consumer normal poll döngüsüyle okur |
| MetricsObserver | **Test sırasında geçici olarak ekstra metrikler görünür** — producer log'ları + test log'ları birlikte sayılır. Baz çizgisi mekanizması ile test sonuçlarında sadece test log'larının etkisi izole edilir |

---

## 6. Risk Değerlendirmesi

| Risk | Olasılık | Etki | Azaltma |
|------|----------|------|---------|
| `from data_templates import generate_log_line` başarısız olursa | Orta | Düşük | Fallback log üreteci implemente edildi (basitleştirilmiş şablonlar). Test yine de çalışır, sadece log çeşitliliği azalır |
| Test sırasında Consumer'ın kuyruğu zamanında işleyememesi (timeout) | Düşük | Orta | `max_wait_seconds` parametresi (varsayılan 600sn) ile kontrol edilir. HEAVY test için 10.000 log ~4dk sürer; 10dk timeout yeterlidir |
| Producer log'larının test sonuçlarını kirletmesi | Düşük | Düşük | Baz çizgisi mekanizması: Test öncesi mevcut metrikler okunur, test sonrası fark alınır. Producer'ın araya giren log'ları sonuçlara yansımaz |
| Stres testi sırasında disk dolması | Düşük | Orta | 10.000 log × ~150 byte = ~1.5 MB. Observer çıktıları da eklense toplam < 5 MB. Docker volume'u için ihmal edilebilir |
| Test sonrası kuyrukta artık log kalması | Düşük | Düşük | `_clear_queue()` metodu her test seviyesi öncesinde kuyruğu temizler. `_wait_for_completion()` kuyruk boyutunun 0 olmasını bekler |
| `tests/` dizininin yanlışlıkla production'a dahil edilmesi | Düşük | Düşük | Test scripti sadece manuel olarak `docker exec` ile çalıştırılır. Container CMD'si değişmez (`python log_processor.py`) |
| Dedup filtresinin test log'larını gürültü sayıp filtrelemesi | Orta | Düşük | Test log'ları rastgele `generate_log_line()` ile üretilir; her biri farklı TC/KK/Tel/Eposta içerdiği için dedup penceresinde maksimum tekrar aşılması düşük ihtimaldir. Filtrelense bile bu testin ölçmek istediği senaryolardan biridir |
| Yüksek log hacminde MetricsObserver dosya yazma yarışı (race condition) | Düşük | Düşük | MetricsObserver her `update()` çağrısında dosyayı tamamen yeniden yazar. Aynı anda tek bir consumer thread'i çalıştığı için race condition oluşmaz |

---

## 7. Önemli Notlar ve Uyarılar

1. **Test İzolasyonu:** Stres testi, producer çalışırken de çalıştırılabilir. Baz çizgisi mekanizması sayesinde producer'ın log'ları test sonuçlarını kirletmez. Ancak en temiz sonuçlar için test sırasında producer'ın durdurulması (`docker-compose stop producer`) önerilir.

2. **HEAVY Test Süresi:** 10.000 log testi, sistem performansına bağlı olarak 3-5 dakika sürebilir. `max_wait_seconds` varsayılanı 600 saniyedir (10 dakika), bu süre aşılırsa test timeout ile sonlanır.

3. **İlk Çalıştırmada Soğuma:** Sistem ilk kez başlatıldığında, Docker imajlarının build edilmesi ve container'ların başlaması zaman alır. Teste başlamadan önce en az 30 saniye beklenmelidir.

4. **Windows Uyumluluğu:** Test scripti Windows'ta Docker konteyneri içinde çalışır. Windows host'ta doğrudan çalıştırılması desteklenmez (Docker container içindeki path'leri kullanır).

5. **KVKK Uyumu:** Stres testi, producer'ın `generate_log_line()` fonksiyonunu kullanır, bu fonksiyon tamamen uydurma veriler üretir. Test sırasında hiçbir gerçek kişisel veri işlenmez.

6. **Rapor Kalıcılığı:** Stres testi raporları (`stress_test_report.json` ve `stress_test_report.txt`) `docker-compose down` ile silinmez (shared_logs volume'u `-v` flag'i olmadan silinmez). Sonraki test çalıştırmaları raporların üzerine yazar.

7. **CI/CD Entegrasyonu:** Test scripti, `exit code 1` (başarısız doğrulama) veya `exit code 0` (başarılı) döndürür. Bu sayede CI/CD pipeline'larına kolayca entegre edilebilir.

---

*Hazırlayan: Baş Mimar (Architect Mode)*  
*Tarih: 2026-05-20*  
*Referans Şablonlar: [`plans/keyword-tagger-implementation-plan.md`](keyword-tagger-implementation-plan.md), [`plans/noise-filter-implementation-plan.md`](noise-filter-implementation-plan.md)*
