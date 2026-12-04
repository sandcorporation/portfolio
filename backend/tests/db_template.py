"""Test-database template (technique A3): the migrated schema is cached as a MySQL dump.

CI sets two variables (scripts/ci/db.sh prints the same commands):

- ``PORTFOLIO_DB_TEMPLATE``  dump file path (cached by migration-file hash, saved on main only)
- ``PORTFOLIO_DB_CLI``       command prefix that runs ``mysql``/``mysqldump`` as root against the
                             test server, e.g. ``docker exec -i ci-db``

With the dump present the test database is restored from it and Django's own ``migrate`` only
confirms there is nothing left to apply (a stale dump still ends up correct: the difference is
migrated). Without it, migrate runs as usual and the result is dumped for the next run.
Locally neither variable is set and nothing changes.
"""

from __future__ import annotations

import os
import shlex
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO

ROOT_ARGS = ["-uroot", "-pportfolio-root"]
# test_portfolio is created like pytest-django would (settings DATABASES["default"]["TEST"]).
CREATE = (
    "DROP DATABASE IF EXISTS `{name}`; "
    "CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs"
)


@dataclass(frozen=True)
class DbTemplate:
    dump: Path
    cli: list[str]

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> DbTemplate | None:
        source: Mapping[str, str] = os.environ if env is None else env
        path, cli = source.get("PORTFOLIO_DB_TEMPLATE"), source.get("PORTFOLIO_DB_CLI")
        if not path or not cli:
            return None
        return cls(Path(path), shlex.split(cli))

    def exists(self) -> bool:
        return self.dump.is_file() and self.dump.stat().st_size > 0

    def restore(self, name: str) -> None:
        """Create database `name` empty and load the dump into it."""
        self._run(["mysql", *ROOT_ARGS, "-e", CREATE.format(name=name)])
        with self.dump.open("rb") as handle:
            self._run(["mysql", *ROOT_ARGS, name], stdin=handle)

    def save(self, name: str) -> None:
        """Dump the migrated database `name` to the dump file (atomically)."""
        self.dump.parent.mkdir(parents=True, exist_ok=True)
        part = self.dump.with_suffix(".part")
        with part.open("wb") as handle:
            self._run(
                [
                    "mysqldump",
                    *ROOT_ARGS,
                    "--no-tablespaces",
                    "--skip-comments",
                    "--skip-triggers",
                    "--single-transaction",
                    "--set-gtid-purged=OFF",
                    name,
                ],
                stdout=handle,
            )
        part.replace(self.dump)

    def _run(
        self,
        command: list[str],
        stdin: IO[bytes] | None = None,
        stdout: IO[bytes] | None = None,
    ) -> None:
        subprocess.run(  # noqa: S603 — fixed argv, no shell
            [*self.cli, *command],
            check=True,
            stdin=stdin if stdin is not None else subprocess.DEVNULL,
            stdout=stdout if stdout is not None else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
