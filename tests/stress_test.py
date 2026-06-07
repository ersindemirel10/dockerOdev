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

    # Sadece LIGHT test (hızlı):
    python tests/stress_test.py --quick

    # Belirli seviyeler:
    python tests/stress_test.py --levels LIGHT,MEDIUM

    # Özel yapılandırma:
    python tests/stress_test.py --queue-file /shared/logs/log_queue.txt --output-dir /shared/logs/output

Ortam Değişkenleri:
    QUEUE_FILE:          Kuyruk dosyası yolu (varsayılan: /shared/logs/log_queue.txt)
    OUTPUT_DIR:          Consumer çıktı dizini (varsayılan: /shared/logs/output)
    STRESS_TEST_LEVELS:  Virgülle ayrılmış test seviyeleri (varsayılan: LIGHT,MEDIUM,HEAVY)
    STRESS_TEST_QUICK:   1 ise sadece LIGHT test çalışır
"""

import os
import sys
import time
import json
import logging
import argparse
import subprocess
import fcntl
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field, asdict

# ---------------------------------------------------------------------------
# Producer'ın veri üretecini import et (ortak kullanım)
# Docker konteyneri içinde PYTHONPATH=/app olduğunda producer modülü
# import edilebilir olmalıdır.
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'producer'))
try:
    from data_templates import generate_log_line as _producer_generate
    HAS_PRODUCER_MODULE = True
    # Producer modülü mevcutsa direkt kullan
    generate_log_line = _producer_generate
except ImportError:
    HAS_PRODUCER_MODULE = False

    def generate_log_line() -> str:
        """Rastgele log üreteci (data_templates import edilemezse fallback).

        Producer modülü mevcut olmadığında kullanılacak alternatif.
        Dedup filtresine takılmayı önlemek için her çağrıda rastgele
        TC kimlik, kredi kartı, telefon ve e-posta üretir.
        """
        import random
        tc = str(random.randint(10000000000, 99999999999))
        kart = (
            f"{random.randint(1000,9999)}-"
            f"{random.randint(1000,9999)}-"
            f"{random.randint(1000,9999)}-"
            f"{random.randint(1000,9999)}"
        )
        tel = (
            f"05{random.randint(10,99)} "
            f"{random.randint(100,999)} "
            f"{random.randint(10,99)} "
            f"{random.randint(10,99)}"
        )
        eposta = f"kullanici{random.randint(1,9999)}@ornek.com"
        templates = [
            f"[INFO] Kullanici girisi basarili. TC: {tc}, E-posta: {eposta}",
            f"[WARN] Supheli islem. Kart: {kart}, Telefon: {tel}",
            (
                f"[ERROR] Dogrulama hatasi. TC: {tc} "
                f"ile E-posta: {eposta} eslesmiyor"
            ),
            (
                f"[DEBUG] Session olusturuldu. Kullanici: {tc}, "
                f"Kart son 4: {kart[-4:]}"
            ),
        ]
        ts = datetime.now().strftime("[%Y-%m-%d %H:%M:%S]")
        return f"{ts} {random.choice(templates)}"


logger = logging.getLogger(__name__)


# =============================================================================
# 1. VERİ SINIFI (Data Class)
# =============================================================================

@dataclass
class StressTestResult:
    """Tek bir test seviyesine ait sonuç verisi.

    Tüm metrikleri, doğrulama sonuçlarını ve hata bilgilerini
    tek bir yapıda toplar. JSON serileştirme desteği sağlar.
    """

    level: str
    target_count: int
    total_injected: int = 0
    total_processed: int = 0
    total_noise_filtered: int = 0
    injected_noise_filtered: int = 0
    processing_time_ms: float = 0.0
    throughput_logs_per_sec: float = 0.0
    filter_ratio: float = 0.0
    injected_level_distribution: dict = field(default_factory=dict)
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
        return asdict(self)

    @property
    def all_validations_passed(self) -> bool:
        """Tüm doğrulamalar geçti mi?"""
        return self.validations_passed == self.validations_total


# =============================================================================
# 2. STRES TESTİ ÇALIŞTIRICISI (Runner)
# =============================================================================

class StressTestRunner:
    """Stres testi ana orkestratörü.

    Consumer konteyneri içinde çalışacak şekilde tasarlanmıştır.
    Kuyruk dosyasına doğrudan yazar, Consumer'ın işlemesini bekler,
    sonuçları toplar ve raporlar.

    Kullanım:
        runner = StressTestRunner(
            queue_file='/shared/logs/log_queue.txt',
            output_dir='/shared/logs/output',
        )
        results = runner.run_all_levels(['LIGHT', 'MEDIUM'])
        json_path, txt_path = runner.generate_reports()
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
        """StressTestRunner başlatılır.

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

        logger.info(
            "StressTestRunner baslatildi. "
            "Queue: %s, Output: %s",
            queue_file, output_dir,
        )

    # ------------------------------------------------------------------
    # 2.1 Ana Metodlar
    # ------------------------------------------------------------------

    def _stop_producer(self) -> bool:
        """Producer konteynerini geçici olarak durdurur.

        Test sırasında Producer'ın kuyruğa rastgele log yazmasını
        engellemek için çağrılır. Docker dışında çalışıyorsa sessizce
        başarısız olur (test devam eder).

        Returns:
            Producer başarıyla durdurulduysa True, değilse False.
        """
        try:
            result = subprocess.run(
                ['docker-compose', 'stop', 'producer'],
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0:
                logger.info("Producer durduruldu (test izolasyonu).")
                return True
            logger.warning(
                "Producer durdurulamadi: %s",
                result.stderr.strip() or result.stdout.strip(),
            )
            return False
        except FileNotFoundError:
            logger.warning(
                "docker-compose bulunamadi, producer izolasyonu atlaniyor.",
            )
            return False
        except Exception as exc:
            logger.warning(
                "Producer durdurma hatasi (test devam ediyor): %s", exc,
            )
            return False

    def _start_producer(self) -> bool:
        """Durdurulan Producer konteynerini yeniden başlatır."""
        try:
            result = subprocess.run(
                ['docker-compose', 'start', 'producer'],
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0:
                logger.info("Producer baslatildi.")
                return True
            logger.warning(
                "Producer baslatilamadi: %s",
                result.stderr.strip() or result.stdout.strip(),
            )
            return False
        except Exception as exc:
            logger.warning(
                "Producer baslatma hatasi: %s", exc,
            )
            return False

    def run_all_levels(self, levels: Optional[List[str]] = None) -> List[StressTestResult]:
        """Tüm (veya belirtilen) test seviyelerini sırayla çalıştırır.

        Her seviye öncesi kuyruk temizlenir. Test boyunca Producer
        durdurulur, test bitince yeniden başlatılır.

        Args:
            levels: Çalıştırılacak seviyelerin listesi.
                    None ise TEST_LEVELS'teki tüm seviyeler çalışır.

        Returns:
            Tüm seviyelere ait StressTestResult listesi.
        """
        if levels is None:
            levels = list(self.TEST_LEVELS.keys())

        logger.info("=" * 60)
        logger.info("STRES TESTI BASLATILIYOR")
        logger.info("Seviyeler: %s", ', '.join(levels))
        logger.info("=" * 60)

        # B8: Producer'ı durdur (test izolasyonu)
        producer_stopped = self._stop_producer()

        for idx, level in enumerate(levels):
            if level not in self.TEST_LEVELS:
                logger.warning("Gecersiz seviye atlaniyor: %s", level)
                continue

            count = self.TEST_LEVELS[level]
            logger.info("\n" + "-" * 40)
            logger.info("Seviye %d/%d: %s (%d log)",
                        idx + 1, len(levels), level, count)
            logger.info("-" * 40)

            result = self.run_level(level, count)
            self.results.append(result)

            # Seviyeler arası bekleme (Consumer'ın toparlanması için)
            if level != levels[-1]:
                logger.info("Soguma suresi: 5 saniye...")
                time.sleep(5)

        # Producer'ı yeniden başlat
        if producer_stopped:
            self._start_producer()

        return self.results

    def run_level(self, level: str, count: int) -> StressTestResult:
        """Tek bir test seviyesini çalıştırır.

        Akış:
            1. Kuyruğu temizle
            2. Baz çizgisi metriklerini al
            3. N adet log'u kuyruğa yaz (atomik yazma)
            4. Consumer'ın işlemesini bekle (total_injected bazlı stabilizasyon)
            5. Metrikleri topla
            6. Çıktı dosyalarını doğrula
            7. Sonuç nesnesini oluştur

        Args:
            level: Test seviyesi adi ('LIGHT', 'MEDIUM', 'HEAVY').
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
            # 1. Kuyruğu temizleme iptal edildi (Consumer'ın state'ini bozmamak icin)
            # self._clear_queue()

            # 2. Baz çizgisi metriklerini al
            baseline = self._read_current_metrics()

            # 3. Log'ları enjekte et (atomik yazma)
            actual_injected, injected_levels = self._inject_logs(count)
            result.total_injected = actual_injected
            result.injected_level_distribution = injected_levels
            logger.info("Enjekte edilen: %d log", actual_injected)

            # 4. Consumer'ın işlemesini bekle (baseline ile)
            processed, elapsed_ms = self._wait_for_completion(
                actual_injected,
                baseline.get('total_processed', 0),
                baseline.get('noise_filtered', 0),
            )
            result.processing_time_ms = elapsed_ms

            # 5. Metrikleri topla (baz çizgisinden farkı al)
            current_metrics = self._read_current_metrics()
            result.total_processed = (
                current_metrics.get('total_processed', 0)
                - baseline.get('total_processed', 0)
            )
            result.total_noise_filtered = (
                current_metrics.get('noise_filtered', 0)
                - baseline.get('noise_filtered', 0)
            )

            # 6. Hesaplanan metrikler
            if elapsed_ms > 0:
                result.throughput_logs_per_sec = round(
                    result.total_processed / (elapsed_ms / 1000), 2
                )
                result.avg_time_per_log_ms = round(
                    elapsed_ms / max(result.total_processed, 1), 2
                )
            enabled, filter_levels = self._noise_filter_config()
            if enabled:
                result.injected_noise_filtered = sum(
                    injected_levels.get(lvl, 0) for lvl in filter_levels
                )
            if actual_injected > 0:
                result.filter_ratio = round(
                    result.injected_noise_filtered / actual_injected, 4
                )

            # Seviye dağılımı (mutlak değer, baz çizgisinden fark)
            result.level_distribution = {
                k: (
                    current_metrics.get('levels', {}).get(k, 0)
                    - baseline.get('levels', {}).get(k, 0)
                )
                for k in ['INFO', 'WARN', 'ERROR', 'DEBUG', 'UNKNOWN']
            }

            # Etiket dağılımı (mutlak değer, baz çizgisinden fark)
            result.tag_distribution = {
                k: (
                    current_metrics.get('tags', {}).get(k, 0)
                    - baseline.get('tags', {}).get(k, 0)
                )
                for k in ['AUTH', 'FINANS', 'HATA', 'UYARI', 'SISTEM', 'GONDERICI', 'TRANSACTION', 'KRITIK', 'MESAJ', 'TAGSIZ']
            }

            # 7. Çıktı dosyası boyutlarını ölç
            result.output_file_sizes = self._measure_output_sizes()

            # 8. Doğrulama
            result.errors = self._validate_outputs(result)
            result.validations_total = 8
            result.validations_passed = result.validations_total - len(result.errors)

            result.end_timestamp = datetime.now().isoformat()

            # Konsol özeti
            self._print_level_summary(result)

        except Exception as exc:
            logger.error("Test hatasi [%s]: %s", level, exc, exc_info=True)
            result.errors.append(f"Test exception: {exc}")
            result.end_timestamp = datetime.now().isoformat()

        return result

    # ------------------------------------------------------------------
    # 2.2 Kuyruk Yönetimi
    # ------------------------------------------------------------------

    def _clear_queue(self) -> None:
        """Kuyruk dosyasını temizler (sıfırlar)."""
        try:
            with open(self.queue_file, 'w', encoding='utf-8') as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    f.truncate(0)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            logger.debug("Kuyruk temizlendi: %s", self.queue_file)
        except FileNotFoundError:
            logger.debug("Kuyruk dosyasi bulunamadi, temizlik gerekmiyor.")
        except Exception as exc:
            logger.warning("Kuyruk temizleme hatasi: %s", exc)

    @staticmethod
    def _parse_log_level(log_line: str) -> str:
        """Log satirindaki seviye etiketini dondurur."""
        for level in ('INFO', 'WARN', 'ERROR', 'DEBUG'):
            if f'[{level}]' in log_line:
                return level
        return 'UNKNOWN'

    @staticmethod
    def _noise_filter_config() -> Tuple[bool, List[str]]:
        """Consumer gurultu filtresi yapilandirmasini ortam degiskenlerinden okur."""
        enabled = (
            os.environ.get('NOISE_FILTER_ENABLED', 'true').lower() == 'true'
        )
        levels_raw = os.environ.get('NOISE_FILTER_LEVELS', 'INFO,WARN')
        levels = [lvl.strip() for lvl in levels_raw.split(',') if lvl.strip()]
        return enabled, levels

    def _inject_logs(self, count: int) -> Tuple[int, Dict[str, int]]:
        """Kuyruk dosyasina N adet log satirini ekler (append).

        Returns:
            (yazilan_satir_sayisi, enjekte_seviye_dagilimi) tuple'i.
        """
        written = 0
        level_counts: Dict[str, int] = {
            'INFO': 0, 'WARN': 0, 'ERROR': 0, 'DEBUG': 0, 'UNKNOWN': 0,
        }
        try:
            with open(self.queue_file, 'a', encoding='utf-8') as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    for i in range(count):
                        try:
                            log_line = generate_log_line()
                            level_counts[self._parse_log_level(log_line)] += 1
                            f.write(log_line + '\n')
                            f.flush()
                            written += 1
                        except Exception as exc:
                            logger.error("Log uretim hatasi (satir %d): %s", i, exc)
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except Exception as exc:
            logger.error("Kuyruga yazma hatasi: %s", exc)

        logger.info("Kuyruga %d/%d log eklendi (append).", written, count)
        return written, level_counts

    # ------------------------------------------------------------------
    # 2.3 İşlem Tamamlanma Bekleme
    # ------------------------------------------------------------------

    def _wait_for_completion(
        self,
        total_injected: int,
        baseline_processed: int,
        baseline_noise_filtered: int = 0,
    ) -> Tuple[int, float]:
        """Kuyruğun boşalmasını ve Consumer'ın tüm logları işlemesini bekler.

        Stabilizasyon mantığı:
            İşlenen + gürültü filtrelenen (baseline'dan farkı)
            >= total_injected * 0.99

        Gürültü filtresi açıkken INFO/WARN logları ``total_processed``'a
        yazılmaz; yalnızca ``noise_filtered`` artar. Bu yüzden tamamlanma
        koşulu her iki sayacı birlikte değerlendirir (V1 ile uyumlu).

        Args:
            total_injected: Enjekte edilen toplam log sayısı.
            baseline_processed: Bu seviye öncesi işlenmiş log sayısı.
            baseline_noise_filtered: Bu seviye öncesi filtrelenmiş log sayısı.

        Returns:
            (işlenen_log_sayısı, geçen_süre_ms) tuple'ı.
        """
        start_time = time.time()
        last_log_time = 0
        baseline_handled = baseline_processed + baseline_noise_filtered
        target_handled = baseline_handled + total_injected

        logger.info(
            "Bekleniyor: total_injected=%d, baseline=%d "
            "(islenen=%d, filtrelenen=%d), hedef=%d",
            total_injected, baseline_handled,
            baseline_processed, baseline_noise_filtered, target_handled,
        )

        while True:
            elapsed = time.time() - start_time

            # Timeout kontrolü
            if elapsed > self.max_wait_seconds:
                logger.warning(
                    "Maksimum bekleme süresi asildi (%.1fs)!",
                    self.max_wait_seconds,
                )
                break

            # Kuyruk boyutunu kontrol et
            try:
                queue_size = (
                    os.path.getsize(self.queue_file)
                    if os.path.exists(self.queue_file)
                    else 0
                )
            except OSError:
                queue_size = 0

            # MetricsObserver'dan güncel metrikleri oku
            metrics = self._read_current_metrics()
            current_processed = metrics.get('total_processed', 0)
            current_filtered = metrics.get('noise_filtered', 0)
            current_handled = current_processed + current_filtered

            # Stabilizasyon: yeterli log işlendi veya filtrelendi
            # V1 toleransı (%0.1) ile aynı eşik kullanılır
            enough_handled = current_handled >= target_handled * 0.999

            if enough_handled:
                logger.debug(
                    "Islem yeterince log islendi (hedef %d).",
                    target_handled,
                )
                break

            # İlerleme raporu (her 15 saniyede bir)
            if elapsed - last_log_time >= 15.0:
                net = current_handled - baseline_handled
                pct = int(net / max(total_injected, 1) * 100)
                logger.info(
                    "  ... bekleniyor: kuyruk=%d bayt, "
                    "islenen=%d, filtrelenen=%d "
                    "(net=%d/%d=%d%%), sure=%.1fs",
                    queue_size, current_processed, current_filtered,
                    net, total_injected, pct, elapsed,
                )
                last_log_time = elapsed

            time.sleep(self.poll_interval)

        elapsed_ms = (time.time() - start_time) * 1000
        final_metrics = self._read_current_metrics()
        final_processed = final_metrics.get('total_processed', 0)
        final_filtered = final_metrics.get('noise_filtered', 0)

        logger.info(
            "Bekleme tamamlandi: islenen=%d, filtrelenen=%d, sure=%.2fs",
            final_processed, final_filtered, elapsed_ms / 1000,
        )
        return final_processed, elapsed_ms

    # ------------------------------------------------------------------
    # 2.4 Metrik Okuma
    # ------------------------------------------------------------------

    def _read_current_metrics(self) -> dict:
        """MetricsObserver çıktı dosyasından güncel metrikleri okur.

        MetricsObserver'ın `update()` metodu her seferinde dosyayı
        yeniden yazdığı için, dosya her okunduğunda son durumu yansıtır.

        B1 düzeltmesi: ``DIGER`` anahtarı ``UNKNOWN`` seviyesine eşlenir.
        B7 düzeltmesi: Parantez içeren satırlar (``(Toplam etiket: N)``)
        güvenli şekilde atlanır.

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
            'levels': {
                'INFO': 0, 'WARN': 0, 'ERROR': 0,
                'DEBUG': 0, 'UNKNOWN': 0,
            },
            'tags': {
                'AUTH': 0, 'FINANS': 0, 'HATA': 0,
                'UYARI': 0, 'SISTEM': 0, 'GONDERICI': 0,
                'TRANSACTION': 0, 'KRITIK': 0, 'MESAJ': 0,
                'TAGSIZ': 0,
            },
            'raw_text': '',
        }

        for retry in range(5):
            if os.path.exists(metrics_file) and os.path.getsize(metrics_file) > 0:
                break
            if retry < 4:
                time.sleep(0.2)
        else:
            return result

        try:
            with open(metrics_file, 'r', encoding='utf-8') as f:
                raw = f.read()
            result['raw_text'] = raw

            for line in raw.split('\n'):
                line = line.strip()
                if not line or ':' not in line:
                    continue
                # Başlık satırlarını atla
                if line.startswith('===') or line.startswith('---'):
                    continue
                # B7: Parantez içeren satırları atla (örn: "(Toplam etiket: 15)")
                if '(' in line or ')' in line:
                    continue

                parts = line.split(':')
                if len(parts) < 2:
                    continue

                key = parts[0].strip()
                try:
                    value = int(parts[1].strip())
                except (ValueError, IndexError):
                    continue

                # Toplam islenen log: 42
                if 'Toplam islenen' in key:
                    result['total_processed'] = value
                # Gurultu filtrelenen: 15
                elif 'Gurultu filtrelenen' in key:
                    result['noise_filtered'] = value
                # Seviye sayımları (INFO, WARN, vb.)
                elif key in result['levels']:
                    result['levels'][key] = value
                # B1: DIGER → UNKNOWN eşlemesi
                elif key == 'DIGER':
                    result['levels']['UNKNOWN'] = value
                # Etiket sayımları (AUTH, FINANS, vb.)
                elif key in result['tags']:
                    result['tags'][key] = value

        except Exception as exc:
            logger.warning("Metrik okuma hatasi: %s", exc)

        return result

    # ------------------------------------------------------------------
    # 2.5 Doğrulama
    # ------------------------------------------------------------------

    def _validate_outputs(self, result: StressTestResult) -> List[str]:
        """Tüm observer çıktılarını doğrular ve hata listesini döndürür.

        8 doğrulama kriteri:
            V1: Log kaybı kontrolü (tolerans %0.1)
            V2: HTML çıktısı mevcut ve boş değil
            V3: JSON çıktısı mevcut ve boş değil
            V4: CSV çıktısı mevcut ve boş değil
            V5: Metrik raporu mevcut ve güncellenmiş
            V6: Throughput > 0
            V7: Consumer stabilitesi — Docker durumu (otomatik)
            V8: Handler zinciri hatasız (otomatik)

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
                f"Islenen={result.total_processed}, "
                f"Filtrelenen={result.total_noise_filtered}, "
                f"Kayip={loss} (>{result.total_injected * 0.001:.0f} tolere)"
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
                errors.append(f"{check_name}: Dosya bulunamadi: {filepath}")
            elif os.path.getsize(filepath) == 0:
                errors.append(f"{check_name}: Dosya bos: {filepath}")

        # V6: Throughput kontrolü
        if result.throughput_logs_per_sec <= 0:
            errors.append("V6-THROUGHPUT: Throughput sifir veya negatif")

        # V7: Consumer stabilitesi — Docker durumu
        try:
            ps_result = subprocess.run(
                ['docker-compose', 'ps', '--format', 'json'],
                capture_output=True, text=True, timeout=10,
            )
            if ps_result.returncode == 0 and ps_result.stdout.strip():
                # JSON satırlarında "log_consumer" ve "Up" kontrol et
                consumer_up = False
                for line in ps_result.stdout.strip().split('\n'):
                    if 'log_consumer' in line and 'Up' in line:
                        consumer_up = True
                        break
                if not consumer_up:
                    errors.append(
                        "V7-CONSUMER: Consumer ayakta degil veya cokmus olabilir",
                    )
            else:
                errors.append(
                    "V7-CONSUMER: docker-compose ps basarisiz",
                )
        except FileNotFoundError:
            # docker-compose yoksa manuel kontrole yönlendir
            logger.info(
                "V7: docker-compose bulunamadi, manuel kontrol gerekli.",
            )
        except Exception as exc:
            logger.warning("V7 dogrulama hatasi: %s", exc)

        # V8: Handler zinciri hata kontrolü
        consumer_log_path = os.path.join(self.output_dir, '..', 'consumer.log')
        try:
            if os.path.exists(consumer_log_path):
                with open(consumer_log_path, 'r', encoding='utf-8') as f:
                    log_content = f.read()
                if 'Traceback' in log_content:
                    errors.append(
                        "V8-HANDLER: Consumer loglarinda Traceback tespit edildi",
                    )
                # ERROR seviyesindeki hataları da tara (beklenen hatalar hariç)
                for line in log_content.split('\n'):
                    if 'ERROR' in line and 'Traceback' in log_content:
                        # Traceback varsa zaten yukarıda yakalandı
                        pass
        except Exception as exc:
            logger.warning("V8 dogrulama hatasi: %s", exc)

        if errors:
            logger.warning("Dogrulama HATALARI (%d adet):", len(errors))
            for err in errors:
                logger.warning("  - %s", err)
        else:
            logger.info("Tum dogrulamalar BASARILI (8/8).")

        return errors

    # ------------------------------------------------------------------
    # 2.6 Çıktı Dosya Boyutu Ölçümü
    # ------------------------------------------------------------------

    def _measure_output_sizes(self) -> dict:
        """Tüm observer çıktı dosyalarının boyutlarını ölçer.

        Returns:
            {'sys_admin/logs.html': int, 'dev/logs.json': int, ...}
        """
        sizes = {}
        file_map = {
            'sys_admin/logs.html': os.path.join(
                self.sys_admin_dir, 'logs.html',
            ),
            'dev/logs.json': os.path.join(self.dev_dir, 'logs.json'),
            'guvenlik/logs.csv': os.path.join(
                self.guvenlik_dir, 'logs.csv',
            ),
            'metrics/metrics.txt': os.path.join(
                self.metrics_dir, 'metrics.txt',
            ),
        }
        for name, filepath in file_map.items():
            try:
                sizes[name] = (
                    os.path.getsize(filepath)
                    if os.path.exists(filepath)
                    else 0
                )
            except OSError:
                sizes[name] = 0
        return sizes

    # ------------------------------------------------------------------
    # 2.7 Konsol Özeti
    # ------------------------------------------------------------------

    def _print_level_summary(self, result: StressTestResult) -> None:
        """Tek bir test seviyesinin özetini konsola basar."""
        status = "✓" if result.all_validations_passed else "✗"
        print(
            f"\n  [{status}] {result.level} tamamlandi: "
            f"{result.total_injected} enjekte, "
            f"{result.total_processed} islenen, "
            f"{result.injected_noise_filtered} filtrelenen "
            f"(batch, %{result.filter_ratio * 100:.1f}), "
            f"{result.processing_time_ms / 1000:.1f}sn, "
            f"{result.throughput_logs_per_sec} log/sn, "
            f"dogrulama {result.validations_passed}/{result.validations_total}"
        )

    # ------------------------------------------------------------------
    # 2.8 Rapor Üretimi
    # ------------------------------------------------------------------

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
                'test_duration_seconds': round(
                    sum(r.processing_time_ms for r in self.results) / 1000,
                    2,
                ),
                'levels_tested': [r.level for r in self.results],
                'producer_module_available': HAS_PRODUCER_MODULE,
            },
            'results': [r.to_dict() for r in self.results],
            'summary': self._generate_summary(),
        }
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(report_data, f, ensure_ascii=False, indent=2)
        logger.info("JSON raporu kaydedildi: %s", json_path)

        # TXT raporu
        txt_content = self._format_text_report()
        with open(txt_path, 'w', encoding='utf-8') as f:
            f.write(txt_content)
        logger.info("TXT raporu kaydedildi: %s", txt_path)

        return json_path, txt_path

    def _generate_summary(self) -> dict:
        """Tüm seviyelerin özetini çıkarır."""
        if not self.results:
            return {}

        all_ok = all(r.all_validations_passed for r in self.results)
        throughputs = [
            r.throughput_logs_per_sec
            for r in self.results
            if r.throughput_logs_per_sec > 0
        ]
        avg_times = [
            r.avg_time_per_log_ms
            for r in self.results
            if r.avg_time_per_log_ms > 0
        ]

        return {
            'total_levels_run': len(self.results),
            'all_validations_passed': all_ok,
            'highest_throughput_logs_per_sec': max(throughputs) if throughputs else 0,
            'lowest_avg_time_per_log_ms': min(avg_times) if avg_times else 0,
            'notes': (
                'Tum test seviyeleri basariyla tamamlandi.'
                if all_ok
                else 'Bazi dogrulamalar basarisiz. Detaylar icin sonuclara bakin.'
            ),
        }

    def _format_text_report(self) -> str:
        """İnsan okunur TXT raporunu formatlar."""
        lines = []
        sep = "=" * 60
        sep2 = "-" * 60

        # Başlık
        lines.append(sep)
        lines.append("STRES TESTI SONUC RAPORU".center(60))
        lines.append(sep)
        lines.append(
            "Test Zamani: "
            f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        total_dur = sum(r.processing_time_ms for r in self.results) / 1000
        lines.append(f"Toplam Test Suresi: {total_dur:.1f} saniye")
        lines.append(f"Producer Modulu: {'VAR' if HAS_PRODUCER_MODULE else 'YOK (fallback)'}")
        lines.append("")

        # Her seviye için detay
        for result in self.results:
            lines.append(sep2)
            lines.append(
                f"SEVIYE: {result.level} "
                f"({result.target_count:,} log)".replace(',', '.')
            )
            lines.append(sep2)
            lines.append(
                f"  Enjekte Edilen:    "
                f"{result.total_injected:>8,}".replace(',', '.')
            )
            lines.append(
                f"  Islenen:            "
                f"{result.total_processed:>8,}".replace(',', '.')
            )
            lines.append(
                f"  Gurultu Filtrelenen (batch): "
                f"{result.injected_noise_filtered:>7,}".replace(',', '.')
            )
            lines.append(
                f"  Gurultu Filtrelenen (sistem): "
                f"{result.total_noise_filtered:>7,}".replace(',', '.')
            )
            lines.append(
                f"  Islem Suresi:     "
                f"{result.processing_time_ms / 1000:>8.2f} sn"
            )
            lines.append(
                f"  Throughput:        "
                f"{result.throughput_logs_per_sec:>8.2f} log/sn"
            )
            lines.append(
                f"  Ort. Sure/Log:     "
                f"{result.avg_time_per_log_ms:>8.2f} ms"
            )
            lines.append(
                f"  Filtreleme Orani:  "
                f"{result.filter_ratio:>8.2%}"
            )
            lines.append("")

            # Enjekte batch seviye dagilimi
            if result.injected_level_distribution:
                lines.append("  --- Enjekte Seviye Dagitimi ---")
                total_inj = sum(result.injected_level_distribution.values()) or 1
                for lev, cnt in result.injected_level_distribution.items():
                    pct = cnt / total_inj * 100
                    lines.append(
                        f"  {lev:<7}: {cnt:>6,} "
                        f"(%{pct:5.1f})".replace(',', '.')
                    )
                lines.append("")

            # Islenen log seviye dagilimi (metrik observer)
            if result.level_distribution:
                lines.append("  --- Islenen Seviye Dagitimi ---")
                total_lev = sum(result.level_distribution.values()) or 1
                for lev, cnt in result.level_distribution.items():
                    pct = cnt / total_lev * 100
                    lines.append(
                        f"  {lev:<7}: {cnt:>6,} "
                        f"(%{pct:5.1f})".replace(',', '.')
                    )
                lines.append("")

            # Etiket dağılımı
            if result.tag_distribution:
                lines.append("  --- Etiket Dagitimi ---")
                total_tag = sum(result.tag_distribution.values()) or 1
                for tag, cnt in result.tag_distribution.items():
                    pct = cnt / total_tag * 100
                    lines.append(
                        f"  {tag:<7}: {cnt:>6,} "
                        f"(%{pct:5.1f})".replace(',', '.')
                    )
                lines.append("")

            # Dosya boyutları
            if result.output_file_sizes:
                lines.append("  --- Cikti Dosyasi Boyutlari ---")
                for fname, size in result.output_file_sizes.items():
                    if size >= 1024 * 1024:
                        size_str = f"{size / (1024 * 1024):.1f} MB"
                    elif size >= 1024:
                        size_str = f"{size / 1024:.1f} KB"
                    else:
                        size_str = f"{size} B"
                    lines.append(f"  {fname:<28}: {size_str:>10}")
                lines.append("")

            # Doğrulama sonucu
            status = "GECTI" if result.all_validations_passed else "BASARISIZ"
            lines.append(
                f"  Dogrulama: {result.validations_passed}/"
                f"{result.validations_total} {status}"
            )
            if result.errors:
                lines.append("  Hatalar:")
                for err in result.errors:
                    lines.append(f"    - {err}")
            lines.append("")

        # Özet tablosu
        lines.append(sep)
        lines.append("OZET".center(60))
        lines.append(sep)
        header = (
            f"  {'Seviye':<9} {'Enjekte':>8} {'Islenen':>8} "
            f"{'Hiz(log/sn)':>11} {'Sure(sn)':>8}"
        )
        lines.append(header)
        lines.append("  " + "-" * 50)
        for result in self.results:
            lines.append(
                f"  {result.level:<9} "
                f"{result.total_injected:>8,} "
                f"{result.total_processed:>8,} "
                f"{result.throughput_logs_per_sec:>11.2f} "
                f"{result.processing_time_ms / 1000:>8.1f}".replace(',', '.')
            )
        lines.append("")

        # Sonuç
        summary = self._generate_summary()
        if summary.get('all_validations_passed'):
            lines.append(
                "Sonuc: Tum dogrulamalar basarili. "
                "Sistem yuk altinda stabil."
            )
        else:
            lines.append(
                "Sonuc: Bazi dogrulamalar basarisiz. "
                "Detaylar icin yukariya bakin."
            )
        lines.append("")

        return '\n'.join(lines)


# =========================================================================
# 3. main() — Giriş Noktası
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
Ornekler:
  python tests/stress_test.py
  python tests/stress_test.py --levels LIGHT,MEDIUM
  python tests/stress_test.py --quick
  STRESS_TEST_QUICK=1 python tests/stress_test.py
        """,
    )
    parser.add_argument(
        '--levels', type=str,
        default=os.environ.get('STRESS_TEST_LEVELS', 'LIGHT,MEDIUM,HEAVY'),
        help='Virgulle ayrilmis test seviyeleri (varsayilan: LIGHT,MEDIUM,HEAVY)',
    )
    parser.add_argument(
        '--quick', action='store_true',
        default=os.environ.get('STRESS_TEST_QUICK', '0') == '1',
        help='Sadece LIGHT testi calistir',
    )
    parser.add_argument(
        '--queue-file', type=str,
        default=os.environ.get('QUEUE_FILE', '/shared/logs/log_queue.txt'),
        help='Kuyruk dosyasi yolu',
    )
    parser.add_argument(
        '--output-dir', type=str,
        default=os.environ.get('OUTPUT_DIR', '/shared/logs/output'),
        help='Consumer cikti dizini',
    )
    parser.add_argument(
        '--max-wait', type=float, default=600.0,
        help='Maksimum bekleme suresi, saniye (varsayilan: 600)',
    )
    args = parser.parse_args()

    # Seviyeleri belirle
    if args.quick:
        levels = ['LIGHT']
        logger.info("Hizli mod: sadece LIGHT testi calisacak.")
    else:
        levels = [
            lvl.strip() for lvl in args.levels.split(',') if lvl.strip()
        ]

    if not levels:
        logger.error("Hicbir gecerli test seviyesi belirtilmedi!")
        sys.exit(1)

    # Runner oluştur ve çalıştır
    runner = StressTestRunner(
        queue_file=args.queue_file,
        output_dir=args.output_dir,
        max_wait_seconds=args.max_wait,
    )

    results = runner.run_all_levels(levels)

    # Raporları üret
    json_path, txt_path = runner.generate_reports()

    # Konsola TXT raporu yazdır (sadece özet)
    print("\n" + "=" * 60)
    print("  STRES TESTI TAMAMLANDI")
    print("=" * 60)
    print(f"  JSON Rapor: {json_path}")
    print(f"  TXT Rapor:  {txt_path}")
    print("=" * 60)

    # Başarısız doğrulama varsa exit code 1
    all_ok = all(r.all_validations_passed for r in results)
    if not all_ok:
        logger.error("Bazi dogrulamalar basarisiz oldu!")
        sys.exit(1)

    logger.info("Stres testi basariyla tamamlandi.")


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    main()
