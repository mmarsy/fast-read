import os
import subprocess
import sys

import pytest


def run(*args, encoding="cp1250", **env):
    return subprocess.run(
        [sys.executable, "-m", "fast_reading", *args],
        env={**os.environ, "PYTHONUTF8": "0", "PYTHONIOENCODING": encoding, **env},
        input=b"",
        capture_output=True,
        timeout=30,
    )


def test_help_in_a_legacy_encoding():
    result = run("--help")
    assert result.returncode == 0, result.stderr
    assert b"fastread serve" in result.stdout


def test_library_in_a_legacy_encoding(tmp_path):
    (tmp_path / "日本 żaba.txt").write_text("x")
    config = {"FASTREAD_CONFIG": str(tmp_path / "config.json")}
    assert run("link", str(tmp_path), **config).returncode == 0
    result = run("library", **config)
    assert result.returncode == 0, result.stderr
    assert "żaba.txt" in result.stdout.decode("cp1250")


@pytest.mark.parametrize("args, message", [(["missing.pdf"], b"cannot read"), ([], b"no text")])
def test_errors_are_short(args, message):
    result = run(*args)
    assert result.returncode == 2
    assert message in result.stderr and b"Traceback" not in result.stderr
