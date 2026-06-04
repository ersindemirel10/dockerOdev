import re
from .base_handler import BaseLogHandler


class IbanHandler(BaseLogHandler):
    """IBAN numarası maskeleme handler'ı.
    
    TR ile başlayan 26 karakterlik IBAN numaralarını tespit eder ve kısmi maskeleme uygular.
    İlk 4 karakter (Örn: TR33) ve son 2 karakter görünür kalır.
    Örnek: TR33 0006 1005 1978 6457 8413 26 → TR33 **** **** **** **** **** 26
    """
    
    # "TR" followed by 24 digits, with optional spaces
    PATTERN: re.Pattern = re.compile(r'\bTR\d{2}[ -]*(?:\d[ -]*){22}\b')
    
    def __init__(self) -> None:
        super().__init__()
    
    @staticmethod
    def _partial_mask(match: re.Match) -> str:
        """Eşleşen IBAN numarasını kısmi maskeler."""
        raw = match.group()
        # Remove non-alphanumeric to count characters properly
        cleaned = re.sub(r'[^A-Z0-9]', '', raw)
        
        if len(cleaned) < 26:
            return raw # Should not happen with regex but safe fallback
            
        first4 = cleaned[:4]
        last2 = cleaned[-2:]
        
        # Mask middle 20 digits
        masked_middle = '*' * 20
        
        all_chars = first4 + masked_middle + last2
        # Split into groups of 4 and 2 at the end
        groups = [all_chars[i:i+4] for i in range(0, 24, 4)]
        groups.append(all_chars[24:])
        return ' '.join(groups)
    
    def handle(self, log_line: str) -> str:
        """Log satırındaki IBAN numaralarını kısmi maskeler ve zincire iletir."""
        masked: str = self.PATTERN.sub(self._partial_mask, log_line)
        return self._handle_next(masked)
