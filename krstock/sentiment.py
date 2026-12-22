"""키워드 사전 기반 뉴스·공시 호재/악재 판별."""
from __future__ import annotations

import datetime as dt
import re

from . import config

# 공백과 가운뎃점류(·, ㆍ, ‧, •, ・) 제거: '단일판매ㆍ공급계약체결' → '단일판매공급계약체결'
_DISCLOSURE_STRIP = re.compile(r"[\s·ㆍᆞ‧•・]")


def _normalize_disclosure(text: str) -> str:
    return _DISCLOSURE_STRIP.sub("", text)


def _prepare(lexicon: dict, normalize) -> list[tuple[str, str, int]]:
    """(정규화 키워드, 원래 키워드, 점수)를 긴 키워드부터 정렬."""
    items = [(normalize(k), k, v) for k, v in lexicon.items()]
    return sorted(items, key=lambda x: len(x[0]), reverse=True)


_NEWS_TERMS = _prepare(config.NEWS_LEXICON, str.lower)
_DISCLOSURE_TERMS = _prepare(config.DISCLOSURE_LEXICON, _normalize_disclosure)


def match_terms(text: str, terms: list[tuple[str, str, int]]) -> list[tuple[str, int]]:
    """겹치지 않게 키워드를 찾는다. '순매수'가 잡히면 그 안의 '매수'는 다시 세지 않는다."""
    taken = [False] * len(text)
    hits = []
    for needle, label, score in terms:
        start = text.find(needle)
        while start != -1:
            end = start + len(needle)
            if not any(taken[start:end]):
                for i in range(start, end):
                    taken[i] = True
                hits.append((label, score))
            start = text.find(needle, end)
    return hits


def recency_weight(age: dt.timedelta) -> float:
    hours = age.total_seconds() / 3600
    if hours <= config.NEWS_FRESH_HOURS:
        return 1.0
    if hours <= config.NEWS_RECENT_HOURS:
        return config.NEWS_RECENT_WEIGHT
    return config.NEWS_OLD_WEIGHT


def analyze_news(news: list[dict], now: dt.datetime, days: int, stock_name: str) -> dict:
    """최근 뉴스의 호재/악재 점수.

    기사당 점수는 ±NEWS_ARTICLE_SCORE_CAP으로 제한해 한 기사가 독주하지 않게 하고, 제목에 종목명이 없는
    시황·테마 기사('코스피 하락 마감' 등)는 NEWS_UNNAMED_RELEVANCE배만 반영한다.
    """
    cutoff = now - dt.timedelta(days=days)
    name = stock_name.replace("(주)", "").replace(" ", "").lower()
    raw = 0.0
    scored = []
    for item in news:
        if not cutoff <= item["datetime"] <= now:
            continue
        title = item["title"].lower()
        title_hits = match_terms(title, _NEWS_TERMS)
        body_hits = match_terms(item["body"].lower(), _NEWS_TERMS)
        score = sum(s for _, s in title_hits) + config.NEWS_BODY_WEIGHT * sum(s for _, s in body_hits)
        named = name in title.replace(" ", "")
        relevance = 1.0 if named else config.NEWS_UNNAMED_RELEVANCE
        score = max(-config.NEWS_ARTICLE_SCORE_CAP, min(config.NEWS_ARTICLE_SCORE_CAP, score)) * relevance
        raw += score * recency_weight(now - item["datetime"])
        scored.append({**item, "score": score, "relevant": named,
                       "keywords": [k for k, _ in title_hits]})
    return {"raw": raw, "count": len(scored), "items": scored}


def analyze_disclosures(disclosures: list[dict], now: dt.datetime, days: int) -> dict:
    cutoff = now - dt.timedelta(days=days)
    raw = 0.0
    scored = []
    for item in disclosures:
        if item["datetime"] < cutoff:
            continue
        hits = match_terms(_normalize_disclosure(item["title"]), _DISCLOSURE_TERMS)
        score = sum(s for _, s in hits)
        raw += score
        scored.append({**item, "score": score})
    return {"raw": raw, "items": scored}
