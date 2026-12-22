"""kis.KisClient.access_token(): 저장 토큰 재사용·만료 재발급, 거부 토큰 폐기, 동시 요청 발급 1회, 발급 제한 대기.

실제 한국투자증권에 접속하지 않는다. 세션은 가짜 객체로 바꾸고 time.sleep은 기록만 한다.
토큰 파일은 conftest가 tmp_path로 돌려 둔다.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from krstock import kis

APP_KEY = "PSTESTKEY123456"
THREADS = 6


class FakeResponse:
    def __init__(self, data: dict, status_code: int = 200):
        self._data = data
        self.status_code = status_code
        self.text = json.dumps(data)

    def json(self):
        return self._data


def _expires_text(delta: dt.timedelta) -> str:
    return (dt.datetime.now(kis.KST) + delta).strftime("%Y-%m-%d %H:%M:%S")


def issued_ok(n: int) -> dict:
    return {"access_token": f"NEW{n}", "access_token_token_expired": _expires_text(dt.timedelta(hours=24))}


class FakeSession:
    """토큰 발급(post)과 시세 조회(get)를 흉내 낸다.

    on_issue(n): n번째 발급 요청의 응답. on_get(token): 그 토큰으로 온 조회 요청의 응답.
    """

    def __init__(self, on_issue=issued_ok, on_get=None, issue_delay: float = 0.0):
        self.on_issue = on_issue
        self.on_get = on_get or (lambda token: {"rt_cd": "0", "output": {"token": token}})
        self.issue_delay = issue_delay
        self.post_calls = 0
        self.get_tokens = []
        self._lock = threading.Lock()

    def post(self, url, timeout=None, json=None):
        with self._lock:
            self.post_calls += 1
            n = self.post_calls
        if self.issue_delay:
            threading.Event().wait(self.issue_delay)     # 다른 스레드가 끼어들 틈을 만든다
        return FakeResponse(self.on_issue(n))

    def get(self, url, headers=None, params=None, timeout=None):
        token = headers["authorization"].split(" ", 1)[1]
        with self._lock:
            self.get_tokens.append(token)
        return FakeResponse(self.on_get(token))


@pytest.fixture
def sleeps(monkeypatch):
    calls = []
    monkeypatch.setattr(kis.time, "sleep", lambda s: calls.append(s))
    return calls


def make_client(session: FakeSession, env: str = "real") -> kis.KisClient:
    client = kis.KisClient(APP_KEY, "SECRET", env)
    client._session = session
    return client


def save_token(token: str, expires_in: dt.timedelta, key: str = APP_KEY, env: str = "real") -> None:
    kis.TOKEN_FILE.write_text(json.dumps({
        "access_token": token,
        "expires_at": (dt.datetime.now(kis.KST) + expires_in).isoformat(timespec="seconds"),
        "env": env, "key_tail": key[-6:],
    }), encoding="utf-8")


def saved_token() -> str | None:
    if not kis.TOKEN_FILE.exists():
        return None
    return json.loads(kis.TOKEN_FILE.read_text(encoding="utf-8"))["access_token"]


# ── 저장 토큰 ─────────────────────────────────────────────────

def test_token_file_is_redirected_to_tmp(tmp_path):
    assert kis.TOKEN_FILE.parent == tmp_path


def test_access_token_reuses_valid_saved_token(sleeps):
    save_token("SAVED", dt.timedelta(hours=12))
    session = FakeSession()
    assert make_client(session).access_token() == "SAVED"
    assert session.post_calls == 0


def test_access_token_reissues_when_saved_token_expired(sleeps):
    save_token("SAVED", -dt.timedelta(hours=1))
    session = FakeSession()
    assert make_client(session).access_token() == "NEW1"
    assert session.post_calls == 1


def test_access_token_saves_reissued_token_to_file(sleeps):
    save_token("SAVED", -dt.timedelta(hours=1))
    make_client(FakeSession()).access_token()
    assert saved_token() == "NEW1"


def test_access_token_reissues_when_saved_token_expires_within_refresh_margin(sleeps):
    save_token("SAVED", kis.REFRESH_MARGIN - dt.timedelta(minutes=1))
    session = FakeSession()
    assert make_client(session).access_token() == "NEW1"


def test_access_token_reuses_saved_token_just_outside_refresh_margin(sleeps):
    save_token("SAVED", kis.REFRESH_MARGIN + dt.timedelta(minutes=1))
    session = FakeSession()
    assert make_client(session).access_token() == "SAVED"


def test_access_token_reissues_when_saved_token_belongs_to_other_app_key(sleeps):
    save_token("SAVED", dt.timedelta(hours=12), key="OTHERKEY999999")
    session = FakeSession()
    assert make_client(session).access_token() == "NEW1"


def test_access_token_reissues_when_saved_token_belongs_to_other_env(sleeps):
    save_token("SAVED", dt.timedelta(hours=12), env="mock")
    session = FakeSession()
    assert make_client(session, env="real").access_token() == "NEW1"


def test_access_token_reissues_when_token_file_is_corrupt(sleeps):
    kis.TOKEN_FILE.write_text("{not json", encoding="utf-8")
    session = FakeSession()
    assert make_client(session).access_token() == "NEW1"


# ── 서버가 거부한 토큰 ───────────────────────────────────────

def _reject(old: str, code: str):
    return lambda token: ({"rt_cd": "1", "msg_cd": code, "msg1": "기간이 만료된 token 입니다."}
                          if token == old else {"rt_cd": "0", "output": {"token": token}})


@pytest.mark.parametrize("code", sorted(kis.TOKEN_REJECTED))
def test_get_retries_with_new_token_after_rejection(sleeps, code):
    save_token("OLD", dt.timedelta(hours=12))
    session = FakeSession(on_get=_reject("OLD", code))
    data = make_client(session).get("/x", "TR", {})
    assert data["output"]["token"] == "NEW1"
    assert session.get_tokens == ["OLD", "NEW1"]


def test_get_rejection_replaces_saved_token_file(sleeps):
    save_token("OLD", dt.timedelta(hours=12))
    make_client(FakeSession(on_get=_reject("OLD", "EGW00121"))).get("/x", "TR", {})
    assert saved_token() == "NEW1"


def test_discard_token_keeps_newer_token_from_other_thread(sleeps):
    save_token("NEWER", dt.timedelta(hours=12))
    client = make_client(FakeSession())
    assert client.access_token() == "NEWER"
    client._discard_token("OLD")                 # 늦게 도착한 거부: 이미 다른 토큰으로 바뀐 상태
    assert client.access_token() == "NEWER"
    assert saved_token() == "NEWER"


def test_concurrent_rejections_issue_token_once(sleeps):
    save_token("OLD", dt.timedelta(hours=12))
    barrier = threading.Barrier(THREADS)

    def on_get(token):
        if token == "OLD":
            barrier.wait(timeout=10)             # 6개 스레드가 모두 OLD로 거부당한 뒤에 진행
            return {"rt_cd": "1", "msg_cd": "EGW00121", "msg1": "유효하지 않은 token"}
        return {"rt_cd": "0", "output": {"token": token}}

    session = FakeSession(on_get=on_get, issue_delay=0.05)
    client = make_client(session)
    with ThreadPoolExecutor(THREADS) as ex:
        results = list(ex.map(lambda _: client.get("/x", "TR", {}), range(THREADS)))
    assert session.post_calls == 1
    assert {r["output"]["token"] for r in results} == {"NEW1"}


def test_concurrent_first_access_issues_token_once(sleeps):
    barrier = threading.Barrier(THREADS)
    session = FakeSession(issue_delay=0.05)
    client = make_client(session)

    def first_access(_):
        barrier.wait(timeout=10)
        return client.access_token()

    with ThreadPoolExecutor(THREADS) as ex:
        tokens = list(ex.map(first_access, range(THREADS)))
    assert session.post_calls == 1
    assert set(tokens) == {"NEW1"}


# ── 발급 제한 ─────────────────────────────────────────────────

def _limited_then_ok(limited_times: int):
    def on_issue(n):
        if n <= limited_times:
            return {"error_code": kis.TOKEN_ISSUE_LIMITED, "error_description": "접근토큰 발급 잠시 후 다시 시도하세요(1분당 1회)"}
        return issued_ok(n)
    return on_issue


def test_issue_limited_waits_61_seconds_before_retry(sleeps):
    session = FakeSession(on_issue=_limited_then_ok(1))
    make_client(session).access_token()
    assert sleeps == [61]


def test_issue_limited_then_returns_token_from_retry(sleeps):
    session = FakeSession(on_issue=_limited_then_ok(1))
    assert make_client(session).access_token() == "NEW2"
    assert session.post_calls == 2


def test_issue_limited_on_every_attempt_raises_kis_error(sleeps):
    session = FakeSession(on_issue=_limited_then_ok(99))
    with pytest.raises(kis.KisError):
        make_client(session).access_token()


def test_issue_other_error_raises_without_waiting(sleeps):
    session = FakeSession(on_issue=lambda n: {"error_code": "EGW00103", "error_description": "유효하지 않은 AppKey"})
    with pytest.raises(kis.KisError):
        make_client(session).access_token()
    assert sleeps == []


# ── 환경 설정 ─────────────────────────────────────────────────

def test_from_env_returns_none_without_keys():
    assert kis.KisClient.from_env() is None


def test_from_env_reads_keys_from_env_file(tmp_path):
    (tmp_path / ".env").write_text("KIS_APP_KEY=AAA111222\nKIS_APP_SECRET=BBB\nKIS_ENV=mock\n", encoding="utf-8")
    client = kis.KisClient.from_env()
    assert (client.app_key, client.env) == ("AAA111222", "mock")


def test_from_env_prefers_environment_variable_over_env_file(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("KIS_APP_KEY=FROMFILE\nKIS_APP_SECRET=BBB\n", encoding="utf-8")
    monkeypatch.setenv("KIS_APP_KEY", "FROMENV")
    assert kis.KisClient.from_env().app_key == "FROMENV"
