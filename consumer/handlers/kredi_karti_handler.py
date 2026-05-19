import re
from .base_handler import BaseLogHandler


class KrediKartiHandler(BaseLogHandler):
    """Kredi Karti numarasi maskeleme handler'i.
    
    13-16 haneli, bosluk veya tire ile ayrilabilen kredi karti numaralarini tespit eder
    ve maskeler.
    """
    
    PATTERN: re.Pattern = re.compile(r'\b(?:\d[ -]*?){13,16}\b')
    MASK: str = '[KREDI_KARTI_MASKED]'
    
    def __init__(self) -> None:
        super().__init__()
    
    def handle(self, log_line: str) -> str:
        """Log satirindaki kredi karti numaralarini maskeler ve zincire iletir.

        Args:
            log_line: Islenecek ham log satiri.

        Returns:
            Kredi karti numaralari maskelenmis log satiri.
        """
        masked: str = self.PATTERN.sub(self.MASK, log_line)
        return self._handle_next(masked)
