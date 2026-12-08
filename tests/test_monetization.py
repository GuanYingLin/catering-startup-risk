"""monetization.py 與網頁底部 CTA 區塊的測試。

執行：python -m pytest
"""
import copy
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import monetization  # noqa: E402
from engine import EXAMPLE_STORE, VERDICTS, Plan, evaluate  # noqa: E402


@pytest.fixture
def example() -> Plan:
    return Plan(**EXAMPLE_STORE)


@pytest.fixture
def config() -> dict:
    """正式設定檔，但每個項目填上測試連結（含 {source}）。"""
    cfg = copy.deepcopy(monetization.load_config())
    for key, offer in cfg["offers"].items():
        offer["url"] = f"https://example.test/{key}?src={{source}}"
    return cfg


@pytest.fixture
def blank_config() -> dict:
    """正式設定檔，但所有連結清空（模擬表單尚未建立）。"""
    cfg = copy.deepcopy(monetization.load_config())
    for offer in cfg["offers"].values():
        offer["url"] = ""
    return cfg


def verdict_plans(example: Plan) -> dict:
    """作者門市改一個欄位，得到四種結論。"""
    return {
        "可行": example,
        "可行，但獲利偏低": replace(example, food_rate=example.food_rate + 0.06),
        "不建議": replace(example, contract_years=1),
        "不可行": replace(example, rent=example.rent + 200_000),
    }


def test_config_covers_every_verdict():
    cfg = monetization.load_config()
    assert set(cfg["by_verdict"]) == set(VERDICTS)
    assert set(cfg["verdict_codes"]) == set(VERDICTS)
    for rule in cfg["by_verdict"].values():
        for slot in ("primary", "secondary"):
            assert rule[slot] in cfg["offers"]


def test_verdict_plans_are_what_tests_assume(example):
    for verdict, plan in verdict_plans(example).items():
        assert evaluate(plan).verdict == verdict


def test_no_cta_while_urls_are_empty(example, blank_config):
    """表單連結還沒設定時，網頁上不出現任何 CTA。"""
    for plan in verdict_plans(example).values():
        assert monetization.build_cta(evaluate(plan), blank_config) is None


def test_only_two_exits():
    """網頁底部只有兩個出口：30 項清單、健檢申請；不再有旗艦預購。"""
    cfg = monetization.load_config()
    assert set(cfg["offers"]) == {"lead_checklist", "b0_consult"}
    assert "uVZ3zguv5G9VPLE98" not in json.dumps(cfg, ensure_ascii=False)
    assert "預購" not in json.dumps(cfg, ensure_ascii=False)


def test_live_config_urls_are_https():
    for offer in monetization.load_config()["offers"].values():
        assert offer["url"].startswith("https://")


def test_preview_shows_offers_without_urls(example, blank_config):
    cta = monetization.build_cta(evaluate(example), blank_config, preview=True)
    assert cta.primary.key == "lead_checklist" and cta.primary.url == ""


@pytest.mark.parametrize("verdict, primary, secondary", [
    ("不可行", "b0_consult", "lead_checklist"),
    ("不建議", "b0_consult", "lead_checklist"),
    ("可行，但獲利偏低", "b0_consult", "lead_checklist"),
    ("可行", "lead_checklist", "b0_consult"),
])
def test_offers_follow_verdict(example, config, verdict, primary, secondary):
    cta = monetization.build_cta(evaluate(verdict_plans(example)[verdict]), config)
    assert (cta.primary.key, cta.secondary.key) == (primary, secondary)


def test_url_carries_only_verdict_code(example, config):
    cta = monetization.build_cta(evaluate(verdict_plans(example)["不建議"]), config)
    assert cta.primary.url == "https://example.test/b0_consult?src=catering_not_advised"


def test_messages_use_numbers_from_engine(example, config):
    plans = verdict_plans(example)
    msg = {v: monetization.build_cta(evaluate(p), config).message for v, p in plans.items()}
    # 不可行：營業淨利帶入，與網頁同格式
    assert f"每月 {monetization.fmt_money(evaluate(plans['不可行']).cash_profit)} 元" in msg["不可行"]
    # 不建議：含養店期 20.1 個月，租約 12 個月
    assert "含養店期要 20.1 個月才回本，超過租約 12 個月" in msg["不建議"]
    # 獲利偏低：作者門市營業額 409,606 元，1 個百分點 = 4,096 元／月、49,153 元／年
    assert "營業淨利率（折舊前）10.3%" in msg["可行，但獲利偏低"]
    assert "每月營業淨利多 4,096 元，一年約 49,153 元" in msg["可行，但獲利偏低"]
    # 文案不得出現保證用語
    for text in msg.values():
        assert "保證" not in text and "一定" not in text


def test_one_point_of_food_cost_equals_one_percent_of_revenue(example):
    """文案「食材成本率每降 1 個百分點，營業淨利多營業額的 1%」要和 engine 一致。"""
    base = evaluate(example)
    lower = evaluate(replace(example, food_rate=example.food_rate - 0.01))
    assert lower.cash_profit - base.cash_profit == pytest.approx(base.revenue * 0.01)


def test_payback_clause_when_never_paid_back(example, config):
    r = evaluate(replace(example, contract_years=1))
    r = replace(r, payback_months=float("inf"))
    assert "含養店期在租約 12 個月內無法回本" in monetization.build_cta(r, config).message


# ---------------------------------------------------------------------------
# 網頁（AppTest）
# ---------------------------------------------------------------------------
def _run_app(monkeypatch, preview: bool):
    from streamlit.testing.v1 import AppTest
    monkeypatch.chdir(ROOT)
    if preview:
        monkeypatch.setenv("MONETIZATION_PREVIEW", "1")
    else:
        monkeypatch.delenv("MONETIZATION_PREVIEW", raising=False)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.run()
    at.selectbox(key="case").set_value(next(iter(__import__("engine").CASES))).run()
    return at


def _texts(at) -> str:
    return "\n".join(e.value for e in [*at.markdown, *at.caption, *at.subheader])


def test_app_shows_cta_with_live_links(monkeypatch):
    """作者門市為「可行」：主推 30 項清單，次推健檢申請，用正式連結。"""
    at = _run_app(monkeypatch, preview=False)
    assert not at.exception
    text = _texts(at)
    assert "下一步：作者提供的資源" in text and "【作者自有服務】" in text
    assert "連結待設定" not in text
    cfg = monetization.load_config()["offers"]
    buttons = {b.proto.label: b.proto.url for b in at.get("link_button")}
    assert buttons == {cfg["lead_checklist"]["title"]: cfg["lead_checklist"]["url"],
                       cfg["b0_consult"]["title"]: cfg["b0_consult"]["url"],
                       "意見回饋與功能許願": "https://forms.gle/6ZztwHHDLfdjYsfz5"}
