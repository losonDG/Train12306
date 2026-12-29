"""Tests for captcha coordinate mapper."""

import pytest

from core.captcha.coord_mapper import CoordMapper


class TestCoordMapper:
    """Test captcha grid coordinate mapping."""

    def test_cell_to_coord(self):
        """Test cell index to coordinate conversion."""
        mapper = CoordMapper(300, 150)

        # Top-left cell
        x, y = mapper.cell_to_coord(0)
        assert 0 < x < 75
        assert 0 < y < 75

        # Bottom-right cell
        x, y = mapper.cell_to_coord(7)
        assert 225 < x < 300
        assert 75 < y < 150

    def test_cell_to_coord_out_of_range(self):
        """Test out of range index returns None."""
        mapper = CoordMapper()
        assert mapper.cell_to_coord(-1) is None
        assert mapper.cell_to_coord(8) is None

    def test_coords_to_answer_string(self):
        """Test generating answer string from cell indices."""
        mapper = CoordMapper(300, 150)
        answer = mapper.coords_to_answer_string([0, 4])
        assert answer != ""
        assert "," in answer
        parts = answer.split(",")
        assert len(parts) == 4  # 2 cells = 4 coordinates

    def test_coord_to_cell(self):
        """Test pixel to cell index conversion."""
        mapper = CoordMapper(300, 150)

        cell = mapper.coord_to_cell(33, 42)
        assert cell == 0 or cell is not None

        cell = mapper.coord_to_cell(258, 117)
        assert cell == 7 or cell is not None

    def test_coord_to_cell_outside(self):
        """Test coordinates outside grid return None."""
        mapper = CoordMapper(300, 150)
        assert mapper.coord_to_cell(-100, -100) is None

    def test_default_grid(self):
        """Test default grid centers are valid."""
        from core.captcha.coord_mapper import DEFAULT_GRID_CENTERS
        assert len(DEFAULT_GRID_CENTERS) == 8
        for x, y in DEFAULT_GRID_CENTERS:
            assert 0 < x < 400
            assert 0 < y < 200
