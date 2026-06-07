import os
import time
import json
import html
import re
import io
from abc import ABC, abstractmethod
from datetime import datetime

# Varsayılan maksimum çıktı dosyası boyutu (50 MB)
DEFAULT_MAX_OUTPUT_FILE_SIZE = 50 * 1024 * 1024


class LogObserver(ABC):
    """Observer Pattern icin soyut gozlemci sinifi."""
    
    @abstractmethod
    def update(self, log_line: str) -> None:
        pass

    def on_noise_filtered(self, original_line: str) -> None:
        pass

    def close(self) -> None:
        pass


class BaseFileObserver(LogObserver):
    """Template Method deseni icin temel sinif (3. Design Pattern)."""
    
    ROLE_PREFIX: str = ''
    
    def __init__(self, output_dir: str, sub_dir: str, filename: str,
                 max_output_size_bytes: int = DEFAULT_MAX_OUTPUT_FILE_SIZE) -> None:
        self.output_dir: str = os.path.join(output_dir, sub_dir)
        os.makedirs(self.output_dir, exist_ok=True)
        self.output_file: str = os.path.join(self.output_dir, filename)
        self._max_output_size_bytes: int = max_output_size_bytes
        self._fh: io.TextIOWrapper | None = None
        self._write_count: int = 0
        self._buffer_flush_interval: int = 50  # Buffer flush her 50 satirda bir
        
        # Asiri buyumus dosyayi dondur, yeni dosya ac
        self._rotate_if_needed()
        if not os.path.exists(self.output_file) or os.path.getsize(self.output_file) == 0:
            self._open_file()
            self._write_header()
        else:
            self._open_file()
            
    def _rotate_if_needed(self) -> None:
        """Cikti dosyasi esigi asmissa eski dosyayi .old olarak sakla, yeni dosyaya gec."""
        if not os.path.exists(self.output_file):
            return
        if os.path.getsize(self.output_file) < self._max_output_size_bytes:
            return
        
        old_file = self.output_file + '.old'
        try:
            if os.path.exists(old_file):
                os.remove(old_file)
            os.rename(self.output_file, old_file)
        except OSError:
            # Dondurme basarisiz olursa dosyayi sifirdan baslat
            try:
                os.remove(self.output_file)
            except OSError:
                pass
    
    def _open_file(self) -> None:
        """Cikti dosyasini buffered append modunda acar."""
        if self._fh:
            self._fh.close()
        self._fh = open(self.output_file, 'a', encoding='utf-8', buffering=8192)
        self._write_count = 0
    
    def _write_header(self) -> None:
        """Alt siniflar eger header yazmak isterse override edebilir."""
        pass
        
    def update(self, log_line: str) -> None:
        """Template method."""
        if self.ROLE_PREFIX and not log_line.startswith(self.ROLE_PREFIX):
            return
            
        clean_line = self._clean_log_line(log_line)
        self._process_and_write(clean_line, log_line)
    
    def close(self) -> None:
        """Dosya handle'ini kapatir."""
        if self._fh:
            try:
                self._fh.flush()
                self._fh.close()
            except Exception:
                pass
            self._fh = None

    @abstractmethod
    def _process_and_write(self, clean_line: str, original_line: str) -> None:
        """Alt siniflarin implemente edecegi metod."""
        pass

    @staticmethod
    def _extract_level(log_line: str) -> str:
        """DRY: Ortak seviye cikarma."""
        if "[WARN]" in log_line:
            return "WARN"
        elif "[ERROR]" in log_line:
            return "ERROR"
        elif "[DEBUG]" in log_line:
            return "DEBUG"
        elif "[INFO]" in log_line:
            return "INFO"
        return "UNKNOWN"
        
    @staticmethod
    def _extract_tags(log_line: str) -> list:
        """DRY: Ortak tag cikarma."""
        match = re.search(r'\[TAGS:([A-Z,]+)\]', log_line)
        if match:
            return match.group(1).split(',')
        return []
        
    @staticmethod
    def _clean_log_line(log_line: str) -> str:
        """Rol isaretcilerini temizler."""
        if log_line.startswith('{~') and log_line.endswith('~}'):
            return log_line[2:-2].strip()
        elif log_line.startswith('<') and log_line.endswith('>'):
            return log_line[1:-1].strip()
        elif log_line.startswith('{') and log_line.endswith('}'):
            return log_line[1:-1].strip()
        return log_line


