import re
from .base_handler import BaseLogHandler


class EpostaHandler(BaseLogHandler):
    """E-posta adresi maskeleme handler'i.
    
    Standart e-posta adresi formatini tespit eder ve maskeler.
    Zincirin son halkasidir — maskelenmis log satirini dogrudan dondurur.
    """
    
    PATTERN: re.Pattern = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')
    MASK: str = '[EPOSTA_MASKED]'
    
    def __init__(self) -> None:
        super().__init__()
    
    def handle(self, log_line: str) -> str:
        """Log satirindaki e-posta adreslerini maskeler ve zincire iletir.

        Args:
            log_line: Islenecek ham log satiri.

        Returns:
            E-posta adresleri maskelenmis log satiri.
        """
        masked: str = self.PATTERN.sub(self.MASK, log_line)
        return self._handle_next(masked)
