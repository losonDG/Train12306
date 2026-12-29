from pathlib import Path


def test_migration_preserves_existing_private_data(tmp_path):
    from scripts.migrate_user_data import migrate

    project = tmp_path / "project"
    support = tmp_path / "support"
    logs = tmp_path / "logs"
    (project / "config").mkdir(parents=True)
    (project / "data" / "cookies").mkdir(parents=True)
    (project / "data" / "logs").mkdir(parents=True)
    (project / ".env").write_text("ACCOUNT_PASSWORD=source\n", encoding="utf-8")
    (project / "config" / "config.yaml").write_text("query: {}\n", encoding="utf-8")
    (project / "config" / "stations.json").write_text("{}", encoding="utf-8")
    (project / "data" / "cookies" / "session.pkl").write_bytes(b"source-session")
    (project / "data" / "logs" / "app.log").write_text("old log", encoding="utf-8")
    support.mkdir()
    (support / ".env").write_text("ACCOUNT_PASSWORD=keep\n", encoding="utf-8")

    migrate(project, support, logs)

    assert (support / ".env").read_text(encoding="utf-8") == "ACCOUNT_PASSWORD=keep\n"
    assert (support / "config.yaml").read_text(encoding="utf-8") == "query: {}\n"
    assert (support / "cache" / "stations.json").read_text(encoding="utf-8") == "{}"
    assert (support / "cookies" / "session.pkl").read_bytes() == b"source-session"
    assert (logs / "app.log").read_text(encoding="utf-8") == "old log"
    assert ((support / "cookies" / "session.pkl").stat().st_mode & 0o077) == 0

    (support / "cookies" / "session.pkl").write_bytes(b"keep-session")
    migrate(project, support, logs)
    assert (support / "cookies" / "session.pkl").read_bytes() == b"keep-session"