class ConsoleObserver(LogObserver):
    """Konsol ciktisi veren gozlemci."""
    def update(self, log_line: str) -> None:
        print(f"[PROCESSED] {log_line}")


class HtmlLogObserver(BaseFileObserver):
    """HTML Ciktisi. Sadece SYS_YON rolunu isler."""
    
    ROLE_PREFIX: str = '{~'  # Sistem Yonetimi rol isaretcisi
    
    def __init__(self, output_dir: str,
                 max_output_size_bytes: int = DEFAULT_MAX_OUTPUT_FILE_SIZE) -> None:
        super().__init__(output_dir, 'sys_admin', 'logs.html', max_output_size_bytes)
        
    def _write_header(self) -> None:
        self._fh.write(
            "<!DOCTYPE html>\n<html lang=\"tr\">\n<head>\n"
            "<meta charset=\"UTF-8\">\n"
            "<title>Islenmis Loglar - Sys Admin</title>\n"
            "<style>\n"
            "body { font-family: monospace; background: #1e1e1e; "
            "color: #d4d4d4; padding: 20px; }\n"
            ".log-entry { border-bottom: 1px solid #333; padding: 8px 0; }\n"
            ".timestamp { color: #569cd6; }\n"
            ".info { color: #4ec9b0; }\n"
            ".warn { color: #dcdcaa; }\n"
            ".error { color: #f44747; }\n"
            ".debug { color: #9b9b9b; }\n"
            "</style>\n</head>\n<body>\n"
            "<h1>Islenmis Log Kayitlari</h1>\n"
            "<div id=\"logs\">\n"
        )
        self._fh.flush()
            
    def _process_and_write(self, clean_line: str, original_line: str) -> None:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        level = self._extract_level(clean_line)
        
        css_class = "info"
        if level == "WARN":
            css_class = "warn"
        elif level == "ERROR":
            css_class = "error"
        elif level == "DEBUG":
            css_class = "debug"
        
        safe_line = html.escape(clean_line)
        self._fh.write(
            f'<div class="log-entry {css_class}">'
            f'<span class="timestamp">{timestamp}</span>'
            f' - {safe_line}</div>\n'
        )
        self._maybe_flush()
    
    def _maybe_flush(self) -> None:
        self._write_count += 1
        if self._write_count % self._buffer_flush_interval == 0:
            self._fh.flush()


class JsonLogObserver(BaseFileObserver):
    """JSON Ciktisi. Sadece DEV rolunu isler."""
    
    ROLE_PREFIX: str = '{ '  # Gelistirici rol isaretcisi
    
    def __init__(self, output_dir: str,
                 max_output_size_bytes: int = DEFAULT_MAX_OUTPUT_FILE_SIZE) -> None:
        super().__init__(output_dir, 'dev', 'logs.json', max_output_size_bytes)
        
    def _process_and_write(self, clean_line: str, original_line: str) -> None:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        level = self._extract_level(clean_line)
        tags = self._extract_tags(clean_line)
        
        tc_match = re.search(r'TC: (12x{8}1|12x{8}d|\d+x+\d+)', clean_line)
        tc = tc_match.group(1) if tc_match else None
        
        email_match = re.search(r'E-posta: (\S+@\S+)', clean_line)
        email = email_match.group(1) if email_match else None
        
        log_entry = {
            "timestamp": timestamp,
            "level": level,
            "tags": tags,
            "message": clean_line
        }
        if tc:
            log_entry["tc_kimlik"] = tc
        if email:
            log_entry["email"] = email
        
        self._fh.write(json.dumps(log_entry, ensure_ascii=False) + '\n')
        self._maybe_flush()
    
    def _maybe_flush(self) -> None:
        self._write_count += 1
        if self._write_count % self._buffer_flush_interval == 0:
            self._fh.flush()


