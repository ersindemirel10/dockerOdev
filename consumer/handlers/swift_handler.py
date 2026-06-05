import re
from .base_handler import BaseLogHandler


class SwiftHandler(BaseLogHandler):
    """SWIFT/BIC kodu maskeleme handler'ı.

    8 veya 11 karakterli SWIFT kodlarını tespit eder.
    İlk 4 + son 2 karakter görünür kalır.
    Örnek: AKBKTRIS → AKBKxxIS
    """

    PATTERN: re.Pattern = re.compile(r'\b[A-Z]{6}[A-Z0-9]{2,5}\b')

    def __init__(self) -> None:
        super().__init__()

    @staticmethod
    def _partial_mask(match: re.Match) -> str:
        """Eşleşen SWIFT kodunu kısmi maskeler."""
        swift = match.group()
        if len(swift) >= 8:
            return f"{swift[:4]}{'x' * (len(swift) - 6)}{swift[-2:]}"
        return swift

    def handle(self, log_line: str) -> str:
        """Log satırındaki SWIFT kodlarını kısmi maskeler ve zincire iletir."""
        masked: str = self.PATTERN.sub(self._partial_mask, log_line)
        return self._handle_next(masked)
