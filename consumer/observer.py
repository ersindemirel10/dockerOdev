import os
from abc import ABC, abstractmethod
from datetime import datetime


class LogObserver(ABC):
    """Observer Pattern icin soyut gozlemci sinifi.
    
    LogProcessor tarafindan notify edildiginde tetiklenir.
    Concrete observer'lar bu sinifi extend ederek islenmis log satirlarini
    farkli cikti ortamlarina yonlendirir.
    """

    @abstractmethod
    def update(self, log_line: str) -> None:
        """Subject (LogProcessor) tarafindan yeni bir log satiri islendiginde cagrilir.

        Args:
            log_line: Chain of Responsibility'den gecmis, maskelenmis log satiri.
        """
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


class ConsoleObserver(LogObserver):
    """Islenmis log satirini konsola yazdiran observer.
    
    Konsol observer'i tum rolleri gosterir (filtreleme yapmaz).
    """

    def update(self, log_line: str) -> None:
        """Islenmis log satirini konsola yazdirir.

        Rol isaretcileriyle birlikte (ham) enriched log satirini gosterir.

        Args:
            log_line: Maskelenmis ve rol isaretcisi eklenmis log satiri.
        """
        # Rol isaretcileriyle birlikte enriched satiri yazdir
        print(f"[PROCESSED] {log_line}")

    @staticmethod
    def _strip_role_markers(log_line: str) -> str:
        """Log satirindaki rol isaretcilerini temizler.

        Args:
            log_line: Rol isaretcileri eklenmis log satiri.

        Returns:
            Rol isaretcilerinden arindirilmis temiz log satiri.
        """
        # SYS_YON: {~ ... ~}
        if log_line.startswith('{~') and log_line.endswith('~}'):
            return log_line[2:-2].strip()
        # DEV: { ... }
        elif log_line.startswith('{') and log_line.endswith('}'):
            return log_line[1:-1].strip()
        # GUV: < ... >
        elif log_line.startswith('<') and log_line.endswith('>'):
            return log_line[1:-1].strip()
        return log_line


class HtmlLogObserver(LogObserver):
    """Islenmis log satirlarini HTML formatinda output/sys_admin/ altina yazar.

    Yalnizca SYS_YON (``{~``) rol isaretcisi iceren loglari isler.
    Rol isaretcilerini temizleyerek sadece log mesajini HTML'e ekler.
    """

    # Bu observer'in filtreleyecegi rol prefix'i
    ROLE_PREFIX: str = '{~'

    def __init__(self, output_dir: str) -> None:
        """HtmlLogObserver baslatilir.

        Args:
            output_dir: Output dizininin kok yolu (/shared/logs/output).
        """
        self.output_dir: str = os.path.join(output_dir, 'sys_admin')
        os.makedirs(self.output_dir, exist_ok=True)
        self.output_file: str = os.path.join(self.output_dir, 'logs.html')
        self._write_header()

    def _write_header(self) -> None:
        """HTML dosyasina baslik ve stil bilgilerini yazar."""
        with open(self.output_file, 'w', encoding='utf-8') as f:
            f.write("""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<title>Islenmis Loglar - Sys Admin</title>
<style>
body { font-family: monospace; background: #1e1e1e; color: #d4d4d4; padding: 20px; }
.log-entry { border-bottom: 1px solid #333; padding: 8px 0; }
.timestamp { color: #569cd6; }
.info { color: #4ec9b0; }
.warn { color: #dcdcaa; }
.error { color: #f44747; }
.debug { color: #9b9b9b; }
</style>
</head>
<body>
<h1>Islenmis Log Kayitlari</h1>
<div id="logs">
""")

    def update(self, log_line: str) -> None:
        """SYS_YON rolune ait loglari HTML dosyasina ekler.

        Args:
            log_line: Rol isaretcisi eklenmis maskelenmis log satiri.
        """
        # Sadece SYS_YON ({~) rolune ait loglari isle
        if not log_line.startswith(self.ROLE_PREFIX):
            return

        # Rol isaretcilerini koru (HTML entity donusumu yapilmadi, guvenli karakterler {, ~, })
        clean_line = log_line

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        css_class = "info"
        if "[WARN]" in clean_line:
            css_class = "warn"
        elif "[ERROR]" in clean_line:
            css_class = "error"
        elif "[DEBUG]" in clean_line:
            css_class = "debug"

        with open(self.output_file, 'a', encoding='utf-8') as f:
            f.write(f'<div class="log-entry {css_class}">'
                    f'<span class="timestamp">{timestamp}</span> - '
                    f'{clean_line}</div>\n')
            f.flush()


