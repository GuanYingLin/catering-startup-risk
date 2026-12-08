"""餐飲個店創業前財務風險評估｜Streamlit 介面。

執行：streamlit run app.py
"""
import importlib
import math
import os
from dataclasses import asdict

from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import engine
import monetization

# Streamlit 更新程式時只重跑 app.py，可能沿用記憶體裡舊版的 engine，造成 ImportError；
# 每次執行都重新載入 engine，確保用的是最新版本
importlib.reload(engine)
importlib.reload(monetization)

# 本機預覽 CTA 文案：MONETIZATION_PREVIEW=1 時，連結未設定的項目也顯示（停用按鈕）
CTA_PREVIEW = os.environ.get("MONETIZATION_PREVIEW") == "1"

from engine import (ASSUMPTIONS, AUTHOR, BENCHMARKS, CAPITAL_CHOICES, CAPITAL_RATE_SOURCE,  # noqa: E402
                    CASES, DATA_UPDATED,
                    DISCLAIMER, GLOSSARY, GLOSSARY_STATUS,
                    FT_MONTHLY_HOURS, GITHUB_URL, INDUSTRY_MARGIN_NAME, MAX_WEEKLY_HOURS,
                    MIN_HOURLY_WAGE_2026, MIN_MONTHLY_WAGE_2026, MOS_THRESHOLD, OWNER_PAY_NOTE,
                    OWNER_ROLES, RAMP_DEFAULT,
                    RAMP_MAX_MONTHS, SPLH_ZONES, TAX_RATES, VERDICTS, Plan, calculation_details,
                    evaluate, fmt_money, fmt_yuan, open_vs_not, pct_text)

st.set_page_config(page_title="餐飲個店創業前財務風險評估", layout="wide")
# 深黑極簡數據風：底色與文字色在 .streamlit/config.toml，補充樣式在 theme.css
st.html(f"<style>{Path(__file__).with_name('theme.css').read_text(encoding='utf-8')}</style>")

PCT_KEYS = {"food_rate", "packaging_rate", "delivery_share", "delivery_commission",
            "capital_rate"}
MAX_FT = 10
MAX_PT = 10

# 側欄數字欄位的顯示格式（只影響顯示，不影響計算）；未指定的百分比與倍數欄位維持兩位小數
FMT_INT = "%.0f"  # 金額、人數：不顯示小數
FMT_1 = "%.1f"  # 天數、工時、租約年數：一位小數

# 「成本結構與產業平均」長條圖配色（配合簡報替換時只改這兩個）
COLOR_PLAN = "#38BDF8"  # 本計畫：亮青（深黑極簡數據風的強調色）
COLOR_BENCHMARK = "#6B7280"  # 產業平均：中灰

# 輸入欄位上限：設計預設值，只為擋掉明顯打錯的數字（例如多打幾個 0）
INPUT_MAX = {
    "ticket": 10_000.0,  # 客單價（元）
    "customers": 5_000.0,  # 每日來客數
    "ft_salary": 500_000.0,  # 正職月薪（元）
    "pt_wage": 5_000.0,  # 兼職時薪（元）
    "pt_weekly_hours": 168.0,  # 兼職每週工時（7 天 × 24 小時）
    "owner_weekly_hours": 168.0,  # 老闆每週在店工時（7 天 × 24 小時）
    "rent": 5_000_000.0,  # 月租金（元）
    "utilities": 1_000_000.0,  # 每月水電瓦斯（元）
    "other_fixed": 5_000_000.0,  # 其他固定費用（元／月）
    "capital": 500_000_000.0,  # 啟動資金（元）
    "owner_alt_wage": 5_000_000.0,  # 老闆去上班的月薪（元）
}


# ---------------------------------------------------------------------------
# 欄位預設值與案例載入
# ---------------------------------------------------------------------------
def ui_values(overrides: dict | None = None) -> dict:
    """以 Plan 預設值為底、套上 overrides，轉成畫面欄位（session_state）的值。"""
    values = asdict(Plan())
    values.update(overrides or {})
    state = {}
    ft = values.pop("ft_salaries")
    state["ft_count"] = len(ft)
    for i in range(MAX_FT):
        state[f"ft_{i}"] = float(ft[i]) if i < len(ft) else 0.0
    pt = values.pop("pt_staff")
    state["pt_count"] = len(pt)
    for i in range(MAX_PT):
        wage, hours = pt[i] if i < len(pt) else (0.0, 0.0)
        state[f"pt_wage_{i}"] = float(wage)
        state[f"pt_hours_{i}"] = float(hours)
    ramp = values.pop("ramp")
    state["ramp_months"] = len(ramp)
    for i, share in enumerate(ramp):
        state[f"ramp_{i}"] = round(share * 100, 2)
    for k, v in values.items():
        if isinstance(v, str):
            state[k] = v
        elif k in PCT_KEYS:
            state[k] = round(v * 100, 4)
        else:
            state[k] = float(v)
    return state


