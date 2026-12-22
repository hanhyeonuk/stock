"""sentiment: 키워드 매칭(긴 키워드 우선·겹침 없음), 뉴스 점수 상한·관련성·최신성, 공시 제목 정규화."""
from __future__ import annotations

import datetime as dt

import pytest

from krstock import config, sentiment

from synth import KST, article, disclosure

NOW = dt.datetime(2026, 12, 8, 15, 0, tzinfo=KST)
NAME = "테스트전자"


def _news(*items, name: str = NAME) -> dict:
    return sentiment.analyze_news(list(items), NOW, config.NEWS_DAYS, name)


def _lex_sum(*words) -> float:
    return float(sum(config.NEWS_LEXICON[w] for w in words))


# ── match_terms ───────────────────────────────────────────────

def test_match_terms_prefers_longer_keyword_containing_shorter():
    terms = sentiment._prepare({"매수": 1, "순매수": 5}, str.lower)     # 짧은 키워드가 사전에 먼저 있어도
    assert sentiment.match_terms("외국인 순매수 지속", terms) == [("순매수", 5)]


def test_match_terms_counts_partially_overlapping_span_once():
    terms = sentiment._prepare({"가나": 1, "나다": 2}, str.lower)
    assert len(sentiment.match_terms("가나다", terms)) == 1


def test_match_terms_counts_each_non_overlapping_occurrence():
    terms = sentiment._prepare({"수주": 3}, str.lower)
    assert sentiment.match_terms("수주 이어 또 수주", terms) == [("수주", 3), ("수주", 3)]


def test_match_terms_news_lexicon_does_not_double_count_nested_keyword():
    hits = sentiment.match_terms("외국인 순매수 지속", sentiment._NEWS_TERMS)
    assert hits == [("순매수", config.NEWS_LEXICON["순매수"])]


def test_prepared_terms_are_sorted_longest_first():
    lengths = [len(needle) for needle, _, _ in sentiment._NEWS_TERMS]
    assert lengths == sorted(lengths, reverse=True)


# ── analyze_news: 기사 점수 상한 ────────────────────────────────

def test_analyze_news_caps_positive_article_score():
    words = ("수주", "공급계약", "흑자전환")
    assert _lex_sum(*words) > config.NEWS_ARTICLE_SCORE_CAP, "전제: 상한을 넘는 제목"
    res = _news(article(f"{NAME} " + " ".join(words), NOW - dt.timedelta(hours=1)))
    assert res["items"][0]["score"] == config.NEWS_ARTICLE_SCORE_CAP


def test_analyze_news_caps_negative_article_score():
    words = ("유상증자", "횡령", "배임")
    assert _lex_sum(*words) < -config.NEWS_ARTICLE_SCORE_CAP, "전제: 하한을 넘는 제목"
    res = _news(article(f"{NAME} " + " ".join(words), NOW - dt.timedelta(hours=1)))
    assert res["items"][0]["score"] == -config.NEWS_ARTICLE_SCORE_CAP


def test_analyze_news_keeps_article_score_below_cap():
    assert abs(_lex_sum("수주")) < config.NEWS_ARTICLE_SCORE_CAP, "전제: 상한 미만인 제목"
    res = _news(article(f"{NAME} 수주", NOW - dt.timedelta(hours=1)))
    assert res["items"][0]["score"] == _lex_sum("수주")


def test_analyze_news_weights_body_keywords():
    res = _news(article(f"{NAME} 수주", NOW - dt.timedelta(hours=1), body="실적 개선"))
    expected = _lex_sum("수주") + config.NEWS_BODY_WEIGHT * _lex_sum("실적 개선")
    assert res["items"][0]["score"] == pytest.approx(min(expected, config.NEWS_ARTICLE_SCORE_CAP))


def test_analyze_news_caps_before_applying_unnamed_relevance():
    words = ("수주", "공급계약", "흑자전환")
    res = _news(article("업종 " + " ".join(words), NOW - dt.timedelta(hours=1)))
    assert res["items"][0]["score"] == pytest.approx(config.NEWS_ARTICLE_SCORE_CAP * config.NEWS_UNNAMED_RELEVANCE)


# ── analyze_news: 종목명 관련성 ────────────────────────────────

def test_analyze_news_unnamed_article_scaled_by_unnamed_relevance():
    res = _news(article("코스피 상승 마감", NOW - dt.timedelta(hours=1)))
    assert res["items"][0]["score"] == pytest.approx(_lex_sum("상승") * config.NEWS_UNNAMED_RELEVANCE)


def test_analyze_news_unnamed_article_is_not_relevant():
    res = _news(article("코스피 상승 마감", NOW - dt.timedelta(hours=1)))
    assert res["items"][0]["relevant"] is False


