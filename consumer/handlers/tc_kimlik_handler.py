import re
from .base_handler import BaseLogHandler


class TcKimlikHandler(BaseLogHandler):
    """TC Kimlik No maskeleme handler'i.
    
    11 haneli, ilk rakami 0 olmayan TC Kimlik Numeralarini tespit eder ve maskeler.
    """
    
    PATTERN: re.Pattern = re.compile(r'\b[1-9]{1}[0-9]{10}\b')
    MASK: str = '[TC_KIMLIK_MASKED]'
    
    def __init__(self) -> None:
        super().__init__()
    
    def handle(self, log_line: str) -> str:
        """Log satirindaki TC Kimlik No'larini maskeler ve zincire iletir.

        Args:
            log_line: Islenecek ham log satiri.

        Returns:
            TC Kimlik No'lari maskelenmis log satiri.
        """
        masked: str = self.PATTERN.sub(self.MASK, log_line)
        return self._handle_next(masked)
