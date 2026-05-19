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


class ConsoleObserver(LogObserver):
    """Islenmis log satirini konsola yazdiran observer."""

    def update(self, log_line: str) -> None:
        """Islenmis log satirini konsola yazdirir.

        Args:
            log_line: Maskelenmis log satiri.
        """
        print(f"[PROCESSED] {log_line}")


class HtmlLogObserver(LogObserver):
    """Islenmis log satirlarini HTML formatinda output/sys_admin/ altina yazar."""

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
        """HTML dosyasina yeni bir log satiri ekler.

        Args:
            log_line: Maskelenmis log satiri.
        """
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        css_class = "info"
        if "[WARN]" in log_line:
            css_class = "warn"
        elif "[ERROR]" in log_line:
            css_class = "error"
        elif "[DEBUG]" in log_line:
            css_class = "debug"

        with open(self.output_file, 'a', encoding='utf-8') as f:
            f.write(f'<div class="log-entry {css_class}">'
                    f'<span class="timestamp">{timestamp}</span> - '
                    f'{log_line}</div>\n')
            f.flush()


class JsonLogObserver(LogObserver):
    """Islenmis log satirlarini JSON formatinda output/dev/ altina yazar."""

    def __init__(self, output_dir: str) -> None:
        """JsonLogObserver baslatilir.

        Args:
            output_dir: Output dizininin kok yolu (/shared/logs/output).
        """
        self.output_dir: str = os.path.join(output_dir, 'dev')
        os.makedirs(self.output_dir, exist_ok=True)
        self.output_file: str = os.path.join(self.output_dir, 'logs.json')

    def update(self, log_line: str) -> None:
        """JSON formatinda yeni bir log satiri ekler (her satir bir JSON objesi).

        Args:
            log_line: Maskelenmis log satiri.
        """
        import json
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = {
            "timestamp": timestamp,
            "message": log_line,
            "level": self._extract_level(log_line),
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
    """Islenmis log satirlarini CSV formatinda output/guvenlik/ altina yazar."""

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
        """CSV formatinda yeni bir log satiri ekler.

        Args:
            log_line: Maskelenmis log satiri.
        """
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        level = self._extract_level(log_line)
        # CSV enjeksiyonuna karsi mesaji quote icine al
        safe_message = log_line.replace('"', '""')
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
    ve output/metrics/ altina yazar."""

    def __init__(self, output_dir: str) -> None:
        """MetricsObserver baslatilir.

        Args:
            output_dir: Output dizininin kok yolu (/shared/logs/output).
        """
        self.output_dir: str = os.path.join(output_dir, 'metrics')
        os.makedirs(self.output_dir, exist_ok=True)
        self.metrics_file: str = os.path.join(self.output_dir, 'metrics.txt')
        self._counts: dict = {"INFO": 0, "WARN": 0, "ERROR": 0, "DEBUG": 0, "UNKNOWN": 0}

    def update(self, log_line: str) -> None:
        """Log satirini isler ve metrikleri gunceller.

        Args:
            log_line: Maskelenmis log satiri.
        """
        level = self._extract_level(log_line)
        self._counts[level] += 1

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        total = sum(self._counts.values())

        with open(self.metrics_file, 'w', encoding='utf-8') as f:
            f.write(f"=== Metrik Raporu ({timestamp}) ===\n")
            f.write(f"Toplam islenen log: {total}\n")
            f.write(f"  INFO : {self._counts['INFO']}\n")
            f.write(f"  WARN : {self._counts['WARN']}\n")
            f.write(f"  ERROR: {self._counts['ERROR']}\n")
            f.write(f"  DEBUG: {self._counts['DEBUG']}\n")
            f.write(f"  DIGER: {self._counts['UNKNOWN']}\n")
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