CUSTOM_CASE = "自行輸入"
CASE_OPTIONS = [CUSTOM_CASE, *CASES]  # 自行輸入排第一（開啟時預設）；新增案例請改 engine.CASES


def apply_case():
    """依「案例」選單重設所有欄位：選案例時載入該案例，選自行輸入時清空。"""
    for i in range(RAMP_MAX_MONTHS):  # 清掉舊的養店期月份，避免沿用先前輸入
        st.session_state.pop(f"ramp_{i}", None)
    case = st.session_state.case
    st.session_state.update(ui_values(None if case == CUSTOM_CASE else CASES[case]))


if "case" not in st.session_state:  # 第一次開啟：預設「自行輸入」（空白欄位）
    st.session_state.case = CASE_OPTIONS[0]
    apply_case()
for _k, _v in ui_values().items():
    st.session_state.setdefault(_k, _v)


FEEDBACK_URL = "https://forms.gle/6ZztwHHDLfdjYsfz5"  # 三個工具共用的「工具使用回饋與許願池」Google 表單
FEEDBACK_LABEL = "意見回饋與功能許願"


def footer():
    """頁尾：作者、GitHub、資料更新日期、免責聲明。"""
    st.divider()
    st.link_button(FEEDBACK_LABEL, FEEDBACK_URL)
    st.caption("想要新功能、發現算錯，或願意匿名分享實際數字，都可以填。回饋僅供工具優化與統計研究使用。")
    st.divider()
    st.caption(f"作者：{AUTHOR}｜GitHub：[{GITHUB_URL.removeprefix('https://')}]({GITHUB_URL})"
               f"｜資料更新：{DATA_UPDATED}")
    bio = monetization.load_config().get("author_bio")
    if bio:  # 作者簡介（資歷用語確認前留空，不顯示）
        st.caption(bio)
    st.caption(DISCLAIMER)


