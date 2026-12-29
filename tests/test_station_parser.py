"""Tests for station parser."""

import pytest

from utils.station_parser import StationParser


class TestStationParser:
    """Test station name/code parsing."""

    SAMPLE_JS = """
    var station_names = '@bjb|北京北|VAP|beijingbei|bjb|0@bjd|北京东|BOP|beijingdong|bjd|1'
    """

    def test_parse(self):
        """Test parsing station_name.js format."""
        parser = StationParser()
        parser._loaded = True  # Prevent auto-load from cache
        parser._parse(self.SAMPLE_JS)

        assert parser.get_code("北京北") == "VAP"
        assert parser.get_code("北京东") == "BOP"
        assert parser.get_name("VAP") == "北京北"

    def test_get_code_missing(self):
        """Test getting code for unknown station."""
        parser = StationParser()
        parser._parse(self.SAMPLE_JS)
        assert parser.get_code("火星") is None

    def test_fuzzy_match(self):
        """Test fuzzy station name matching."""
        parser = StationParser()
        parser._loaded = True  # Prevent auto-load from cache
        parser._parse(self.SAMPLE_JS)

        # Partial match: "北京" should match "北京北" or "北京东"
        code = parser.get_code("北京")
        assert code in ("VAP", "BOP")

    def test_search(self):
        """Test station search."""
        parser = StationParser()
        parser._loaded = True  # Prevent auto-load from cache
        parser._parse(self.SAMPLE_JS)

        results = parser.search("北京")
        assert len(results) == 2
        names = [r[0] for r in results]
        assert "北京北" in names
        assert "北京东" in names