class CsvLogObserver(BaseFileObserver):
    """CSV Ciktisi. Sadece GUV rolunu isler."""
    
    ROLE_PREFIX: str = '<'  # Guvenlik rol isaretcisi
    
    def __init__(self, output_dir: str,
                 max_output_size_bytes: int = DEFAULT_MAX_OUTPUT_FILE_SIZE) -> None:
        super().__init__(output_dir, 'guvenlik', 'logs.csv', max_output_size_bytes)
        
    def _write_header(self) -> None:
        self._fh.write("timestamp,level,message\n")
        self._fh.flush()
            
    def _process_and_write(self, clean_line: str, original_line: str) -> None:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        level = self._extract_level(clean_line)
        safe_message = clean_line.replace('"', '""')
        self._fh.write(f'"{timestamp}","{level}","{safe_message}"\n')
        self._maybe_flush()
    
    def _maybe_flush(self) -> None:
        self._write_count += 1
        if self._write_count % self._buffer_flush_interval == 0:
            self._fh.flush()


class MetricsObserver(BaseFileObserver):
    """Metrik Ciktisi. Tum rolleri isler (filtrelemez)."""
    
    def __init__(self, output_dir: str,
                 max_output_size_bytes: int = DEFAULT_MAX_OUTPUT_FILE_SIZE) -> None:
        super().__init__(output_dir, 'metrics', 'metrics.txt', max_output_size_bytes)
        self._counts: dict = {
            "INFO": 0, "WARN": 0, "ERROR": 0, "DEBUG": 0, "UNKNOWN": 0
        }
        self._tag_counts: dict = {
            "AUTH": 0, "FINANS": 0, "HATA": 0, "UYARI": 0, "SISTEM": 0,
            "GONDERICI": 0, "TRANSACTION": 0, "KRITIK": 0, "MESAJ": 0,
            "TAGSIZ": 0,
        }
        self._noise_filtered: int = 0
        self._last_write_time: float = 0.0
        
    def on_noise_filtered(self, original_line: str) -> None:
        self._noise_filtered += 1
        
    def _process_and_write(self, clean_line: str, original_line: str) -> None:
        level = self._extract_level(clean_line)
        self._counts[level] += 1
        
        tags = self._extract_tags(clean_line)
        if tags:
            for tag in tags:
                if tag in self._tag_counts:
                    self._tag_counts[tag] += 1
        else:
            self._tag_counts["TAGSIZ"] += 1
            
        now = time.time()
        if now - self._last_write_time < 0.5:
            return
        self._last_write_time = now

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        total = sum(self._counts.values())
        tag_total = sum(self._tag_counts.values())
        
        tmp_file = self.output_file + '.tmp'
        with open(tmp_file, 'w', encoding='utf-8') as f:
            f.write(f"=== Metrik Raporu ({timestamp}) ===\n")
            f.write(f"Toplam islenen log: {total}\n")
            f.write(f"  INFO : {self._counts['INFO']}\n")
            f.write(f"  WARN : {self._counts['WARN']}\n")
            f.write(f"  ERROR: {self._counts['ERROR']}\n")
            f.write(f"  DEBUG: {self._counts['DEBUG']}\n")
            f.write(f"  DIGER: {self._counts['UNKNOWN']}\n")
            f.write(f"  Gurultu filtrelenen: {self._noise_filtered}\n")
            f.write(f"--- Etiket Dagilimi ---\n")
            f.write(f"  AUTH      : {self._tag_counts['AUTH']}\n")
            f.write(f"  FINANS    : {self._tag_counts['FINANS']}\n")
            f.write(f"  HATA      : {self._tag_counts['HATA']}\n")
            f.write(f"  UYARI     : {self._tag_counts['UYARI']}\n")
            f.write(f"  SISTEM    : {self._tag_counts['SISTEM']}\n")
            f.write(f"  GONDERICI : {self._tag_counts['GONDERICI']}\n")
            f.write(f"  TRANSACTION: {self._tag_counts['TRANSACTION']}\n")
            f.write(f"  KRITIK    : {self._tag_counts['KRITIK']}\n")
            f.write(f"  MESAJ     : {self._tag_counts['MESAJ']}\n")
            f.write(f"  TAGSIZ    : {self._tag_counts['TAGSIZ']}\n")
            f.write(f"  (Toplam etiket: {tag_total})\n")
            f.write("=" * 40 + "\n")
        os.replace(tmp_file, self.output_file)