# ---------------------------------------------------------------------------
# 輸入（側欄）
# ---------------------------------------------------------------------------
with st.sidebar:
    st.selectbox("案例", CASE_OPTIONS, key="case", on_change=apply_case,
                 help="選擇案例會載入該案例的數字；選「自行輸入」會清空所有欄位。"
                      "載入後仍可修改任何欄位。")
    st.header("創業計畫")

    st.selectbox("業別", list(BENCHMARKS), key="industry")
    ref = BENCHMARKS[st.session_state.industry]  # 欄位說明裡的產業參考值（依所選業別）
    ref_name = st.session_state.industry
    open_inputs = st.session_state.case != CUSTOM_CASE  # 選了案例就展開 A–F，自行輸入時收合

    with st.expander("A 營收（穩定期）", expanded=open_inputs):
        c1, c2 = st.columns(2)
        c1.caption("平日")
        c2.caption("假日")
        help_ticket = "每位客人平均消費金額（含外帶、外送）。"
        help_customers = "每天的客人數（含外帶、外送）。"
        help_weekday_days = "週一到週五的營業天數。一個月約 21.5 個平日；每週公休一天，約扣 4.3 天（約 17 天）。"
        help_weekend_days = "週六、週日的營業天數。一個月約 8.5 天。"
        c1.number_input("客單價（元）", 0.0, INPUT_MAX["ticket"], step=5.0, format=FMT_INT, key="weekday_ticket",
                        help=help_ticket)
        c2.number_input("客單價（元） ", 0.0, INPUT_MAX["ticket"], step=5.0,
                        format=FMT_INT, key="weekend_ticket", help=help_ticket)
        c1.number_input("每日來客數", 0.0, INPUT_MAX["customers"], step=5.0,
                        format=FMT_INT, key="weekday_customers", help=help_customers)
        c2.number_input("每日來客數 ", 0.0, INPUT_MAX["customers"], step=5.0,
                        format=FMT_INT, key="weekend_customers", help=help_customers)
        c1.number_input("每月平日天數", 0.0, 31.0, step=0.5, format=FMT_1, key="weekday_days",
                        help=help_weekday_days)
        c2.number_input("每月假日天數", 0.0, 31.0, step=0.5, format=FMT_1, key="weekend_days",
                        help=help_weekend_days)

    with st.expander("B 變動成本", expanded=open_inputs):
        st.caption("變動成本：跟著營業額等比例增減的成本。")
        st.number_input("食材成本率（%）", 0.0, 100.0, step=0.5, key="food_rate",
                        help=f"食材進貨 ÷ 營業額。{ref_name}產業平均約 {ref['food'][0]:.0%}"
                             f"（歷年 {ref['food'][1]:.1%}–{ref['food'][2]:.1%}）。")
        st.number_input("包材率（%，已含在食材內填 0）", 0.0, 100.0, step=0.5,
                        key="packaging_rate")
        st.number_input("外送占營收（%）", 0.0, 100.0, step=0.5, key="delivery_share",
                        help="外送平台訂單占營業額的比例；沒有外送填 0。")
        st.number_input("外送平台抽成（%）", 0.0, 100.0, step=1.0, key="delivery_commission",
                        help="外送平台向店家收取的抽成，依平台合約填寫（作者門市為 33%）。")
        st.selectbox("營業稅類型", list(TAX_RATES), key="tax_type")

    with st.expander("C 人力", expanded=open_inputs):
        st.caption(f"{ref_name}產業人事成本率平均約 {ref['labor'][0]:.1%}（含法定負擔，"
                   "占營業額）。")
        # 選項的值沿用 engine.OWNER_ROLES，畫面只換成說明後果的文字
        owner_role_labels = {OWNER_ROLES[0]: "沒有：老闆的收入就是營業淨利",
                             OWNER_ROLES[1]: "有：月薪算進人事成本"}
        st.selectbox("老闆有沒有從店裡領月薪？", OWNER_ROLES, key="owner_role",
                     format_func=owner_role_labels.get,
                     help="選「有」時，月薪照常算進人事成本；計算經濟淨利時，會把月薪加回老闆的收入，"
                          "再與去上班的月薪比較。選「沒有」時，老闆的收入就是營業淨利。")
        if st.session_state.owner_role == OWNER_ROLES[1]:
            st.caption(f"老闆月薪算進人事成本（含 {st.session_state.ft_multiplier:.2f} 倍法定負擔）；比較開店划不划算時，"
                       "月薪加回老闆收入，不乘倍數。")
        else:
            st.caption("老闆不領薪水，請填每週在店工時；系統會換算成開店時薪，和去上班的時薪比較。")
        if st.session_state.owner_role == OWNER_ROLES[1]:
            st.number_input("老闆月薪（元）", 0.0, INPUT_MAX["ft_salary"], step=1000.0,
                            format=FMT_INT, key="owner_salary",
                            help="老闆每月從店裡領的薪水，比照正職計入人事成本（含法定負擔），"
                                 f"工時以 {FT_MONTHLY_HOURS} 小時計。依法負責人不是勞工，"
                                 "不適用基本工資，因此老闆月薪不做基本工資檢查。")
        else:
            st.number_input("老闆每週在店工時（小時）", 0.0, INPUT_MAX["owner_weekly_hours"],
                            step=1.0, format=FMT_1, key="owner_weekly_hours",
                            help="算進總工時（影響 SPLH），不算進人事成本。"
                                 "每月工時 ＝ 每週工時 × 52 ÷ 12（約 4.33 週）。")
        ft_count = int(st.number_input("正職人數（不含老闆）", 0, MAX_FT, step=1, key="ft_count"))
        for i in range(ft_count):
            st.number_input(f"正職 {i + 1} 月薪（元）", 0.0, INPUT_MAX["ft_salary"],
                            step=1000.0, format=FMT_INT, key=f"ft_{i}",
                            help=f"不可低於 2026 年基本工資 {MIN_MONTHLY_WAGE_2026:,} 元。")
        pt_count = int(st.number_input("兼職人數", 0, MAX_PT, step=1, key="pt_count"))
        help_pt_hours = ("這位兼職每週的工時；每月工時 ＝ 每週工時 × 52 ÷ 12（約 4.33 週）。"
                         "勞基法沒有兼職每週 20 小時的上限；兼職與正職同樣適用每週正常工時 "
                         f"{MAX_WEEKLY_HOURS} 小時（外籍學生打工另有每週 20 小時限制）。")
        for i in range(pt_count):
            c1, c2 = st.columns(2)
            c1.number_input(f"兼職 {i + 1} 時薪（元）", 0.0, INPUT_MAX["pt_wage"], step=5.0,
                            format=FMT_INT, key=f"pt_wage_{i}",
                            help=f"不可低於 2026 年基本時薪 {MIN_HOURLY_WAGE_2026} 元。")
            c2.number_input(f"兼職 {i + 1} 每週工時", 0.0, INPUT_MAX["pt_weekly_hours"], step=1.0,
                            format=FMT_1, key=f"pt_hours_{i}", help=help_pt_hours)
            if st.session_state[f"pt_hours_{i}"] > MAX_WEEKLY_HOURS:
                st.warning(f"兼職 {i + 1} 每週 {st.session_state[f'pt_hours_{i}']:.1f} 小時，"
                           f"超過勞基法每週正常工時 {MAX_WEEKLY_HOURS} 小時，超過部分屬加班。"
                           "此提醒不改變結論。")
        # 人力總覽：店內共幾人、每月總工時（與計算用同一套換算）
        owner_paid = st.session_state.owner_role == OWNER_ROLES[1]
        owner_hours_now = st.session_state.owner_weekly_hours
        has_owner = owner_paid or owner_hours_now > 0
        parts = ([f"老闆 1（{'領月薪' if owner_paid else '不領薪水'}）"] if has_owner else []) + [
            f"正職 {ft_count}", f"兼職 {pt_count}"]
        monthly_hours = ((ft_count + owner_paid) * FT_MONTHLY_HOURS
                         + sum(st.session_state[f"pt_hours_{i}"] for i in range(pt_count)) * 52 / 12
                         + (0 if owner_paid else owner_hours_now * 52 / 12))
        st.caption(f"店內共 {ft_count + pt_count + has_owner} 人：{'、'.join(parts)}；"
                   f"每月總工時 {monthly_hours:,.0f} 小時。")

    with st.expander("D 固定費用", expanded=open_inputs):
        st.number_input("月租金（元）", 0.0, INPUT_MAX["rent"], step=1000.0, format=FMT_INT, key="rent",
                        help=f"{ref_name}產業租金平均約占營業額 {ref['rent'][0]:.1%}。")
        st.number_input("每月水電瓦斯（元）", 0.0, INPUT_MAX["utilities"], step=500.0,
                        format=FMT_INT, key="utilities", help="每月水費、電費、瓦斯費合計。")
        st.number_input("其他固定費用（元／月）", 0.0, INPUT_MAX["other_fixed"], step=500.0,
                        format=FMT_INT, key="other_fixed",
                        help="不隨營業額變動的每月支出，例如網路、POS 月費、記帳、保險、清潔。")

    with st.expander("E 投資", expanded=open_inputs):
        st.number_input("啟動資金（元）", 0.0, INPUT_MAX["capital"], step=10000.0,
                        format=FMT_INT, key="capital", help="開店前一次投入的總額：裝潢、設備、加盟金、押金等。")
        st.number_input("租約或加盟合約年限（年）", 0.0, 20.0, step=0.5, format=FMT_1, key="contract_years",
                        help="用來判斷能否在約滿前回本；沒有租約填 0，第 2 項檢查會略過。")
        st.number_input("老闆不開店、去上班的月薪（元）", 0.0, INPUT_MAX["owner_alt_wage"],
                        step=1000.0, format=FMT_INT, key="owner_alt_wage",
                        help="如果不開店、改去上班，每月大約能領多少薪水。系統會從老闆開店每月實拿的錢"
                             "（營業淨利，老闆領月薪時再加上月薪）中扣除這筆薪水和啟動資金的利息，"
                             "算出『經濟淨利』：大於 0，代表開店比去上班划算。")

    with st.expander("F 養店期", expanded=open_inputs):
        ramp_months = int(st.number_input("養店期長度（月）", 0, RAMP_MAX_MONTHS, step=1,
                                          key="ramp_months",
                                          help="0 代表沒有養店期，第 1 個月起即為穩定期營業額"))
        if ramp_months:
            st.caption(f"第 1–{ramp_months} 個月營業額占穩定期的百分比，"
                       f"第 {ramp_months + 1} 個月起為 100%。")
        else:
            st.caption("沒有養店期：第 1 個月起即為穩定期營業額。")
        st.warning("預設值來自作者單一門市經驗，請依自身情況調整。")
        cols = st.columns(3)
        for i in range(ramp_months):
            key = f"ramp_{i}"
            if key not in st.session_state:
                # 前 6 個月用預設值；第 7 個月之後沿用前一個月（即第 6 個月起的值）
                st.session_state[key] = (round(RAMP_DEFAULT[i] * 100, 2) if i < len(RAMP_DEFAULT)
                                         else st.session_state[f"ramp_{i - 1}"])
            cols[i % 3].number_input(f"第 {i + 1} 月（%）", 0.0, 100.0, step=5.0, key=key)

    with st.expander("進階設定"):
        capital_custom = "自訂"
        capital_choice = st.selectbox(
            "不開店時，啟動資金放哪裡？", [*CAPITAL_CHOICES, capital_custom], key="capital_choice",
            help="用來算經濟淨利的資金機會成本：不開店時，這筆錢每年能賺多少。"
                 + CAPITAL_RATE_SOURCE + "。")
        if capital_choice == capital_custom:
            st.number_input("自訂年報酬率（%）", 0.0, 50.0, step=0.1, key="capital_rate")
            capital_rate_pct = st.session_state.capital_rate
        else:
            capital_rate_pct = CAPITAL_CHOICES[capital_choice] * 100
        st.number_input("正職法定負擔倍數", 1.0, 2.0, step=0.01, key="ft_multiplier",
                        help="雇主除了薪水，還要負擔勞保、健保、勞退、職保。"
                             "1.20 代表每付 100 元薪水，店家實際成本約 120 元。")
        st.number_input("兼職法定負擔倍數", 1.0, 2.0, step=0.01, key="pt_multiplier",
                        help="兼職的勞保、勞退依實際薪資投保，職保有最低級距；健保若由店家投保，"
                             "負擔更高。依投保方式約 1.16–1.26，預設取 1.20。")

