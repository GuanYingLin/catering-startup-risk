"""engine.py 的測試：作者門市驗收數字、結論規則、三句重點、極端輸入。

執行：python -m pytest
"""
import math
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import (CAPITAL_CHOICES, CASES, EXAMPLE_STORE, NO_CAPITAL_TEXT,  # noqa: E402
                    OWNER_ROLES, VERDICTS, Plan, calculation_details, default_ramp, evaluate,
                    fmt_money, fmt_months, open_vs_not)


@pytest.fixture
def example() -> Plan:
    return Plan(**EXAMPLE_STORE)


@pytest.fixture
def unpaid_owner(example) -> Plan:
    """作者門市改為老闆不領薪水、正職 45,000 與 40,000 兩人（營業淨利 69,132、經濟淨利 13,632）。"""
    return replace(example, owner_role=OWNER_ROLES[0], owner_salary=0, ft_salaries=[45_000, 40_000])


# ---------------------------------------------------------------------------
# 作者門市驗收數字（改程式後這些數字不應改變）
# ---------------------------------------------------------------------------

def test_example_acceptance_numbers(example):
    r = evaluate(example)
    assert round(r.cm_rate, 4) == 0.6027
    assert fmt_money(r.labor_cost) == "130,400"
    assert fmt_money(r.cash_profit) == "66,732"
    assert round(r.cash_margin, 3) == 0.163
    assert fmt_money(r.breakeven_revenue) == "298,875"
    assert round(r.margin_of_safety, 3) == 0.270
    assert r.payback_months == 20.1
    assert r.stable_payback_months == 13.5
    assert fmt_money(r.splh) == "890"
    assert fmt_money(r.splh_breakeven) == "649"
    assert fmt_money(r.splh_healthy) == "797"
    assert fmt_money(r.splh_strained) == "1,259"
    assert r.splh_zone == "健康"
    assert fmt_money(r.opportunity_cost) == "55,500"  # 老闆去上班月薪 48,000 + 資金放 ETF 7,500
    assert fmt_money(r.owner_take) == "111,732"  # 營業淨利 66,732 + 老闆月薪 45,000
    assert fmt_money(r.economic_profit) == "56,232"
    assert fmt_money(r.owner_hourly) == "635" and fmt_money(r.alt_hourly) == "273"
    assert r.verdict == "可行"
    assert r.verdict_sentence == "可行：三項檢查全部通過"
    assert r.missing_inputs == []
    assert r.owner_unpaid_caution == "" and r.splh_caution == ""  # 老闆領月薪：不提醒
    assert all(c.passed for c in r.legal_checks)


def test_example_is_registered_as_case():
    assert EXAMPLE_STORE in CASES.values()


def test_example_highlights(example):
    s1, s2, s3 = evaluate(example).highlights
    assert s1.startswith("穩定期營業淨利（折舊前）每月 66,732 元")
    assert "20.1 個月回本" in s1 and "比 36 個月租約提早 15.9 個月" in s1
    assert "890 元" in s2 and "「健康」區間（797–1,259 元）" in s2
    assert "人事成本率高出產業平均最多" in s3 and "食材成本率（含包材）部分抵銷" in s3


# ---------------------------------------------------------------------------
# 結論規則：四種結論
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("changes, verdict", [
    ({}, "可行"),
    ({"rent": 200_000}, "不可行"),
    ({"contract_years": 1}, "不建議"),
    ({"food_rate": 0.43, "rent": 45_000, "contract_years": 5}, "可行，但獲利偏低"),
])
def test_verdicts(example, changes, verdict):
    r = evaluate(replace(example, **changes))
    assert r.verdict == verdict
    assert r.verdict_sentence.startswith(verdict)


def test_payback_equal_to_contract_passes(example):
    """第 2 項標準為「不超過租約」：回本月數等於租約月數仍算通過。"""
    r = evaluate(replace(example, contract_years=20.1 / 12))
    assert r.criteria[1].status == "通過"


def test_contract_missing_skips_second_check(example):
    r = evaluate(replace(example, contract_years=0))
    assert r.criteria[1].status == "略過"
    assert r.verdict == "可行"
    assert "租約未填" in r.highlights[0]
    assert r.missing_inputs == ["租約年限"]  # 結論仍為可行，但提醒可能尚未填寫


def test_verdict_names_come_from_constant():
    assert set(VERDICTS) == {"不可行", "不建議", "可行，但獲利偏低", "可行"}


