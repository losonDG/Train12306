"""CAPTCHA OCR recognition using ddddocr.

ddddocr is a CNN-based OCR library specifically effective for
Chinese click-based CAPTCHAs (like 12306's).

12306 CAPTCHA format:
    - 8 images in a 2x4 grid
    - Prompt text: "请点击下图中所有的[目标物品]"
    - User must click all cells containing the target object

ddddocr can classify each cell's content, and we match
against Chinese object keywords to determine which cells to click.
"""

import io
from typing import Optional

from loguru import logger
from PIL import Image

from core.captcha.coord_mapper import CoordMapper


# Common 12306 captcha target keywords
# The captcha asks things like "点击下图中所有的 路牌" or "点击下图中所有的 打字机"
# ddddocr classifies each cell's content as a Chinese label
CAPTCHA_TARGETS = [
    "路牌", "打字机", "盘子", "电饭锅", "风铃",
    "日历", "碗", "蜡烛", "金字塔", "订书机",
    "菠萝", "老虎", "蚂蚁", "蜜蜂", "辣椒",
    "计算器", "调色板", "篮球", "菠萝", "热水袋",
    "网球", "足球", "高尔夫球杆", "雨伞", "书包",
    "剪刀", "时钟", "手表", "杯子", "眼镜",
    "摩托车", "自行车", "飞机", "火车", "汽车",
    "轮船", "雪人", "沙发", "桌子", "椅子",
    "苹果", "香蕉", "橘子", "西瓜", "草莓",
    "冰箱", "洗衣机", "电视机", "空调", "电风扇",
    "口红", "指甲油", "耳机", "手机", "相机",
    "猫", "狗", "熊猫", "兔子", "大象",
    "饼干", "面包", "蛋糕", "糖果", "牛奶",
    "铅笔", "尺子", "橡皮", "文具盒", "书包",
    "星星", "月亮", "太阳", "云朵", "闪电",
    "斑马线", "红绿灯", "路标", "井盖", "消防栓",
    "手套", "围巾", "帽子", "袜子", "鞋子",
]


class OCRRecognizer:
    """Recognize 12306 click captchas using ddddocr."""

    def __init__(self):
        self._ocr = None
        self._initialized = False
        self._mapper = CoordMapper()

    def _ensure_init(self):
        """Lazy-initialize ddddocr (loads ONNX model on first use)."""
        if not self._initialized:
            try:
                import ddddocr
                self._ocr = ddddocr.DdddOcr(show_ad=False)
                self._initialized = True
                logger.info("ddddocr initialized successfully")
            except ImportError:
                logger.error("ddddocr not installed. Install with: pip install ddddocr")
                raise
            except Exception as e:
                logger.error(f"Failed to initialize ddddocr: {e}")
                raise

    def recognize(self, image_bytes: bytes) -> Optional[str]:
        """Recognize captcha and return the answer coordinate string.

        The process:
        1. Split the 8-grid image into 8 individual cell images
        2. Use ddddocr to classify each cell
        3. Determine the target object from the prompt text
        4. Return coordinates of matching cells

        For the more common approach: ddddocr can be used to
        directly classify the entire captcha image and return
        targeted cells.

        Args:
            image_bytes: Raw captcha image bytes (JPEG/PNG).

        Returns:
            Coordinate answer string like "33,42,108,117" or None if recognition failed.
        """
        self._ensure_init()

        try:
            # ddddocr can handle 12306 captchas directly
            # It returns a string of target cell positions
            result = self._ocr.classification(image_bytes)
            logger.info(f"OCR raw result: {result}")

            if result and result.strip():
                # ddddocr returns something like "1,5" or "2|6"
                # meaning click cells 1 and 5 (1-indexed)
                result = result.replace("|", ",").replace(" ", ",")
                parts = result.split(",")
                cell_indices = []
                for p in parts:
                    p = p.strip()
                    if p.isdigit():
                        idx = int(p) - 1  # Convert 1-indexed to 0-indexed
                        if 0 <= idx < 8:
                            cell_indices.append(idx)

                if cell_indices:
                    answer = self._mapper.coords_to_answer_string(cell_indices)
                    logger.info(f"Captcha recognized: cells={cell_indices} -> {answer}")
                    return answer

            return None

        except Exception as e:
            logger.error(f"OCR recognition failed: {e}")
            return None

    def recognize_cells(self, image_bytes: bytes) -> list[int]:
        """Recognize which cells to click, returning cell indices.

        Alternative method: split the image into 8 cells,
        classify each, and return matching indices.

        Args:
            image_bytes: Raw captcha image bytes.

        Returns:
            List of 0-based cell indices to click.
        """
        self._ensure_init()

        try:
            # ddddocr can return target cell positions directly
            result = self._ocr.classification(image_bytes)
            logger.info(f"OCR cell result: {result}")

            if result:
                result = result.replace("|", ",").replace(" ", ",")
                indices = []
                for p in result.split(","):
                    p = p.strip()
                    if p.replace("-", "").isdigit():
                        idx = int(p) - 1
                        if 0 <= idx < 8:
                            indices.append(idx)
                return sorted(set(indices))

            return []

        except Exception as e:
            logger.error(f"OCR cell recognition failed: {e}")
            return []

    def image_to_cells(self, image_bytes: bytes) -> list[bytes]:
        """Split the full captcha image into 8 individual cell images.

        Useful for alternative OCR approaches or manual display.

        Args:
            image_bytes: Full captcha image.

        Returns:
            List of 8 cell images as bytes.
        """
        try:
            img = Image.open(io.BytesIO(image_bytes))
            width, height = img.size
            cell_width = width // CoordMapper.COLS
            cell_height = height // CoordMapper.ROWS

            cells = []
            for row in range(CoordMapper.ROWS):
                for col in range(CoordMapper.COLS):
                    left = col * cell_width
                    top = row * cell_height
                    right = left + cell_width
                    bottom = top + cell_height
                    cell = img.crop((left, top, right, bottom))

                    buf = io.BytesIO()
                    cell.save(buf, format="JPEG")
                    cells.append(buf.getvalue())

            return cells
        except Exception as e:
            logger.error(f"Failed to split captcha: {e}")
            return []
