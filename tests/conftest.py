from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from mermaid_arch.browser import BrowserSession
from mermaid_arch.models import DiagramError


@pytest.fixture(scope="session")
def browser_session() -> Iterator[BrowserSession]:
    """One headless Chromium for the whole run; tests needing it skip when none can launch.

    With MERMAID_ARCH_REQUIRE_BROWSER=1, as in CI, they fail instead: a skip there would pass
    a run that rendered nothing.
    """
    with BrowserSession() as session:
        try:
            session.describe()
        except DiagramError as exc:
            if os.environ.get("MERMAID_ARCH_REQUIRE_BROWSER") == "1":
                pytest.fail(str(exc))
            pytest.skip(str(exc))
        yield session


@pytest.fixture
def in_own_thread(browser_session: BrowserSession) -> Iterator[Callable[..., Any]]:
    """Calls `function(*args)` for code that opens its own BrowserSession: `main`, `run_doctor`.

    Playwright's sync API runs once per thread, and `browser_session` holds this thread's for
    the whole run. Skips, like `browser_session`, when no Chromium can launch.
    """
    with ThreadPoolExecutor(max_workers=1) as pool:
        yield lambda function, *args: pool.submit(function, *args).result()


@pytest.fixture
def icons(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MERMAID_ARCH_CACHE", str(tmp_path))
    path = tmp_path / "icons"
    path.mkdir()
    (path / "test.json").write_text(
        json.dumps(
            {
                "prefix": "test",
                "width": 24,
                "height": 24,
                "lastModified": 1700000000,
                "icons": {
                    "account": {
                        "body": (
                            '<defs><linearGradient id="paint"><stop stop-color="red"/>'
                            '<stop offset="1" stop-color="blue"/></linearGradient></defs>'
                            '<path fill="url(#paint)" stroke="#0a7" stroke-width="3" '
                            'd="M2 2h20v20H2z"/>'
                        )
                    },
                    "store": {
                        "body": (
                            '<defs><linearGradient id="paint"><stop stop-color="green"/>'
                            '<stop offset="1" stop-color="yellow"/></linearGradient></defs>'
                            '<path fill="url(#paint)" d="M2 2h20v20H2z"/>'
                        )
                    },
                    "badge": {
                        "body": (
                            '<circle cx="12" cy="12" r="10" fill="#e11d48"/>'
                            '<rect x="8" y="8" width="8" height="8"/>'
                            '<g stroke="#0a7" stroke-width="2">'
                            '<path stroke="none" d="M2 2h4v4H2z"/><path d="M18 2h4v4h-4z"/></g>'
                        )
                    },
                },
                "aliases": {"person": {"parent": "account"}, "member": {"parent": "person"}},
            }
        )
    )
