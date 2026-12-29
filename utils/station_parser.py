"""Parse 12306 station name data.

12306 exposes a station_name.js file that maps Chinese station names
to their telegraphic codes (e.g., 北京北 -> VAP).
"""

import json
import re
from pathlib import Path
from typing import Optional

import requests
from loguru import logger

from config.settings import settings


class StationParser:
    """Download, parse, and cache the station name <-> code mapping.

    12306 station_name.js format:
        var station_names = '@bjb|北京北|VAP|beijingbei|bjb|0@bjd|北京东|BOP|...'
    """

    STATION_URL = "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js"

    def __init__(self):
        self._name_to_code: dict[str, str] = {}   # 北京 → BJP
        self._code_to_name: dict[str, str] = {}   # BJP → 北京
        self._loaded = False

    def load(self, force_refresh: bool = False) -> dict[str, str]:
        """Load station mapping from cache or download from 12306.

        Args:
            force_refresh: If True, re-download even if cached.

        Returns:
            Dict mapping station name to station code.
        """
        cache_file = settings.stations_file

        # Try loading from cache
        if not force_refresh and cache_file.exists():
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._name_to_code = data.get("name_to_code", {})
                self._code_to_name = data.get("code_to_name", {})
                self._loaded = True
                logger.info(f"Loaded {len(self._name_to_code)} stations from cache")
                return self._name_to_code
            except Exception as e:
                logger.warning(f"Station cache corrupt, re-downloading: {e}")

        # Download from 12306
        try:
            logger.info("Downloading station data from 12306...")
            resp = requests.get(self.STATION_URL, timeout=15)
            resp.raise_for_status()
            self._parse(resp.text)
            self._save_cache(cache_file)
            self._loaded = True
            logger.info(f"Parsed {len(self._name_to_code)} stations")
        except Exception as e:
            logger.error(f"Failed to download station data: {e}")
            # Try to use stale cache as fallback
            if cache_file.exists():
                try:
                    with open(cache_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    self._name_to_code = data.get("name_to_code", {})
                    self._code_to_name = data.get("code_to_name", {})
                    self._loaded = True
                    logger.warning("Using stale station cache")
                except Exception:
                    pass

        return self._name_to_code

    def _parse(self, text: str):
        """Parse station_name.js content."""
        # Extract the station data string
        match = re.search(r"station_names\s*=\s*'([^']+)'", text)
        if not match:
            logger.error("Could not find station_names in JS file")
            return

        raw = match.group(1)
        # Split by @ and parse each entry
        entries = raw.split("@")
        for entry in entries:
            if not entry:
                continue
            parts = entry.split("|")
            if len(parts) >= 3:
                name = parts[1]
                code = parts[2]
                self._name_to_code[name] = code
                self._code_to_name[code] = name

    def _save_cache(self, cache_file: Path):
        """Save station mapping to JSON cache file."""
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump({
                    "name_to_code": self._name_to_code,
                    "code_to_name": self._code_to_name,
                }, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save station cache: {e}")

    def get_code(self, name: str) -> Optional[str]:
        """Look up station code by Chinese name.

        Supports fuzzy matching: 北京, 北京北, 北京南 all contain "北京".
        Returns exact match first, then falls back to first containing match.
        """
        if not self._loaded:
            self.load()

        # Exact match
        if name in self._name_to_code:
            return self._name_to_code[name]

        # Fuzzy match (the input might be partial)
        for station_name, code in self._name_to_code.items():
            if name in station_name:
                return code

        # Reverse lookup (input might be a code)
        if name in self._code_to_name:
            return name

        return None

    def get_name(self, code: str) -> Optional[str]:
        """Look up station name by code."""
        if not self._loaded:
            self.load()
        return self._code_to_name.get(code)

    def search(self, keyword: str, limit: int = 20) -> list[tuple[str, str]]:
        """Search stations matching keyword (for autocomplete)."""
        if not self._loaded:
            self.load()
        results = []
        keyword_lower = keyword.lower()
        for name, code in self._name_to_code.items():
            if keyword in name or keyword_lower in code.lower():
                results.append((name, code))
            if len(results) >= limit:
                break
        return results

    @property
    def name_to_code(self) -> dict[str, str]:
        if not self._loaded:
            self.load()
        return dict(self._name_to_code)


# Module-level singleton
station_parser = StationParser()