# ---------------------------------------------------------------------------
# 三句重點的其他分支
# ---------------------------------------------------------------------------

def test_highlight_payback_exceeds_contract(example):
    s1 = evaluate(replace(example, contract_years=1)).highlights[0]
    assert "超過 12 個月租約 8.1 個月" in s1


def test_highlight_partial_offset_and_low_profit_zone(example):
    r = evaluate(replace(example, food_rate=0.43, rent=45_000))
    assert "「獲利偏低」區間" in r.highlights[1]
    assert "部分抵銷" in r.highlights[2]


def test_highlight_no_offset(example):
    r = evaluate(replace(example, food_rate=0.48, rent=60_000))
    assert "沒有其他項目低於平均可以抵銷" in r.highlights[2]


def test_highlight_all_costs_below_average(example):
    r = evaluate(replace(example, ft_salaries=[40_000], pt_staff=[], rent=15_000))
    assert r.highlights[2].startswith("三項成本率都不高於產業平均")


def test_highlight_strained_zone(unpaid_owner):
    r = evaluate(replace(unpaid_owner, ft_salaries=[40_000], pt_staff=[(200, 40 * 12 / 52)]))
    assert r.splh_zone == "人力吃緊"
    assert "「人力吃緊」區間" in r.highlights[1]


# ---------------------------------------------------------------------------
# 養店期
# ---------------------------------------------------------------------------

def test_no_ramp_equals_stable_payback(example):
    r = evaluate(replace(example, ramp=[]))
    assert r.payback_months == r.stable_payback_months == 13.5


def test_default_ramp_extends_last_month():
    assert default_ramp(8) == [0.6, 0.6, 0.7, 0.7, 0.8, 0.8, 0.8, 0.8]
    assert default_ramp(0) == []


# ---------------------------------------------------------------------------
# 極端輸入
# ---------------------------------------------------------------------------

def test_all_zero_does_not_crash():
    r = evaluate(Plan())
    assert r.revenue == 0
    assert r.verdict == "不可行"


def test_missing_inputs_flagged():
    p = replace(Plan(), weekday_ticket=100, weekday_customers=100, weekday_days=20)
    assert evaluate(p).missing_inputs == ["食材成本率", "人事（員工薪資）", "月租金",
                                          "啟動資金", "租約年限"]


def test_negative_contribution_margin(example):
    r = evaluate(replace(example, food_rate=1.0))
    assert r.verdict == "不可行"
    assert math.isinf(r.breakeven_revenue)
    assert "賣越多虧越多" in r.highlights[1]
    assert "—" not in r.highlights[1]


def test_no_capital(example):
    r = evaluate(replace(example, capital=0))
    assert r.payback_text == r.stable_payback_text == NO_CAPITAL_TEXT
    assert NO_CAPITAL_TEXT in r.highlights[0]
    assert r.criteria[1].actual == NO_CAPITAL_TEXT
    assert "0.0 個月" not in " ".join(r.highlights)
    assert r.missing_inputs == ["啟動資金"]


def test_zero_hours(unpaid_owner):
    r = evaluate(replace(unpaid_owner, ft_salaries=[], pt_staff=[], owner_weekly_hours=0))
    assert r.splh_zone == "—"
    assert r.highlights[1] == "總工時為 0，無法計算 SPLH。"


@pytest.mark.parametrize("changes", [
    {"rent": -1}, {"weekday_ticket": -146}, {"ft_salaries": [-1]}, {"ramp": [-0.1]},
    {"pt_staff": [(200, -1)]}, {"owner_weekly_hours": -1},
])
def test_negative_inputs_rejected(example, changes):
    with pytest.raises(ValueError, match="不可為負數"):
        evaluate(replace(example, **changes))


def test_very_large_numbers(example):
    r = evaluate(replace(example, weekday_ticket=1e12, capital=1e15))
    assert math.isfinite(r.cash_profit)


# ---------------------------------------------------------------------------
# 顯示格式
# ---------------------------------------------------------------------------

def test_formatting():
    assert fmt_money(-0.4) == "0"
    assert fmt_money(float("nan")) == "—"
    assert fmt_months(float("inf")) == "無法回本"
    assert fmt_months(18.94) == "18.9 個月"


# ---------------------------------------------------------------------------
# 計算明細
# ---------------------------------------------------------------------------