ss = st.session_state
plan = Plan(
    industry=ss.industry,
    weekday_ticket=ss.weekday_ticket, weekday_customers=ss.weekday_customers,
    weekday_days=ss.weekday_days, weekend_ticket=ss.weekend_ticket,
    weekend_customers=ss.weekend_customers, weekend_days=ss.weekend_days,
    food_rate=ss.food_rate / 100, packaging_rate=ss.packaging_rate / 100,
    delivery_share=ss.delivery_share / 100,
    delivery_commission=ss.delivery_commission / 100,
    tax_type=ss.tax_type,
    ft_salaries=[ss[f"ft_{i}"] for i in range(ft_count)],
    pt_staff=[(ss[f"pt_wage_{i}"], ss[f"pt_hours_{i}"]) for i in range(pt_count)],
    owner_role=ss.owner_role, owner_salary=ss.owner_salary,
    owner_weekly_hours=ss.owner_weekly_hours,
    rent=ss.rent, utilities=ss.utilities, other_fixed=ss.other_fixed,
    capital=ss.capital, contract_years=ss.contract_years, owner_alt_wage=ss.owner_alt_wage,
    ramp=[ss[f"ramp_{i}"] / 100 for i in range(ramp_months)],
    capital_rate=capital_rate_pct / 100,
    ft_multiplier=ss.ft_multiplier, pt_multiplier=ss.pt_multiplier,
)

