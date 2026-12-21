import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import settings


def test_load(tmp_path, monkeypatch):
    for name in ("SMTP_USER", "SMTP_PASSWORD", "ALERT_TO", "SMTP_HOST"):
        monkeypatch.setenv(name, "from-shell")
    file = tmp_path / ".env"
    file.write_text("# note=1\n\nSMTP_USER = me@example.com \nSMTP_PASSWORD='a=b#c'\nALERT_TO=\nnonsense\n")
    settings.load(file)
    assert os.environ["SMTP_USER"] == "me@example.com"
    assert os.environ["SMTP_PASSWORD"] == "a=b#c"
    assert os.environ["ALERT_TO"] == os.environ["SMTP_HOST"] == "from-shell"
    assert "# note" not in os.environ


def test_missing_file(tmp_path):
    settings.load(tmp_path / "none")
