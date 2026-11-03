"""프로젝트 폴더의 .env 읽기. 같은 이름의 환경 변수가 있으면 그쪽이 우선한다."""
from __future__ import annotations

import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_env(path: Path = ENV_FILE) -> dict:
    """KEY=VALUE 형식의 .env 읽기(# 주석 무시)."""
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def get_env(key: str, default: str | None = None) -> str | None:
    return os.environ.get(key) or load_env().get(key) or default
