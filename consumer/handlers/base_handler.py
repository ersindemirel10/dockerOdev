from abc import ABC, abstractmethod


class BaseLogHandler(ABC):
    """Chain of Responsibility pattern'i icin soyut handler sinifi.
    
    Her concrete handler, belirli bir KVKK veri tipini regex ile tespit edip maskeler.
    Eslesme bulamazsa zincirdeki bir sonraki handler'a iletir.
    """

    def __init__(self) -> None:
        self._next_handler: 'BaseLogHandler | None' = None

    def set_next(self, handler: 'BaseLogHandler') -> 'BaseLogHandler':
        """Zincirdeki sonraki handler'i ayarlar.

        Args:
            handler: Sonraki BaseLogHandler ornegi.

        Returns:
            Zincirleme cagri icin ayni handler dondurulur.
            Kullanim: h1.set_next(h2).set_next(h3)
        """
        self._next_handler = handler
        return handler

    @abstractmethod
    def handle(self, log_line: str) -> str:
        """Log satirini isler. Soyut method — concrete siniflar tarafindan implemente edilir.

        Args:
            log_line: Islenecek ham log satiri.

        Returns:
            Maskelenmis log satiri.
        """
        pass

    def _handle_next(self, log_line: str) -> str:
        """Sonraki handler'a iletir. Zincir sonundaysa log_line'i oldugu gibi dondurur.

        Args:
            log_line: Bir onceki handler'dan gelen log satiri.

        Returns:
            Sonraki handler tarafindan islenmis veya hicbir sey yapilmamissa
            oldugu gibi log satiri.
        """
        if self._next_handler is not None:
            return self._next_handler.handle(log_line)
        return log_line