def test_calculation_details(example):
    r = evaluate(example)
    d = dict(calculation_details(example, r))
    assert list(d) == ["營業額", "變動成本", "人事", "固定成本", "機會成本", "SPLH 四個門檻"]
    assert "平日：146 元 × 104 人 × 14 天 = 212,576 元" in d["營業額"]
    assert "假日：190 元 × 122 人 × 8.5 天 = 197,030 元" in d["營業額"]
    assert "食材：409,606 元 × 35.75% = 146,434 元" in d["變動成本"]
    assert "老闆：45,000 元 × 1.20 = 54,000 元" in d["人事"]
    assert "正職 1：42,000 元 × 1.20 = 50,400 元" in d["人事"]
    assert "兼職 1：時薪 200 元 × 每週 17 小時 × 4.33 週 × 1.20 = 17,680 元" in d["人事"]
    assert "兼職 2：時薪 200 元 × 每週 8 小時 × 4.33 週 × 1.20 = 8,320 元" in d["人事"]
    assert "合計：180,117 元" in d["固定成本"]
    assert any(line.endswith("= 66,732 元") for line in d["固定成本"])
    assert "老闆去上班的月薪：48,000 元" in d["機會成本"]
    assert ("資金報酬（不開店改放 ETF 或定存）：啟動資金 900,000 元 × 年報酬率 10% ÷ 12 = "
            "7,500 元") in d["機會成本"]
    assert "老闆領的薪水（加回）：45,000 元（只加回月薪，不含法定負擔）" in d["機會成本"]
    assert ("合計：55,500 元；經濟淨利 ＝ 營業淨利 66,732 元 ＋ 老闆月薪 45,000 元 − 機會成本 "
            "55,500 元 = 56,232 元") in d["機會成本"]
    splh = " ".join(d["SPLH 四個門檻"])
    for value in ("= 890 元", "= 649 元", "= 797 元", "= 851 元", "= 1,259 元"):
        assert value in splh


def test_calculation_details_zero_hours(unpaid_owner):
    p = replace(unpaid_owner, ft_salaries=[], pt_staff=[])
    d = dict(calculation_details(p, evaluate(p)))
    assert "沒有員工" in d["人事"]
    assert "總工時為 0，無法計算 SPLH。" in d["SPLH 四個門檻"]


# ---------------------------------------------------------------------------
# 兼職逐人輸入
# ---------------------------------------------------------------------------

def test_part_timers_weekly_hours_match_old_monthly_total(unpaid_owner):
    """作者門市兼職 17 + 8 小時／週，等於原本每月 25 × 52 ÷ 12 小時。"""
    r = evaluate(unpaid_owner)
    assert math.isclose(r.total_hours, 2 * 176 + 25 * 52 / 12)
    assert fmt_money(r.labor_cost) == "128,000"


def test_part_timer_low_wage_flagged_per_person(example):
    r = evaluate(replace(example, pt_staff=[(200, 17), (180, 8)]))
    check = next(c for c in r.legal_checks if c.name == "兼職時薪不低於基本時薪")
    assert not check.passed and "兼職 2 時薪 180 元，低於 2026 年基本時薪 196 元" in check.detail


# ---------------------------------------------------------------------------
# 老闆身分：領月薪時，經濟淨利加回月薪（不含法定負擔）
# ---------------------------------------------------------------------------

def test_owner_paid_adds_salary_back(unpaid_owner):
    """把正職 1（45,000）改成老闆領月薪：人事、營業淨利不變，經濟淨利加回 45,000。"""
    p = replace(unpaid_owner, ft_salaries=[40_000], owner_role=OWNER_ROLES[1], owner_salary=45_000)
    r = evaluate(p)
    base = evaluate(unpaid_owner)
    assert fmt_money(r.labor_cost) == fmt_money(base.labor_cost)
    assert fmt_money(r.cash_profit) == "69,132"
    assert math.isclose(r.total_hours, base.total_hours)  # 老闆以 176 小時計，不重複
    assert fmt_money(r.owner_take) == "114,132"
    assert fmt_money(r.economic_profit) == "58,632"
    assert r.verdict == base.verdict and r.payback_months == base.payback_months
    assert all(c.passed for c in r.legal_checks)


def test_owner_salary_below_minimum_wage_not_flagged(example):
    p = replace(example, owner_role=OWNER_ROLES[1], owner_salary=20_000)
    assert all(c.passed for c in evaluate(p).legal_checks)