# ---------------------------------------------------------------------------
# 輸出
# ---------------------------------------------------------------------------
st.title("餐飲個店創業前財務風險評估")
st.caption("輸入創業計畫，系統以現金基礎計算月損益與含養店期的回本月數，"
           "並與經濟部餐飲業產業數據比較。")
st.caption("在左側欄輸入你的計畫或切換案例（手機請點左上角 »）。")

r = evaluate(plan)
bench = BENCHMARKS[plan.industry]

if ss.case == CUSTOM_CASE:
    # 自行輸入模式：最少要填的欄位，填好的打勾
    todo = [
        ("A 營收：平日、假日的客單價、來客數、每月天數", r.revenue > 0),
        ("B 變動成本：食材成本率", plan.food_rate > 0),
        ("C 人力：至少一位支薪人員（正職月薪、兼職時薪與工時，或老闆月薪）", r.labor_cost > 0),
        ("D 固定費用：月租金", plan.rent > 0),
        ("E 投資：啟動資金與租約年限", plan.capital > 0 and plan.contract_years > 0),
    ]
    if not all(done for _, done in todo):
        st.info("**最少要填（在左側欄）**\n" + "\n".join(
            f"- {'✓' if done else '☐'} {item}" for item, done in todo)
            + "\n\n其他欄位可先用預設值。不知道怎麼填？可以先在「案例」選單選作者門市，"
              "再把數字改成自己的。欄位旁的問號有說明與參考值。")

if r.revenue <= 0:
    if ss.case != CUSTOM_CASE:
        st.info("請在左側輸入創業計畫，或在「案例」選單選擇一個案例。")
    footer()
    st.stop()

# ===========================================================================
# 重點摘要
# ===========================================================================
st.header("重點摘要")
for c in r.legal_checks:
    if not c.passed:
        st.error(f"**違反法規：{c.detail}。**\n\n"
                 "依法必須調高。下方結論是用目前填的薪資算的，調高後人事成本增加，結論可能改變。")
if r.missing_inputs:
    st.warning(f"以下欄位為 0，可能尚未填寫：{'、'.join(r.missing_inputs)}。"
               "結論可能過於樂觀，請確認；若確實為 0，可忽略此提醒。")

# 結論一行
show = dict(zip(VERDICTS, (st.error, st.error, st.warning, st.success)))[r.verdict]
show(f"**{r.verdict_sentence}**")

# 三項檢查表（結果放第二欄，手機上不用往右滑就看得到）
mark = {"通過": "✓ 通過", "未通過": "✗ 未通過", "略過": "略過"}
st.dataframe(pd.DataFrame([
    {"檢查項目": c.name, "結果": mark[c.status], "本計畫": c.actual, "標準": c.standard}
    for c in r.criteria]), hide_index=True, width="stretch")
with st.expander("結論規則"):
    st.markdown("第 1 項未通過為「不可行」；第 1 項通過、第 2 項未通過為「不建議」；"
                "只有第 3 項未通過為「可行，但獲利偏低」；全部通過為「可行」。"
                "租約未填時第 2 項略過，不影響結論。")
if r.owner_unpaid_caution:
    st.warning(r.owner_unpaid_caution)

