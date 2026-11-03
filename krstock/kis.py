"""한국투자증권 KIS Developers Open API 클라이언트 (시세 조회 전용, 주문 기능 없음).

- 인증 정보는 프로젝트 폴더의 .env(KIS_APP_KEY, KIS_APP_SECRET, KIS_ENV=real|mock)에서 읽는다.
  같은 이름의 환경 변수가 있으면 그쪽이 우선한다.
- 접근 토큰(24시간 유효)은 .kis_token.json에 저장해 재사용하고, 다음 경우 자동으로 새로 발급한다.
  · 저장된 토큰의 만료 시각이 10분 이내로 다가왔거나 지났을 때 (만료 시각은 KIS가 알려 준 한국 시간 기준)
  · 서버가 토큰을 거부했을 때(만료·무효) → 새 토큰으로 같은 요청을 다시 보낸다
  · 발급이 1분에 1번으로 제한돼 거절되면 61초 기다렸다가 다시 시도한다
  여러 스레드가 동시에 만료를 만나도 새 토큰은 한 번만 발급한다.
- 초당 호출 제한(실전 20건, 모의 2건 안팎)을 넘지 않게 호출 간격을 둔다.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
from pathlib import Path

import requests

from .envfile import load_env

ROOT = Path(__file__).resolve().parent.parent
TOKEN_FILE = ROOT / ".kis_token.json"
BASE_URLS = {"real": "https://openapi.koreainvestment.com:9443",
             "mock": "https://openapivts.koreainvestment.com:29443"}
CALLS_PER_SEC = {"real": 15, "mock": 2}   # 공식 한도보다 조금 낮게
KST = dt.timezone(dt.timedelta(hours=9))
TOKEN_REJECTED = {"EGW00121", "EGW00123"}   # 유효하지 않은 토큰, 만료된 토큰
TOKEN_ISSUE_LIMITED = "EGW00133"           # 토큰 발급 1분당 1회 제한
RATE_LIMITED = "EGW00201"                  # 초당 거래건수 초과
REFRESH_MARGIN = dt.timedelta(minutes=10)  # 만료 이만큼 전에 미리 새로 발급

RANK_SORTS = {"volume": "0", "volume_increase": "1", "turnover": "2", "value": "3", "value_turnover": "4"}
# 순위 제외 대상(자리별 1=제외): 투자위험·경고·주의, 관리종목, 정리매매, 불성실공시, 우선주, 거래정지, ETF, ETN,
# 신용주문불가, SPAC. 신용주문불가(9번째)는 신규 상장주 등이 빠지므로 제외하지 않는다.
RANK_EXCLUDE = "1111111101"


class KisError(RuntimeError):
    pass


def _num(text) -> float:
    try:
        return float(str(text).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


class KisClient:
    def __init__(self, app_key: str, app_secret: str, env: str = "real"):
        if env not in BASE_URLS:
            raise KisError(f"KIS_ENV는 real 또는 mock이어야 합니다 (현재: {env})")
        self.app_key, self.app_secret, self.env = app_key, app_secret, env
        self.base = BASE_URLS[env]
        self._session = requests.Session()
        self._token: dict | None = None
        self._token_lock = threading.Lock()
        self._rate_lock = threading.Lock()
        self._last_call = 0.0

    @classmethod
    def from_env(cls) -> "KisClient | None":
        """.env/환경 변수에 키가 있으면 클라이언트, 없으면 None."""
        env = {**load_env(), **{k: v for k, v in os.environ.items() if k.startswith("KIS_")}}
        key, secret = env.get("KIS_APP_KEY"), env.get("KIS_APP_SECRET")
        if not key or not secret:
            return None
        return cls(key, secret, env.get("KIS_ENV", "real").lower())

    # ── 인증 ──────────────────────────────────────────────────

    def _token_valid(self, token: dict | None) -> bool:
        """이 앱키·환경의 토큰이고, 만료까지 REFRESH_MARGIN 이상 남았는가."""
        if not token or token.get("env") != self.env or token.get("key_tail") != self.app_key[-6:]:
            return False
        try:
            expires = dt.datetime.fromisoformat(token["expires_at"])
        except (KeyError, ValueError):
            return False
        if expires.tzinfo is None:            # 이전 버전이 저장한 시각(시간대 없음)은 한국 시간으로 본다
            expires = expires.replace(tzinfo=KST)
        return expires - REFRESH_MARGIN > dt.datetime.now(KST)

    def _load_saved_token(self) -> dict | None:
        try:
            return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return None

    def access_token(self) -> str:
        """유효한 토큰. 메모리 → 저장 파일 → 새 발급 순으로 찾는다."""
        with self._token_lock:
            if not self._token_valid(self._token):
                self._token = self._load_saved_token()
            if not self._token_valid(self._token):
                self._token = self._issue_token()
                TOKEN_FILE.write_text(json.dumps(self._token), encoding="utf-8")
            return self._token["access_token"]

    def _discard_token(self, rejected: str) -> None:
        """서버가 거부한 토큰을 버린다. 다른 스레드가 이미 새 토큰을 받았으면 그대로 둔다."""
        with self._token_lock:
            if self._token and self._token["access_token"] == rejected:
                self._token = None
            saved = self._load_saved_token()
            if saved and saved.get("access_token") == rejected:
                TOKEN_FILE.unlink(missing_ok=True)

    def _issue_token(self, retries: int = 3) -> dict:
        for attempt in range(retries):
            resp = self._session.post(f"{self.base}/oauth2/tokenP", timeout=10, json={
                "grant_type": "client_credentials", "appkey": self.app_key, "appsecret": self.app_secret})
            try:
                data = resp.json()
            except ValueError:
                raise KisError(f"토큰 발급 실패: HTTP {resp.status_code}")
            if "access_token" in data:
                return {"access_token": data["access_token"], "expires_at": self._expiry(data),
                        "env": self.env, "key_tail": self.app_key[-6:]}
            code = data.get("error_code") or data.get("msg_cd")
            if code == TOKEN_ISSUE_LIMITED and attempt < retries - 1:
                print("    [안내] 한국투자증권 토큰 발급은 1분에 1번만 가능해 61초 후 다시 시도합니다.", flush=True)
                time.sleep(61)
                continue
            raise KisError(f"토큰 발급 실패: {code} {data.get('error_description') or data.get('msg1') or ''}".strip())
        raise KisError("토큰 발급 재시도 횟수 초과")

    @staticmethod
    def _expiry(data: dict) -> str:
        """만료 시각(한국 시간). KIS가 준 'access_token_token_expired'가 있으면 그 값을 쓴다."""
        text = data.get("access_token_token_expired")
        if text:
            try:
                return dt.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST).isoformat()
            except ValueError:
                pass
        expires = dt.datetime.now(KST) + dt.timedelta(seconds=int(data.get("expires_in", 86400)))
        return expires.isoformat(timespec="seconds")

    # ── 호출 ──────────────────────────────────────────────────

    def _throttle(self) -> None:
        with self._rate_lock:
            wait = self._last_call + 1 / CALLS_PER_SEC[self.env] - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()

    def get(self, path: str, tr_id: str, params: dict, retries: int = 3) -> dict:
        for attempt in range(retries):
            token = self.access_token()
            self._throttle()
            headers = {
                "content-type": "application/json; charset=utf-8",
                "authorization": f"Bearer {token}",
                "appkey": self.app_key, "appsecret": self.app_secret,
                "tr_id": tr_id, "custtype": "P",
            }
            resp = self._session.get(f"{self.base}{path}", headers=headers, params=params, timeout=10)
            try:
                data = resp.json()
            except ValueError:
                raise KisError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            if data.get("rt_cd") == "0":
                return data
            code = data.get("msg_cd") or data.get("error_code") or ""
            if attempt < retries - 1:
                if code == RATE_LIMITED:            # 초당 거래건수 초과 → 잠시 후 재시도
                    time.sleep(1.0)
                    continue
                if code in TOKEN_REJECTED:          # 토큰 만료·무효 → 버리고 새 토큰으로 재시도
                    self._discard_token(token)
                    continue
            raise KisError(f"{code} {(data.get('msg1') or data.get('error_description') or '').strip()}")
        raise KisError("재시도 횟수 초과")

    # ── 시세 ──────────────────────────────────────────────────

    def quote(self, code: str) -> dict:
        """주식현재가 시세: 현재가·시고저·누적 거래량/대금·등락률·상한가 여부."""
        out = self.get("/uapi/domestic-stock/v1/quotations/inquire-price", "FHKST01010100",
                       {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code})["output"]
        return {
            "code": code,
            "price": _num(out.get("stck_prpr")),
            "open": _num(out.get("stck_oprc")),
            "high": _num(out.get("stck_hgpr")),
            "low": _num(out.get("stck_lwpr")),
            "volume": _num(out.get("acml_vol")),
            "value": _num(out.get("acml_tr_pbmn")),
            "change": _num(out.get("prdy_ctrt")) / 100,
            "limit_up": out.get("prdy_vrss_sign") == "1",
            "marcap": _num(out.get("hts_avls")) * 1e8,           # 억 원 단위
        }

    def volume_rank(self, sort: str = "value") -> list[dict]:
        """코스피+코스닥 거래량 순위 상위 30종목 (ETF·우선주·관리종목 등 제외).

        sort: value(거래대금)·value_turnover(거래대금 회전율)·turnover(거래량 회전율)·
              volume(거래량)·volume_increase(거래 증가율).
        시장별 코드(0001 등)는 2026-11 확인 시 빈 결과라 전체(0000)만 쓴다.
        """
        data = self.get("/uapi/domestic-stock/v1/quotations/volume-rank", "FHPST01710000", {
            "FID_COND_MRKT_DIV_CODE": "J", "FID_COND_SCR_DIV_CODE": "20171",
            "FID_INPUT_ISCD": "0000", "FID_DIV_CLS_CODE": "0",
            "FID_BLNG_CLS_CODE": RANK_SORTS[sort], "FID_TRGT_CLS_CODE": "111111111",
            "FID_TRGT_EXLS_CLS_CODE": RANK_EXCLUDE, "FID_INPUT_PRICE_1": "", "FID_INPUT_PRICE_2": "",
            "FID_VOL_CNT": "", "FID_INPUT_DATE_1": "",
        })
        return [{
            "code": r["mksc_shrn_iscd"],
            "name": r["hts_kor_isnm"],
            "price": _num(r.get("stck_prpr")),
            "change": _num(r.get("prdy_ctrt")) / 100,
            "volume": _num(r.get("acml_vol")),
            "value": _num(r.get("acml_tr_pbmn")),
            "shares": _num(r.get("lstn_stcn")),
            "vol_increase": _num(r.get("vol_inrt")),
        } for r in data.get("output", [])]
