import re
from .base_handler import BaseLogHandler


class EpostaHandler(BaseLogHandler):
    """E-posta adresi maskeleme handler'i.
    
    Standart e-posta adresi formatini tespit eder ve kismi maskeleme uygular.
    Local part'in ilk ve son karakteri gorunur kalir, domain korunur.
    Ornek: ali.yilmaz@gmail.com → a*******z@gmail.com
    """
    
    PATTERN: re.Pattern = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')
    
    def __init__(self) -> None:
        super().__init__()
    
    @staticmethod
    def _partial_mask(match: re.Match) -> str:
        """Eslesen e-posta adresini kismi maskeler.
        
        Local part'in ilk ve son karakteri gorunur kalir,
        ortadaki karakterler '*' ile maskelenir. Domain kismina dokunulmaz.
        Ornek: ali.yilmaz@gmail.com → a*******z@gmail.com
        """
        email = match.group()
        at_index = email.index('@')
        local = email[:at_index]
        domain = email[at_index:]  # @gmail.com
        if len(local) <= 2:
            return f"{local[0]}*{domain}"
        return f"{local[0]}{'*' * (len(local) - 2)}{local[-1]}{domain}"
    
    def handle(self, log_line: str) -> str:
        """Log satirindaki e-posta adreslerini kismi maskeler ve zincire iletir.

        Args:
            log_line: Islenecek ham log satiri.

        Returns:
            E-posta adresleri kismi maskelenmis log satiri.
        """
        masked: str = self.PATTERN.sub(self._partial_mask, log_line)
        return self._handle_next(masked)
