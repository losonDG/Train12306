"""Copy existing source-run data into macOS user directories without overwriting it."""

import shutil
import sys
from pathlib import Path


def _copy_if_missing(source: Path, destination: Path, private: bool = False) -> None:
    if not source.is_file() or destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    if private:
        destination.chmod(0o600)


def migrate(project: Path, support: Path, logs: Path) -> None:
    support.mkdir(parents=True, exist_ok=True, mode=0o700)
    (support / "cookies").mkdir(parents=True, exist_ok=True, mode=0o700)
    (support / "cache").mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)

    _copy_if_missing(project / ".env", support / ".env", private=True)
    _copy_if_missing(project / "config" / "config.yaml", support / "config.yaml")
    _copy_if_missing(project / "config" / "stations.json", support / "cache" / "stations.json")
    for source in (project / "data" / "cookies").glob("*.pkl"):
        _copy_if_missing(source, support / "cookies" / source.name, private=True)
    for source in (project / "data" / "logs").glob("*.log"):
        _copy_if_missing(source, logs / source.name)


if __name__ == "__main__":
    project = Path(sys.argv[1]).resolve()
    home = Path.home()
    migrate(
        project,
        home / "Library" / "Application Support" / "Train12306",
        home / "Library" / "Logs" / "Train12306",
    )