class JsonLogObserver(LogObserver):
    """Islenmis log satirlarini JSON formatinda output/dev/ altina yazar.

    Yalnizca DEV (``{ ``) rol isaretcisi iceren loglari isler.
    Rol isaretcilerini temizleyerek sadece log mesajini JSON'a ekler.
    """

    # Bu observer'in filtreleyecegi rol prefix'i
    ROLE_PREFIX: str = '{ '

    def __init__(self, output_dir: str) -> None:
        """JsonLogObserver baslatilir.

        Args:
            output_dir: Output dizininin kok yolu (/shared/logs/output).
        """
        self.output_dir: str = os.path.join(output_dir, 'dev')
        os.makedirs(self.output_dir, exist_ok=True)
        self.output_file: str = os.path.join(self.output_dir, 'logs.json')
        # B4: Dosyayi hemen olustur (ilk update() beklenmez)
        if not os.path.exists(self.output_file):
            with open(self.output_file, 'w', encoding='utf-8') as f:
                pass

    def update(self, log_line: str) -> None:
        """DEV rolune ait loglari JSON formatinda ekler.

        Args:
            log_line: Rol isaretcisi eklenmis maskelenmis log satiri.
        """
        # Sadece DEV ({ ) rolune ait loglari isle
        if not log_line.startswith(self.ROLE_PREFIX):
            return

        # Rol isaretcilerini koru (JSON icinde {, }, <, > guvenli karakterlerdir)
        clean_line = log_line

        import json
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = {
            "timestamp": timestamp,
            "message": clean_line,
            "level": self._extract_level(clean_line),
        }
        with open(self.output_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps(log_entry, ensure_ascii=False) + '\n')
            f.flush()

    @staticmethod
    def _extract_level(log_line: str) -> str:
        """Log satirindaki seviye bilgisini cikarir.

        Args:
            log_line: Log satiri.

        Returns:
            Log seviyesi (INFO, WARN, ERROR, DEBUG, UNKNOWN).
        """
        if "[WARN]" in log_line:
            return "WARN"
        elif "[ERROR]" in log_line:
            return "ERROR"
        elif "[DEBUG]" in log_line:
            return "DEBUG"
        elif "[INFO]" in log_line:
            return "INFO"
        return "UNKNOWN"


class CsvLogObserver(LogObserver):
    """Islenmis log satirlarini CSV formatinda output/guvenlik/ altina yazar.

    Yalnizca GUV (``< ``) rol isaretcisi iceren loglari isler.
    Rol isaretcilerini temizleyerek sadece log mesajini CSV'ye ekler.
    """

    # Bu observer'in filtreleyecegi rol prefix'i
    ROLE_PREFIX: str = '< '

    def __init__(self, output_dir: str) -> None:
        """CsvLogObserver baslatilir.

        Args:
            output_dir: Output dizininin kok yolu (/shared/logs/output).
        """
        self.output_dir: str = os.path.join(output_dir, 'guvenlik')
        os.makedirs(self.output_dir, exist_ok=True)
        self.output_file: str = os.path.join(self.output_dir, 'logs.csv')
        self._write_header()

    def _write_header(self) -> None:
        """CSV dosyasina baslik satirini yazar."""
        with open(self.output_file, 'w', encoding='utf-8') as f:
            f.write("timestamp,level,message\n")

    def update(self, log_line: str) -> None:
        """GUV rolune ait loglari CSV formatinda ekler.

        Args:
            log_line: Rol isaretcisi eklenmis maskelenmis log satiri.
        """
        # Sadece GUV (< ) rolune ait loglari isle
        if not log_line.startswith(self.ROLE_PREFIX):
            return

        # Rol isaretcilerini koru (CSV icinde <, > guvenli karakterlerdir)
        clean_line = log_line

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        level = self._extract_level(clean_line)
        # CSV enjeksiyonuna karsi mesaji quote icine al
        safe_message = clean_line.replace('"', '""')
        with open(self.output_file, 'a', encoding='utf-8') as f:
            f.write(f'"{timestamp}","{level}","{safe_message}"\n')
            f.flush()

    @staticmethod
    def _extract_level(log_line: str) -> str:
        """Log satirindaki seviye bilgisini cikarir.

        Args:
            log_line: Log satiri.

        Returns:
            Log seviyesi (INFO, WARN, ERROR, DEBUG, UNKNOWN).
        """
        if "[WARN]" in log_line:
            return "WARN"
        elif "[ERROR]" in log_line:
            return "ERROR"
        elif "[DEBUG]" in log_line:
            return "DEBUG"
        elif "[INFO]" in log_line:
            return "INFO"
        return "UNKNOWN"


