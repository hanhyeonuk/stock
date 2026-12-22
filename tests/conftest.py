"""테스트 공용 준비물.

- 모든 테스트: 실제 .env·.kis_token.json·cache/·output/에 닿지 않게 경로와 환경 변수를 tmp_path로 돌린다.
- network 마커가 없는 테스트: 외부 접속(requests, 소켓)을 막아 실수로 네트워크를 쓰면 바로 실패하게 한다.
- 합성 일봉 준비물(make_daily, daily). 수급·뉴스·공시·지표 생성기는 synth.py에 있다(값은 시드로 고정).
"""
from __future__ import annotations

import datetime as dt
import socket

import pandas as pd
import pytest
import requests

from krstock import backtest, envfile, kis
from synth import synth_daily, weekdays_ending


# ── 격리 ──────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _isolate_files_and_env(monkeypatch, tmp_path):
    """비밀 정보 파일·캐시·출력 경로를 tmp_path로 돌리고, 키 환경 변수를 지운다."""
    env_file = tmp_path / ".env"
    original_load_env = envfile.load_env

    def load_tmp_env(path=env_file):
        return original_load_env(path)

    monkeypatch.setattr(envfile, "ENV_FILE", env_file)
    monkeypatch.setattr(envfile, "load_env", load_tmp_env)
    monkeypatch.setattr(kis, "load_env", load_tmp_env)
    monkeypatch.setattr(kis, "TOKEN_FILE", tmp_path / ".kis_token.json")
    monkeypatch.setattr(backtest, "CACHE_DIR", tmp_path / "cache")
    try:
        from krstock import news_ai
        monkeypatch.setattr(news_ai, "CACHE_FILE", tmp_path / "cache" / "news_claude.json")
    except ImportError:      # anthropic 미설치 환경
        pass
    for key in ("KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ENV", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)          # 상대 경로(cache/, output/)도 tmp_path 아래로


@pytest.fixture(autouse=True)
def _block_network(request, monkeypatch):
    if request.node.get_closest_marker("network"):
        return

    def blocked(*args, **kwargs):
        raise RuntimeError("단위 테스트에서 네트워크 호출 금지 (통합 테스트는 @pytest.mark.network)")

    monkeypatch.setattr(requests.Session, "request", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)


# ── 준비물 ────────────────────────────────────────────────────

@pytest.fixture
def make_daily():
    """make_daily(n=90, end=날짜, seed=0, ...) → 합성 일봉."""
    def factory(n: int = 90, end: dt.date = dt.date(2026, 12, 8), seed: int = 0, **kwargs) -> pd.DataFrame:
        return synth_daily(weekdays_ending(end, n), seed=seed, **kwargs)
    return factory


@pytest.fixture
def daily(make_daily) -> pd.DataFrame:
    return make_daily()
