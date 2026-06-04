import re
from .base_handler import BaseLogHandler


class KrediKartiHandler(BaseLogHandler):
    """Kredi Karti numarasi maskeleme handler'i.
    
    13-16 haneli, bosluk veya tire ile ayrilabilen kredi karti numaralarini tespit eder
    ve kismi maskeleme uygular. Ilk 4 hane gorunur kalir.
    Ornek: 4532-7891-2345-6789 → 4532 xxxx xxxx xxxx
    """
    
    PATTERN: re.Pattern = re.compile(r'\b(?:\d[ -]*?){13,16}\b')
    
    def __init__(self) -> None:
        super().__init__()
    
    @staticmethod
    def _partial_mask(match: re.Match) -> str:
        """Eslesen kredi karti numarasini kismi maskeler.
        
        Sadece rakamlari cikarir, ilk 4 haneyi gorunur birakir,
        geri kalanini 'x' ile maskeler ve 4'lu gruplar halinde formatlar.
        Ornek: 4532-7891-2345-6789 → 4532 xxxx xxxx xxxx
        """
        raw = match.group()
        digits = re.sub(r'[^0-9]', '', raw)
        if len(digits) < 4:
            return 'xxxx'
        visible = digits[:4]
        masked_part = 'x' * (len(digits) - 4)
        all_chars = visible + masked_part
        # 4'lu gruplara ayir
        groups = [all_chars[i:i+4] for i in range(0, len(all_chars), 4)]
        return ' '.join(groups)
    
    def handle(self, log_line: str) -> str:
        """Log satirindaki kredi karti numaralarini kismi maskeler ve zincire iletir.

        Args:
            log_line: Islenecek ham log satiri.

        Returns:
            Kredi karti numaralari kismi maskelenmis log satiri.
        """
        masked: str = self.PATTERN.sub(self._partial_mask, log_line)
        return self._handle_next(masked)
