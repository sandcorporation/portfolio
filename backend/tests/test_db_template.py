"""The test-database template (tests/db_template.py): which command runs for restore and save."""

from pathlib import Path

import pytest

from tests.db_template import DbTemplate


@pytest.fixture
def fake_cli(tmp_path: Path) -> tuple[Path, Path]:
    """A stand-in for `docker exec -i <db>`: records its argv and, for mysqldump, prints a dump."""
    log = tmp_path / "calls"
    script = tmp_path / "cli"
    script.write_text(
        f'#!/bin/sh\necho "$@" >>{log}\ncase "$1" in mysqldump) echo "CREATE TABLE t (id int);";;'
        f" mysql) cat >>{log}.stdin;; esac\n"
    )
    script.chmod(0o755)
    return script, log


def test_without_both_variables_there_is_no_template() -> None:
    assert DbTemplate.from_env({}) is None
    assert DbTemplate.from_env({"PORTFOLIO_DB_TEMPLATE": "/x/tpl.sql"}) is None
    assert DbTemplate.from_env({"PORTFOLIO_DB_CLI": "docker exec -i db"}) is None


def test_save_then_restore_runs_the_cli_against_the_named_database(
    tmp_path: Path, fake_cli: tuple[Path, Path]
) -> None:
    script, log = fake_cli
    dump = tmp_path / "cache" / "tpl.sql"
    template = DbTemplate.from_env(
        {"PORTFOLIO_DB_TEMPLATE": str(dump), "PORTFOLIO_DB_CLI": str(script)}
    )
    assert template is not None
    assert not template.exists()

    template.save("test_portfolio")
    assert template.exists()
    assert dump.read_text() == "CREATE TABLE t (id int);\n"
    assert not dump.with_suffix(".part").exists()

    template.restore("test_portfolio")
    calls = log.read_text()
    assert "mysqldump" in calls
    assert (
        "CREATE DATABASE `test_portfolio` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs" in calls
    )
    assert "mysql -uroot -pportfolio-root test_portfolio" in calls
    assert (tmp_path / "calls.stdin").read_text() == "CREATE TABLE t (id int);\n"
