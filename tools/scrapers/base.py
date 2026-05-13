from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class ScraperResult:
    """Standardized result from a scraper."""
    success: bool
    data: list[dict[str, Any]] = field(default_factory=list)
    error_message: str | None = None
    timestamp: datetime = field(default_factory=datetime.now)


class BaseScraper(ABC):
    """Abstract base class for all university scrapers.

    Ensures that different university scrapers (NTNU, NTU, NTUST)
    follow the same interface for the master runner.
    """

    def __init__(self, school_id: str):
        self.school_id = school_id

    @abstractmethod
    def run(self, year: str, term: str) -> ScraperResult:
        """Execute the full scraping workflow for a specific semester."""
        pass

    @abstractmethod
    def navigate_to_query_page(self) -> None:
        """Handle UI navigation to reach the target form."""
        pass
