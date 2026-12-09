from abc import ABC, abstractmethod

from app.models import RawItem


class Connector(ABC):
    @abstractmethod
    def fetch(self) -> list[RawItem]:
        """Fetch and return normalized raw items from the source."""
