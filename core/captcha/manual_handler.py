"""Manual captcha handler for GUI-based fallback.

When OCR fails, this handler shows the captcha image to the user
and collects their click input through the GUI.

Designed to be called from any thread — uses signals/callbacks
to safely interact with the GUI.
"""

from typing import Callable, Optional

from loguru import logger

from core.captcha.coord_mapper import CoordMapper


class ManualCaptchaHandler:
    """Handles manual captcha input from the user via GUI callbacks.

    Can work in two modes:
    1. Synchronous (blocking): wait for user input via a callback mechanism
    2. Asynchronous (non-blocking): emit a signal/callback when input is ready

    For the GUI integration, the application registers a callback function
    that shows a captcha dialog and returns the user's answer.
    """

    def __init__(self):
        self._mapper = CoordMapper()
        self._gui_callback: Optional[Callable] = None
        self._current_image: Optional[bytes] = None

    def set_gui_callback(self, callback: Callable[[bytes], Optional[str]]):
        """Register a GUI callback for showing the captcha dialog.

        The callback receives the image bytes and should return
        the answer string (e.g. "33,42,108,117") or None if cancelled.

        Args:
            callback: Function that takes image bytes and returns answer string.
        """
        self._gui_callback = callback
        logger.info("Manual captcha GUI callback registered")

    def request_input(self, image_bytes: bytes) -> Optional[str]:
        """Request manual captcha input from the user.

        If a GUI callback is registered, it will be called with the image.
        Otherwise, this is a no-op stub that returns None.

        Args:
            image_bytes: Captcha image bytes to display.

        Returns:
            Answer string or None if cancelled/unavailable.
        """
        self._current_image = image_bytes

        if self._gui_callback:
            try:
                answer = self._gui_callback(image_bytes)
                if answer:
                    logger.info(f"Manual captcha answer received: {answer}")
                    return answer
                else:
                    logger.warning("Manual captcha input cancelled")
                    return None
            except Exception as e:
                logger.error(f"Manual captcha callback error: {e}")
                return None
        else:
            logger.warning("No GUI callback registered for manual captcha")
            return None

    def request_cell_selection(self, image_bytes: bytes) -> Optional[list[int]]:
        """Request manual cell selection from the user.

        Alternative to coordinate input — user clicks on cells
        and we convert click positions to cell indices.

        Args:
            image_bytes: Captcha image bytes.

        Returns:
            List of 0-based cell indices or None.
        """
        self._current_image = image_bytes

        if self._gui_callback:
            try:
                answer = self._gui_callback(image_bytes)
                if answer:
                    # Parse the answer: could be coordinate string or cell indices
                    return self._parse_to_cells(answer)
                return None
            except Exception as e:
                logger.error(f"Manual cell selection error: {e}")
                return None
        return None

    def _parse_to_cells(self, answer: str) -> list[int]:
        """Parse an answer string to cell indices.

        Supports multiple formats:
        - "33,42,108,117" → coordinate pairs → cell indices
        - "1,3,5" → direct cell indices (1-indexed)
        - "0,2,4" → direct cell indices (0-indexed, detected by small numbers)

        Returns:
            List of 0-based cell indices.
        """
        parts = [p.strip() for p in answer.replace("|", ",").replace(" ", ",").split(",")]
        parts = [p for p in parts if p]

        # Heuristic: if all values are small (< 10), treat as cell indices
        if all(p.isdigit() and int(p) < 10 for p in parts):
            indices = []
            for p in parts:
                idx = int(p)
                if 1 <= idx <= 8:  # 1-indexed
                    indices.append(idx - 1)
                elif 0 <= idx < 8:  # 0-indexed
                    indices.append(idx)
            return sorted(set(indices))

        # Otherwise treat as coordinate pairs
        if len(parts) % 2 == 0:
            indices = []
            for i in range(0, len(parts), 2):
                try:
                    x = int(parts[i])
                    y = int(parts[i + 1])
                    cell = self._mapper.coord_to_cell(x, y)
                    if cell is not None:
                        indices.append(cell)
                except (ValueError, IndexError):
                    continue
            return sorted(set(indices))

        return []

    @property
    def current_image(self) -> Optional[bytes]:
        """Get the current captcha image being presented."""
        return self._current_image


# Module-level singleton
manual_handler = ManualCaptchaHandler()
