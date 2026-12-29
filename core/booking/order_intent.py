"""Durable per-account guard for a submission whose outcome may be pending."""

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from config.settings import settings


class OrderIntentStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    @classmethod
    def for_username(cls, username: str) -> "OrderIntentStore":
        account_hash = hashlib.sha256(username.encode("utf-8")).hexdigest()[:16]
        return cls(settings.data_dir / "order_intents" / f"{account_hash}.json")

    def pending(self) -> bool:
        # A damaged or incomplete file is still an unresolved submission.
        return self.path.exists()

    def begin(self, train: str, travel_date: str, seat: str, passenger_count: int) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "status": "submitting",
            "train": train,
            "travel_date": travel_date,
            "seat": seat,
            "passenger_count": passenger_count,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        return True

    def mark_confirmed(self, order_id: str) -> None:
        # Keep the guard until the user has resolved the unpaid order.
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data.update({"status": "confirmed", "order_id": order_id})
        temporary = self.path.with_suffix(".tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