# 三句白話重點
st.markdown("\n".join(f"{i}. {h}" for i, h in enumerate(r.highlights, start=1)))

# 成本結構對照長條圖（橫向，手機上標籤不會被擠掉）
st.subheader("成本結構與產業平均")
chart_labels = {"food": "食材（含包材）", "labor": "人事", "rent": "租金"}
chart_rows = ([(chart_labels[g.key], g.ratio, g.bench_avg) for g in r.cost_gaps]
              + [("營業淨利率（折舊前）", r.cash_margin, bench["pre_dep_margin"][0])])
order = [row[0] for row in chart_rows]
series = ["本計畫", "產業平均"]
chart_df = pd.DataFrame(
    [{"項目": lab, "系列": name, "比率": val * 100,
      "標籤": f"{val:.1%}".rstrip("%")}  # 與表格同一套四捨五入，避免圖表與表格差 0.1
     for lab, mine, avg in chart_rows for name, val in zip(series, (mine, avg))])
x_max = max(chart_df["比率"].max(), 0) * 1.18 or 1  # 右側留空間給數值標籤
x_min = min(chart_df["比率"].min(), 0)
base = alt.Chart(chart_df).encode(
    y=alt.Y("項目:N", sort=order, title=None, axis=alt.Axis(labelLimit=0)),
    yOffset=alt.YOffset("系列:N", sort=series),
    x=alt.X("比率:Q", title="%", scale=alt.Scale(domain=[x_min, x_max], nice=False)),
)
bars = base.mark_bar().encode(
    color=alt.Color("系列:N", sort=series, title=None, legend=alt.Legend(orient="bottom"),
                    scale=alt.Scale(domain=series, range=[COLOR_PLAN, COLOR_BENCHMARK])),
    tooltip=["項目", "系列", alt.Tooltip("比率:Q", format=".1f", title="%")],
)
label_color = "#FAFAFA" if st.context.theme.type == "dark" else "#31333F"  # 跟著深淺色主題
labels = base.mark_text(align="left", baseline="middle", dx=4, fontSize=12,
                        color=label_color).encode(
    text=alt.Text("標籤:N"))
st.altair_chart((bars + labels).properties(height=300), width="stretch")
st.caption("資料來源：經濟部經營實況調查 2018–2024")

# ===========================================================================
# 計算依據
# ===========================================================================
st.divider()
st.header("計算依據")
st.caption("每一塊回答一個問題，點開想看的部分。")

with st.expander("計算明細：每個數字怎麼算出來"):
    for title, lines in calculation_details(plan, r):
        st.markdown(f"**{title}**\n" + "\n".join(f"- {line}" for line in lines))
    st.caption("各項金額四捨五入到元；合計以未四捨五入的金額計算，與各項加總可能差 1 元。")

# 月損益表
with st.expander("月損益表：每月賺多少、開店划不划算"):
    st.caption("穩定期每月的營業額扣掉各項成本後的營業淨利，以及和去上班相比的經濟淨利。")
    pnl = pd.DataFrame([
        ("營業額", r.revenue),
        ("− 變動成本", -r.revenue * r.variable_rate),
        ("＝ 邊際貢獻", r.contribution),
        ("− 人事", -r.labor_cost),
        ("− 租金", -plan.rent),
        ("− 水電與其他", -(plan.utilities + plan.other_fixed)),
        ("＝ 營業淨利（折舊前）", r.cash_profit),
        *([("＋ 老闆月薪（加回）", r.owner_salary_addback)] if r.owner_paid else []),
        ("− 機會成本", -r.opportunity_cost),
        ("＝ 經濟淨利", r.economic_profit),
    ], columns=["項目", "每月（元）"])
    st.dataframe(pnl.style.format({"每月（元）": fmt_money}), hide_index=True,
                 width="stretch")
    st.caption("變動成本：食材、包材、外送抽成、營業稅，跟著營業額等比例增減。"
               "人事：員工薪資含勞健保等法定負擔。水電與其他：水電瓦斯與其他固定費用。"
               "機會成本：老闆去上班的月薪，與啟動資金放 ETF（或定存）每月的報酬。"
               "邊際貢獻：營業額扣掉變動成本後，拿來支付人事、租金等固定費用的錢；"
               f"邊際貢獻率 {r.cm_rate:.2%}，代表每 100 元營業額留下 {r.cm_rate * 100:.1f} 元。"
               "經濟淨利大於 0，代表開店比去上班划算。採現金基礎，不攤提啟動資金。")
    if r.owner_paid:
        st.caption(OWNER_PAY_NOTE)
    # 開店時薪與上班時薪：老闆在店工時為 0 時不顯示
    if r.owner_monthly_hours and math.isfinite(r.owner_hourly):
        text = (f"老闆開店每小時賺 **{fmt_yuan(r.owner_hourly)}**"
                f"（每月實拿 {fmt_yuan(r.owner_take)} ÷ {r.owner_monthly_hours:,.1f} 小時）")
        if math.isfinite(r.alt_hourly) and r.alt_hourly > 0:
            diff = round(r.owner_hourly) - round(r.alt_hourly)  # 用顯示的整數相減，避免差 1 元
            text += (f"，去上班每小時 {fmt_yuan(r.alt_hourly)}（月薪 ÷ {FT_MONTHLY_HOURS} 小時），"
                     + (f"開店多 {fmt_yuan(diff)}。" if diff > 0
                        else f"開店少 {fmt_yuan(-diff)}。" if diff < 0 else "兩者相同。"))
        else:
            text += "。"
        st.markdown(text)
        st.caption("只比較時間，未計資金報酬；完整比較看經濟淨利。此項不影響結論。")