def test_analyze_news_unnamed_article_stays_not_relevant_when_relevance_is_one(monkeypatch):
    monkeypatch.setattr(config, "NEWS_UNNAMED_RELEVANCE", 1.0)
    res = _news(article("코스피 상승 마감", NOW - dt.timedelta(hours=1)))
    assert res["items"][0]["relevant"] is False


def test_analyze_news_named_article_is_relevant():
    res = _news(article(f"{NAME} 상승", NOW - dt.timedelta(hours=1)))
    assert res["items"][0]["relevant"] is True


def test_analyze_news_name_match_ignores_spaces_and_corp_marker():
    res = _news(article("테스트전자, 상승", NOW - dt.timedelta(hours=1)), name="(주)테스트 전자")
    assert res["items"][0]["relevant"] is True


# ── analyze_news: 기간과 최신성 ────────────────────────────────

def test_analyze_news_excludes_article_after_now():
    res = _news(article(f"{NAME} 수주", NOW + dt.timedelta(minutes=1)))
    assert res["count"] == 0 and res["raw"] == 0.0


def test_analyze_news_includes_article_exactly_at_window_start():
    res = _news(article(f"{NAME} 수주", NOW - dt.timedelta(days=config.NEWS_DAYS)))
    assert res["count"] == 1


def test_analyze_news_excludes_article_before_window_start():
    res = _news(article(f"{NAME} 수주", NOW - dt.timedelta(days=config.NEWS_DAYS, seconds=1)))
    assert res["count"] == 0


def test_analyze_news_raw_applies_recency_weight():
    age = dt.timedelta(hours=config.NEWS_RECENT_HOURS)
    res = _news(article(f"{NAME} 수주", NOW - age))
    assert res["raw"] == pytest.approx(_lex_sum("수주") * sentiment.recency_weight(age))


ONE_SEC = dt.timedelta(seconds=1)


@pytest.mark.parametrize("age, expected", [
    (dt.timedelta(hours=config.NEWS_FRESH_HOURS) - ONE_SEC, 1.0),
    (dt.timedelta(hours=config.NEWS_FRESH_HOURS), 1.0),
    (dt.timedelta(hours=config.NEWS_FRESH_HOURS) + ONE_SEC, config.NEWS_RECENT_WEIGHT),
    (dt.timedelta(hours=config.NEWS_RECENT_HOURS) - ONE_SEC, config.NEWS_RECENT_WEIGHT),
    (dt.timedelta(hours=config.NEWS_RECENT_HOURS), config.NEWS_RECENT_WEIGHT),
    (dt.timedelta(hours=config.NEWS_RECENT_HOURS) + ONE_SEC, config.NEWS_OLD_WEIGHT),
], ids=["fresh-1s", "fresh", "fresh+1s", "recent-1s", "recent", "recent+1s"])
def test_recency_weight_boundaries(age, expected):
    assert sentiment.recency_weight(age) == expected


# ── analyze_disclosures ───────────────────────────────────────

SUPPLY = config.DISCLOSURE_LEXICON["단일판매공급계약체결"]


@pytest.mark.parametrize("title", [
    "단일판매·공급계약체결",
    "단일판매ㆍ공급계약체결",
    "단일판매ᆞ공급계약체결",
    "단일판매‧공급계약체결",
    "단일판매•공급계약체결",
    "단일판매・공급계약체결",
    "단일판매 공급계약 체결",
    "단일판매\t공급계약체결",
    "[기재정정]단일판매ㆍ공급계약체결",
], ids=["middot", "hangul_araea_compat", "hangul_araea", "hyphenation_point", "bullet", "katakana_middot",
        "spaces", "tab", "correction_prefix"])
def test_analyze_disclosures_normalizes_spaces_and_middle_dots(title):
    res = sentiment.analyze_disclosures([disclosure(title, NOW)], NOW, config.DISCLOSURE_DAYS)
    assert res["items"][0]["score"] == SUPPLY


def test_analyze_disclosures_sums_item_scores_into_raw():
    items = [disclosure("자기주식취득결정", NOW), disclosure("유상증자결정", NOW - dt.timedelta(days=1))]
    res = sentiment.analyze_disclosures(items, NOW, config.DISCLOSURE_DAYS)
    expected = config.DISCLOSURE_LEXICON["자기주식취득결정"] + config.DISCLOSURE_LEXICON["유상증자결정"]
    assert res["raw"] == expected


def test_analyze_disclosures_excludes_items_older_than_window():
    old = disclosure("유상증자결정", NOW - dt.timedelta(days=config.DISCLOSURE_DAYS, seconds=1))
    res = sentiment.analyze_disclosures([old], NOW, config.DISCLOSURE_DAYS)
    assert res["items"] == [] and res["raw"] == 0.0
