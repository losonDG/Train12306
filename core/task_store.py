"""Save task choices locally; loading never starts a booking task."""

import json
import os
from dataclasses import asdict
from pathlib import Path

from core.booking.booking_engine import TaskConfig


def load_tasks(path: Path) -> dict[str, TaskConfig]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("任务配置格式无效")
    tasks = {}
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            # Older task files contain this retired option; keep the task.
            task = TaskConfig(**{key: value for key, value in item.items()
                                 if key not in {"enable_waitlist", "execution_mode"}})
        except (TypeError, ValueError):
            continue
        if task.task_id and task.task_name:
            tasks[task.task_id] = task
    return tasks


def save_tasks(path: Path, tasks: dict[str, TaskConfig]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump([asdict(task) for task in tasks.values()], stream, ensure_ascii=False, indent=2)
    os.replace(temporary, path)
