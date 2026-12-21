"""Reads alert settings from the .env file, one NAME=value per line. Filled-in lines replace shell values."""
import os
from pathlib import Path

FILE = Path(__file__).with_name(".env")


def load(path=FILE):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if sep and value and not name.startswith("#"):
            os.environ[name] = value
