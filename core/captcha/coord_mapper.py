"""Coordinate mapping for 12306's 8-grid click captcha.

12306 captcha format:
    - 8 images arranged in a 2-row x 4-column grid
    - Each cell is approximately 75x75 pixels
    - The answer format is "x1,y1,x2,y2" where each (x,y)
      is the CENTER pixel of a clicked cell

Standard center coordinates (approximate, for 300x150 image):
    Row 1 (y ~ 38-45):  Col 1 x=33  Col 2 x=108  Col 3 x=183  Col 4 x=258
    Row 2 (y ~ 113-120): Col 1 x=33  Col 2 x=108  Col 3 x=183  Col 4 x=258

For a typical 300x150 captcha image, the bounding box of the grid
is approximately: x=[5, 275], y=[10, 130].
"""

from typing import Optional


# Standard grid center coordinates for 8 cells on a ~300x150 image
DEFAULT_GRID_CENTERS: list[tuple[int, int]] = [
    # Row 1: cells 1-4
    (33, 42),    # Cell 0: row 0, col 0
    (108, 42),   # Cell 1: row 0, col 1
    (183, 42),   # Cell 2: row 0, col 2
    (258, 42),   # Cell 3: row 0, col 3
    # Row 2: cells 5-8
    (33, 117),   # Cell 4: row 1, col 0
    (108, 117),  # Cell 5: row 1, col 1
    (183, 117),  # Cell 6: row 1, col 2
    (258, 117),  # Cell 7: row 1, col 3
]


class CoordMapper:
    """Map between cell indices and pixel coordinates for the 8-grid captcha.

    Handles both static (default grid) and dynamic (image-size-aware) mapping.
    """

    ROWS = 2
    COLS = 4
    TOTAL_CELLS = 8

    def __init__(self, image_width: int = 300, image_height: int = 150):
        self.image_width = image_width
        self.image_height = image_height
        self._centers = self._compute_centers()

    def _compute_centers(self) -> list[tuple[int, int]]:
        """Compute grid center coordinates based on image dimensions.

        The captcha grid typically uses ~90% of the image width
        and ~85% of the image height, centered.
        """
        margin_x = int(self.image_width * 0.05)
        margin_y = int(self.image_height * 0.08)
        cell_width = (self.image_width - 2 * margin_x) // self.COLS
        cell_height = (self.image_height - 2 * margin_y) // self.ROWS

        centers = []
        for row in range(self.ROWS):
            for col in range(self.COLS):
                cx = margin_x + col * cell_width + cell_width // 2
                cy = margin_y + row * cell_height + cell_height // 2
                centers.append((cx, cy))
        return centers

    def cell_to_coord(self, cell_index: int) -> Optional[tuple[int, int]]:
        """Convert a 0-based cell index to pixel coordinates.

        Args:
            cell_index: 0-7, where 0-3 are top row (left to right)
                       and 4-7 are bottom row (left to right).

        Returns:
            (x, y) center coordinates or None if index out of range.
        """
        if 0 <= cell_index < self.TOTAL_CELLS:
            return self._centers[cell_index]
        return None

    def coords_to_answer_string(self, cell_indices: list[int]) -> str:
        """Convert a list of cell indices to the answer string format.

        Format: "x1,y1,x2,y2" (comma-separated coordinate pairs)

        Args:
            cell_indices: List of 0-based cell indices that should be clicked.

        Returns:
            Answer string like "33,42,108,42,183,117".
        """
        coords = []
        for idx in cell_indices:
            coord = self.cell_to_coord(idx)
            if coord:
                coords.append(str(coord[0]))
                coords.append(str(coord[1]))
        return ",".join(coords)

    def coord_to_cell(self, x: int, y: int) -> Optional[int]:
        """Convert pixel coordinates to the nearest cell index.

        Useful for manual captcha input (user clicks on image).

        Args:
            x: X pixel coordinate.
            y: Y pixel coordinate.

        Returns:
            Cell index 0-7 or None if click is outside the grid.
        """
        min_dist = float("inf")
        best_cell = None
        for idx, (cx, cy) in enumerate(self._centers):
            dist = (x - cx) ** 2 + (y - cy) ** 2
            if dist < min_dist and dist < 2500:  # ~50px radius tolerance
                min_dist = dist
                best_cell = idx
        return best_cell

    @staticmethod
    def get_default_answer(cell_indices: list[int]) -> str:
        """Get the answer string using the default grid (300x150)."""
        coords = []
        for idx in cell_indices:
            if 0 <= idx < 8:
                cx, cy = DEFAULT_GRID_CENTERS[idx]
                coords.append(str(cx))
                coords.append(str(cy))
        return ",".join(coords)
