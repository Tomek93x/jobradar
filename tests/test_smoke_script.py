"""The smoke-test script stays valid bash and free of secrets (it never runs in CI)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "smoke_test.sh"


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not installed")
def test_smoke_script_is_valid_bash() -> None:
    result = subprocess.run(
        ["bash", "-n", "scripts/smoke_test.sh"],  # relative: Windows bash rejects C:/ paths
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_smoke_script_has_no_secrets() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r"(?i)(token|password|haslo|secret|authorization|api[_-]?key)", text)
    assert "-u " not in text  # no basic-auth credentials


def test_smoke_script_covers_all_apps() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    for app in ("jobradar", "airport", "ksef", "tasks", "orderflow", "clipmind"):
        assert f'"{app}.$DOMAIN"' in text
