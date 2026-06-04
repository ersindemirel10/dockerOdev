import re
from .base_handler import BaseLogHandler


class TelefonHandler(BaseLogHandler):
    """Telefon numarasi maskeleme handler'i.
    
    05xx ile baslayan, bosluklu veya bosluksuz Turkiye cep telefonu numaralarini
    tespit eder ve kismi maskeleme uygular. Ilk 4 ve son 2 hane gorunur kalir.
    Ornek: 0532 123 45 67 → 0532 xxx xx 67
    """
    
    PATTERN: re.Pattern = re.compile(r'\b0[5-7]\d{2}\s?\d{3}\s?\d{2}\s?\d{2}\b')
    
    def __init__(self) -> None:
        super().__init__()
    
    @staticmethod
    def _partial_mask(match: re.Match) -> str:
        """Eslesen telefon numarasini kismi maskeler.
        
        Rakamlari cikarir, ilk 4 ve son 2 haneyi gorunur birakir.
        Ornek: 0532 123 45 67 → 0532 xxx xx 67
        """
        raw = match.group()
        digits = re.sub(r'[^0-9]', '', raw)
        if len(digits) < 6:
            return 'xxxx xxx xx xx'
        first4 = digits[:4]
        last2 = digits[-2:]
        middle_len = len(digits) - 6
        masked_middle = 'x' * middle_len
        # 0532 xxx xx 67 formatinda ciktila
        # middle_len tipik olarak 5: xxx xx
        if len(masked_middle) >= 5:
            return f"{first4} {masked_middle[:3]} {masked_middle[3:5]} {last2}"
        return f"{first4} {masked_middle} {last2}"
    
    def handle(self, log_line: str) -> str:
        """Log satirindaki telefon numaralarini kismi maskeler ve zincire iletir.

        Args:
            log_line: Islenecek ham log satiri.

        Returns:
            Telefon numaralari kismi maskelenmis log satiri.
        """
        masked: str = self.PATTERN.sub(self._partial_mask, log_line)
        return self._handle_next(masked)
