from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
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
    follow the same interface for the master runner. Concrete subclasses
    are free to add helper methods (navigation, parsing, etc.) as
    implementation details.
    """

    def __init__(self, school_id: str):
        self.school_id = school_id

    @abstractmethod
    def run(self, year: str, term: str) -> ScraperResult:
        """Execute the full scraping workflow for a specific semester."""
        raise NotImplementedError

    @abstractmethod
    def parse_raw(self, file_path: Path, semester: str) -> list[dict[str, Any]]:
        """Parse a previously downloaded raw file into standardized records.

        Public counterpart to internal parse helpers; used by import
        commands to re-derive records from cached raw files without
        re-running the full scrape workflow.
        """
        raise NotImplementedError