class MetricsObserver(LogObserver):
    """Islenmis log satirlarindan satir bazli performans metrikleri toplar
    ve output/metrics/ altina yazar.

    MetricsObserver tum rolleri sayar (filtreleme yapmaz).
    Rol isaretcilerini temizleyerek sayim yapar.
    """

    def __init__(self, output_dir: str) -> None:
        """MetricsObserver baslatilir.

        Args:
            output_dir: Output dizininin kok yolu (/shared/logs/output).
        """
        self.output_dir: str = os.path.join(output_dir, 'metrics')
        os.makedirs(self.output_dir, exist_ok=True)
        self.metrics_file: str = os.path.join(self.output_dir, 'metrics.txt')
        # B4: Dosyayi hemen olustur (ilk update() beklenmez)
        if not os.path.exists(self.metrics_file):
            with open(self.metrics_file, 'w', encoding='utf-8') as f:
                pass
        self._counts: dict = {"INFO": 0, "WARN": 0, "ERROR": 0, "DEBUG": 0, "UNKNOWN": 0}
        self._tag_counts: dict = {"AUTH": 0, "FINANS": 0, "HATA": 0, "UYARI": 0, "SISTEM": 0, "TAGSIZ": 0}
        self._noise_filtered: int = 0  # Gürültü filtresine takılan log sayısı

    @staticmethod
    def _extract_tags(log_line: str) -> list:
        """Log satirindaki [TAGS:...] bolumunu ayristirir.

        Args:
            log_line: Etiketlerin aranacagi log satiri.

        Returns:
            Etiket adlari listesi (orn. ``['AUTH', 'FINANS']``).
            Etiket bulunamazsa bos liste doner.
        """
        import re
        match = re.search(r'\[TAGS:([A-Z,]+)\]', log_line)
        if match:
            return match.group(1).split(',')
        return []

    def _clean_log_line(self, log_line: str) -> str:
        """Log satirindaki rol isaretcilerini temizler.

        Args:
            log_line: Rol isaretcileri eklenmis log satiri.

        Returns:
            Rol isaretcilerinden arindirilmis temiz log satiri.
        """
        # SYS_YON: {~ ... ~}
        if log_line.startswith('{~') and log_line.endswith('~}'):
            return log_line[2:-2].strip()
        # DEV: { ... }
        elif log_line.startswith('{') and log_line.endswith('}'):
            return log_line[1:-1].strip()
        # GUV: < ... >
        elif log_line.startswith('<') and log_line.endswith('>'):
            return log_line[1:-1].strip()
        return log_line

    def on_noise_filtered(self, original_line: str) -> None:
        """Gürültü filtresine takılan logları sayar.

        KVKK uyumu gereği orijinal log satırını KESİNLİKLE depolamaz,
        yalnızca sayacı artırır.

        Args:
            original_line: Filtrelenen orijinal log satırı (kullanılmaz).
        """
        self._noise_filtered += 1

    def update(self, log_line: str) -> None:
        """Log satirini isler ve metrikleri gunceller.

        Tum rollerden gelen loglari sayar (filtreleme yapmaz).
        Rol isaretcilerini temizleyerek sayim yapar.
        Ayrica etiket bazli istatistik toplar.

        Args:
            log_line: Rol isaretcisi eklenmis maskelenmis log satiri.
        """
        # Rol isaretcilerini temizle
        clean_line = self._clean_log_line(log_line)

        level = self._extract_level(clean_line)
        self._counts[level] += 1

        # Etiket bazli sayim
        tags = self._extract_tags(clean_line)
        if tags:
            for tag in tags:
                if tag in self._tag_counts:
                    self._tag_counts[tag] += 1
        else:
            self._tag_counts["TAGSIZ"] += 1

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        total = sum(self._counts.values())
        tag_total = sum(self._tag_counts.values())

        with open(self.metrics_file, 'w', encoding='utf-8') as f:
            f.write(f"=== Metrik Raporu ({timestamp}) ===\n")
            f.write(f"Toplam islenen log: {total}\n")
            f.write(f"  INFO : {self._counts['INFO']}\n")
            f.write(f"  WARN : {self._counts['WARN']}\n")
            f.write(f"  ERROR: {self._counts['ERROR']}\n")
            f.write(f"  DEBUG: {self._counts['DEBUG']}\n")
            f.write(f"  DIGER: {self._counts['UNKNOWN']}\n")
            f.write(f"  Gurultu filtrelenen: {self._noise_filtered}\n")
            f.write(f"--- Etiket Dagilimi ---\n")
            f.write(f"  AUTH  : {self._tag_counts['AUTH']}\n")
            f.write(f"  FINANS: {self._tag_counts['FINANS']}\n")
            f.write(f"  HATA  : {self._tag_counts['HATA']}\n")
            f.write(f"  UYARI : {self._tag_counts['UYARI']}\n")
            f.write(f"  SISTEM: {self._tag_counts['SISTEM']}\n")
            f.write(f"  TAGSIZ: {self._tag_counts['TAGSIZ']}\n")
            f.write(f"  (Toplam etiket: {tag_total})\n")
            f.write("=" * 40 + "\n")
            f.flush()

    @staticmethod
    def _extract_level(log_line: str) -> str:
        """Log satirindaki seviye bilgisini cikarir.

        Args:
            log_line: Log satiri.

        Returns:
            Log seviyesi (INFO, WARN, ERROR, DEBUG, UNKNOWN).
        """
        if "[WARN]" in log_line:
            return "WARN"
        elif "[ERROR]" in log_line:
            return "ERROR"
        elif "[DEBUG]" in log_line:
            return "DEBUG"
        elif "[INFO]" in log_line:
            return "INFO"
        return "UNKNOWN"