def test_owner_unpaid_salary_ignored_and_hours_counted(unpaid_owner):
    p = replace(unpaid_owner, owner_salary=99_999, owner_weekly_hours=40)
    r = evaluate(p)
    assert fmt_money(r.economic_profit) == "13,632"
    assert math.isclose(r.owner_monthly_hours, 40 * 52 / 12)
    assert math.isclose(r.total_hours, evaluate(unpaid_owner).total_hours + 40 * 52 / 12)


def test_owner_hourly_comparison(unpaid_owner):
    r = evaluate(replace(unpaid_owner, owner_weekly_hours=40))
    assert fmt_money(r.owner_hourly) == fmt_money(r.cash_profit / (40 * 52 / 12))
    assert fmt_money(r.alt_hourly) == fmt_money(48_000 / 176)
    assert math.isnan(evaluate(unpaid_owner).owner_hourly)  # 工時 0：不計算
    # 老闆不領薪水且有工時：提醒營業淨利率偏高與 SPLH 門檻僅供參考，結論不變
    assert "無償勞動" in r.owner_unpaid_caution
    assert "每月約 40,768 元" in r.owner_unpaid_caution  # 173.3 小時 × 196 元 × 1.20
    assert "營業淨利率會降為 6.9%" in r.owner_unpaid_caution
    assert "人力吃緊上限" in r.splh_caution
    assert r.verdict == evaluate(unpaid_owner).verdict
    zero_hours = evaluate(unpaid_owner)  # 工時 0：提醒填寫工時，不估算
    assert "請在「C 人力」填寫老闆每週在店工時" in zero_hours.owner_unpaid_caution
    assert zero_hours.splh_caution == ""


def test_owner_paid_calculation_details(example):
    p = replace(example, ft_salaries=[40_000], owner_role=OWNER_ROLES[1], owner_salary=45_000)
    d = dict(calculation_details(p, evaluate(p)))
    assert "老闆：45,000 元 × 1.20 = 54,000 元" in d["人事"]
    assert any("老闆領的薪水（加回）：45,000 元" in line for line in d["機會成本"])
    assert any(line.endswith("= 58,632 元") for line in d["機會成本"])


def test_invalid_owner_role_rejected(example):
    with pytest.raises(ValueError):
        evaluate(replace(example, owner_role="合夥"))


# ---------------------------------------------------------------------------
# 開店 vs 不開店：資金機會成本（ETF／定存）與回本前後
# ---------------------------------------------------------------------------

def test_open_vs_not_example(example):
    """作者門市、資金放 ETF 10%：前期 20.1 個月累計落後 211,050 元，第 23.9 個月追平。"""
    r = evaluate(example)
    assert fmt_money(r.capital_return) == "7,500"
    assert r.pre_months == 20.1
    assert fmt_money(r.pre_economic) == "-211,050"
    assert r.catch_up_months == 23.9
    assert round(r.stable_roi, 2) == 0.89
    headline, rows, roi = open_vs_not(example, r)
    assert "第 **23.9 個月**" in headline and "回本在第 20.1 個月" in headline
    pre = {name: v for name, v, _ in rows}
    post = {name: v for name, _, v in rows}
    assert fmt_money(sum(v for name, v in pre.items() if name != "＝ 經濟淨利")) == "-211,050"
    assert fmt_money(sum(v for name, v in post.items() if name != "＝ 經濟淨利")) == "56,232"
    assert "16.8%" in roi and "89%" in roi


def test_deposit_choice_keeps_old_numbers(example):
    """改選定存 1.7%：經濟淨利回到原本的 62,457 元。"""
    r = evaluate(replace(example, capital_rate=CAPITAL_CHOICES["銀行定存（年利率 1.7%）"]))
    assert fmt_money(r.capital_return) == "1,275"
    assert fmt_money(r.economic_profit) == "62,457"


def test_open_vs_not_edge_cases(example):
    # 無法回本：沒有表格
    r = evaluate(replace(example, rent=200_000))
    headline, rows, _ = open_vs_not(replace(example, rent=200_000), r)
    assert rows == [] and "無法回本" in headline and math.isnan(r.pre_economic)
    # 回本後經濟淨利不大於 0：追不上
    p = replace(example, owner_alt_wage=200_000)
    r = evaluate(p)
    assert r.catch_up_months == float("inf") and "追不上" in open_vs_not(p, r)[0]
    # 沒有啟動資金：前期為 0，直接看每月經濟淨利
    p = replace(example, capital=0)
    r = evaluate(p)
    assert r.pre_months == 0 and r.pre_economic == 0 and "沒有啟動資金" in open_vs_not(p, r)[0]
