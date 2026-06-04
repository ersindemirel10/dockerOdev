import re
from .base_handler import BaseLogHandler


class TcKimlikHandler(BaseLogHandler):
    """TC Kimlik No maskeleme handler'i.
    
    11 haneli, ilk rakami 0 olmayan TC Kimlik Numeralarini tespit eder ve
    kismi maskeleme uygular. Ilk 2 ve son 1 hane gorunur kalir.
    Ornek: 12345678901 → 12xxxxxxxx1
    """
    
    PATTERN: re.Pattern = re.compile(r'\b[1-9]{1}[0-9]{10}\b')
    
    def __init__(self) -> None:
        super().__init__()
    
    @staticmethod
    def _partial_mask(match: re.Match) -> str:
        """Eslesen TC Kimlik No'yu kismi maskeler.
        
        Ilk 2 hane ve son 1 hane gorunur kalir, ortadaki 8 hane 'x' ile maskelenir.
        Ornek: 12345678901 → 12xxxxxxxx1
        """
        tc = match.group()
        return f"{tc[:2]}{'x' * 8}{tc[-1]}"
    
    def handle(self, log_line: str) -> str:
        """Log satirindaki TC Kimlik No'larini kismi maskeler ve zincire iletir.

        Args:
            log_line: Islenecek ham log satiri.

        Returns:
            TC Kimlik No'lari kismi maskelenmis log satiri.
        """
        masked: str = self.PATTERN.sub(self._partial_mask, log_line)
        return self._handle_next(masked)
