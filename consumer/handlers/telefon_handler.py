import re
from .base_handler import BaseLogHandler


class TelefonHandler(BaseLogHandler):
    """Telefon numarasi maskeleme handler'i.
    
    05xx ile baslayan, bosluklu veya bosluksuz Turkiye cep telefonu numaralarini
    tespit eder ve maskeler.
    """
    
    PATTERN: re.Pattern = re.compile(r'\b0[5-7]\d{2}\s?\d{3}\s?\d{2}\s?\d{2}\b')
    MASK: str = '[TELEFON_MASKED]'
    
    def __init__(self) -> None:
        super().__init__()
    
    def handle(self, log_line: str) -> str:
        """Log satirindaki telefon numaralarini maskeler ve zincire iletir.

        Args:
            log_line: Islenecek ham log satiri.

        Returns:
            Telefon numaralari maskelenmis log satiri.
        """
        masked: str = self.PATTERN.sub(self.MASK, log_line)
        return self._handle_next(masked)