# 開店 vs 不開店：回本前後
with st.expander("開店 vs 不開店：回本前後差多少"):
    st.caption("不開店＝去上班＋啟動資金放 ETF（或定存，可在進階設定切換）。"
               "以回本月數分成兩段：前期看開店到回本的累計，後期看回本後每個月。")
    headline, ovn_rows, roi_note = open_vs_not(plan, r)
    st.markdown(headline)
    if ovn_rows:
        ovn = pd.DataFrame(ovn_rows, columns=["項目", "前期累計（元）", "後期每月（元）"])
        st.dataframe(ovn.style.format({c: fmt_money for c in ovn.columns[1:]}),
                     hide_index=True, width="stretch", height=35 * (len(ovn) + 1) + 3)
        st.caption(f"前期：開店到回本（{r.payback_text}）；後期：回本之後。")
        st.caption("前期累計的營業淨利剛好拿回啟動資金，所以前期的經濟淨利，"
                   "就是老闆月薪減掉去上班的月薪與資金報酬。資金報酬簡化為單利。"
                   "未扣設備耗損；此項不影響結論。")
    if roi_note:
        st.caption(roi_note)

# 成本結構明細（長條圖的數字）
with st.expander("成本結構：哪一項成本比業界高"):
    st.caption("食材、人事、租金與營業淨利率，和經濟部產業平均的差距。")
    detail_rows = ([(chart_labels[g.key], g.key, g.ratio) for g in r.cost_gaps]
                   + [("營業淨利率（折舊前）", "pre_dep_margin", r.cash_margin)])
    rows, ranges = [], []
    for label, key, mine in detail_rows:
        avg, lo, hi = bench[key]
        rows.append({"項目": label, "本計畫": mine, "產業平均": avg,
                     "差距": f"{(mine - avg) * 100:+.1f}"})
        ranges.append(f"{label} {lo:.1%}–{hi:.1%}")
    st.dataframe(pd.DataFrame(rows).style.format({"本計畫": "{:.1%}", "產業平均": "{:.1%}"}),
                 hide_index=True, width="stretch")
    st.caption("差距＝本計畫 − 產業平均，單位為百分點（依未四捨五入的比率計算）。"
               f"產業歷年區間：{'；'.join(ranges)}。")

# SPLH 區間
with st.expander("人力與 SPLH：人力配置合不合理"):
    st.caption("SPLH（Sales Per Labor Hour，每工時營業額）= 營業額 ÷ 總工時（員工＋老闆）。"
               "數字越高，代表每小時人力創造的營業額越多；太低會虧損，太高代表人手可能不夠。")
    zone_msg = dict(zip(SPLH_ZONES, (st.error, st.warning, st.success, st.warning))).get(
        r.splh_zone, st.info)
    zone_msg(f"本計畫 SPLH **{fmt_yuan(r.splh)}**，落在「**{r.splh_zone}**」區。")
    if r.splh_caution:
        st.caption(r.splh_caution)
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("損益平衡 SPLH", fmt_yuan(r.splh_breakeven), help="低於此值：虧損")
    s2.metric("健康下限", fmt_yuan(r.splh_healthy),
              help=f"營業淨利率（折舊前）等於{INDUSTRY_MARGIN_NAME}歷年最低值時的 SPLH；"
                   "低於此值：獲利偏低")
    s3.metric("產業平均水準", fmt_yuan(r.splh_industry),
              help=f"營業淨利率（折舊前）等於{INDUSTRY_MARGIN_NAME}平均值時的 SPLH")
    s4.metric("人力吃緊上限", fmt_yuan(r.splh_strained),
              help="平均每工時人事成本 ÷ 產業人事成本率歷年最低值；高於此值：人力吃緊")
    st.caption(f"總工時 {r.total_hours:,.2f} 小時／月（正職每人以 {FT_MONTHLY_HOURS} 小時計，"
               "含兼職與老闆工時）。健康區間："
               f"{fmt_money(r.splh_healthy)}–{fmt_money(r.splh_strained)} 元。")

# 養店期逐月表
with st.expander("養店期與回本：多久能拿回啟動資金"):
    st.caption("開店前幾個月營業額還沒穩定，逐月累計淨利，看哪個月拿回啟動資金。")
    b1, b2, b3 = st.columns(3)
    b1.metric("含養店期回本", r.payback_text)
    b2.metric("不含養店期回本", r.stable_payback_text, help="僅供對照")
    b3.metric("租約月數", f"{r.contract_months:,.0f} 個月" if r.contract_months else "未填")
    sched = pd.DataFrame(
        [(f"第 {m} 月" if m <= len(plan.ramp) else f"第 {m} 月起", rev, profit, cum)
         for m, rev, profit, cum in r.ramp_schedule],
        columns=["月份", "營業額（元）", "營業淨利（折舊前，元）", "累計營業淨利（折舊前，元）"])
    st.dataframe(sched.style.format({c: fmt_money for c in sched.columns[1:]}),
                 hide_index=True, width="stretch")
    st.caption("養店期預設值來自作者單一門市經驗，請依自身情況調整。"
               "累計營業淨利（折舊前）達到啟動資金的月份即為回本月數，以內插法計算。")

# 容錯空間：營業額不如預估時的淨利與風險說明
with st.expander("容錯空間：營業額不如預估，還能撐多少"):
    st.caption("開店前的營業額都是估的，系統預留容錯空間：安全邊際是營業額最多能少多少還不虧；"
                 "另外試算營業額少 10%、20% 時，每月淨利還剩多少。想試其他數字，可以直接改左側的來客數或客單價。")
    v1, v2 = st.columns(2)
    v1.metric("損益平衡營業額", fmt_yuan(r.breakeven_revenue)
              if math.isfinite(r.breakeven_revenue) else "無法損益平衡",
              help="每月營業額要超過這個數字，營業淨利（折舊前）才會大於 0。")
    v2.metric("安全邊際", pct_text(r.margin_of_safety),
              help="營業額最多可以比預估少多少，還不會虧損。"
                   "例如 28.8% 代表營業額少 28.8% 以內，營業淨利仍大於 0。")
    sens = pd.DataFrame(r.sensitivity, columns=["情境", "營業額（元）", "營業淨利（折舊前，元）"])
    st.dataframe(sens.style.format({"營業額（元）": fmt_money, "營業淨利（折舊前，元）": fmt_money}),
                 hide_index=True, width="stretch")
    st.markdown("**風險說明**（只做說明，不影響結論）")
    for risk in r.risks:
        st.markdown(f"- {risk}")


# 系統假設與資料來源
with st.expander("系統假設與資料來源"):
    st.dataframe(pd.DataFrame(ASSUMPTIONS, columns=["類別", "項目", "數值", "來源與說明"]),
                 hide_index=True, width="stretch")
    st.caption("公開資料：政府統計；法規：現行法令與公告；設計假設：本工具的預設值，"
               "非官方標準；作者經驗：作者單一門市的經營數字。")
    st.caption(f"法規參數：2026 年基本工資月薪 {MIN_MONTHLY_WAGE_2026:,} 元、時薪 "
               f"{MIN_HOURLY_WAGE_2026} 元。安全邊際提示門檻 {MOS_THRESHOLD:.0%} 為設計預設值，"
               "非官方標準。")

# 專有名詞：與一般定義的比較
with st.expander("專有名詞：與一般定義的比較"):
    counts = {s: sum(g[1] == s for g in GLOSSARY) for s in GLOSSARY_STATUS}
    st.caption(f"共 {len(GLOSSARY)} 個名詞：" + "、".join(f"{s} {n} 個" for s, n in counts.items())
               + "。調整的原因寫在「說明」欄。")
    st.dataframe(pd.DataFrame(GLOSSARY, columns=["名詞", "與一般定義", "一般定義與來源",
                                                 "本系統", "說明"]),
                 hide_index=True, width="stretch")

# ===========================================================================
# 延伸資源（CTA）：放在所有試算結果之後，設定見 monetization.json
# ===========================================================================
cta_config = monetization.load_config()
cta = monetization.build_cta(r, cta_config, preview=CTA_PREVIEW)
if cta:
    st.divider()
    st.subheader(cta_config["section_title"])
    st.caption(cta_config["disclosure"])
    st.markdown(cta.message)
    for offer, primary in ((cta.primary, True), (cta.secondary, False)):
        if offer is None:
            continue
        if offer.url:
            st.link_button(offer.title, offer.url, type="primary" if primary else "secondary")
        else:  # 只有本機預覽會走到這裡
            st.button(f"{offer.title}（連結待設定）", disabled=True, key=f"cta_{offer.key}",
                      type="primary" if primary else "secondary")
    st.caption(cta_config["privacy_note"])

footer()
