"""餐飲個店創業前財務風險評估：計算引擎。

只放計算與判斷規則，不含畫面程式，方便單獨測試。
所有金額單位為新臺幣元，比率以小數表示（0.35 = 35%）。
判斷採現金基礎：不攤提啟動資金，以含養店期的回本月數衡量投資回收。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# 公開資料與法規參數
# ---------------------------------------------------------------------------

# 經濟部「批發、零售及餐飲業經營實況調查」，2018–2024 六個調查年平均
# （2018 起改以營所稅資料推估，與之前口徑不同，故只取 2018 以後；2021 為普查年無資料）
# 每項為 (平均, 最低, 最高)
# pre_dep_margin：折舊前營業利益率 = 各年營業利益率 + 折舊率
BENCHMARKS = {
    "餐館業": {
        "food": (0.4586, 0.4411, 0.4762),
        "labor": (0.2548, 0.2250, 0.2740),
        "rent": (0.0572, 0.0537, 0.0598),
        "pre_dep_margin": (0.1431, 0.1118, 0.1811),
    },
    "飲料店業": {
        "food": (0.4631, 0.4545, 0.4740),
        "labor": (0.2585, 0.2215, 0.2799),
        "rent": (0.0521, 0.0420, 0.0619),
        "pre_dep_margin": (0.1465, 0.1362, 0.1663),
    },
}

MIN_MONTHLY_WAGE_2026 = 29_500  # 勞動部，2026-01-01 起
MIN_HOURLY_WAGE_2026 = 196

TAX_RATES = {
    "小規模營業人（1%）": 0.01,
    "使用統一發票（5%）": 0.05,
}

FT_MULTIPLIER = 1.20  # 正職雇主法定負擔：勞保、健保、勞退、職保，2026 年約 19.8%
PT_MULTIPLIER = 1.20  # 兼職雇主法定負擔：依投保方式約 1.16–1.26，取 1.20（勞動部、健保署 2026 年費率）
FT_MONTHLY_HOURS = 176  # 正職每月工時（每週 40 小時 × 4.4 週）；老闆領月薪時也以此計
WEEKS_PER_MONTH = 52 / 12  # 每週工時換算每月：一年 52 週 ÷ 12 個月（約 4.33 週）
MAX_WEEKLY_HOURS = 40  # 勞動基準法第 30 條：每週正常工時上限（兼職同樣適用）；超過只提醒
# 資金機會成本：啟動資金如果不開店，改放 ETF 或定存每年能賺的報酬率（簡化為單利，每月 ＝ 資金 × 年報酬率 ÷ 12）
# ETF：元大台灣50（0050）成立以來含息年化報酬約 10%（2023 年中報導）至 13%（2026 年初報導），
#      隨截止日不同；取較低的 10%，對開店較嚴格。過去報酬不代表未來
# 定存：臺灣銀行一年期定期存款一般牌告固定利率 1.70%（2026）
CAPITAL_CHOICES = {
    "台股 ETF（年報酬 10%）": 0.10,
    "銀行定存（年利率 1.7%）": 0.017,
}
CAPITAL_RATE = CAPITAL_CHOICES["台股 ETF（年報酬 10%）"]  # 預設
CAPITAL_RATE_SOURCE = ("ETF：元大台灣50（0050）成立以來含息年化報酬約 10%（2023 年中報導）至 13%"
                       "（2026 年初報導），取較低的 10%，對開店較嚴格；過去報酬不代表未來。"
                       "定存：臺灣銀行一年期定期存款一般牌告固定利率 1.70%（2026）")
MOS_THRESHOLD = 0.20  # 安全邊際提示門檻：設計預設值，只用於風險說明，不影響結論

SENSITIVITY_DROPS = (0.10, 0.20)  # 容錯情境（營業額少多少）：設計預設值

# 養店期：各月營業額占穩定期的比例，養店期結束後為 100%
# 預設長度 6 個月、各月比例皆來自作者單一門市經驗；長度可調 0–12 個月（0 = 沒有養店期）
# 超過 6 個月時，第 7 個月之後預設沿用第 6 個月的比例
RAMP_DEFAULT = (0.60, 0.60, 0.70, 0.70, 0.80, 0.80)
RAMP_DEFAULT_MONTHS = len(RAMP_DEFAULT)
RAMP_MAX_MONTHS = 12


def default_ramp(months: int) -> list[float]:
    """長度為 months 的預設養店期比例；超過預設長度的月份沿用最後一個月。"""
    return [RAMP_DEFAULT[min(i, RAMP_DEFAULT_MONTHS - 1)] for i in range(months)]


# 結論與 SPLH 區間的名稱（engine 與畫面共用，改字只改這裡）
VERDICTS = ("不可行", "不建議", "可行，但獲利偏低", "可行")

# 頁尾資訊
AUTHOR = "林冠穎"
GITHUB_URL = "https://github.com/GuanYingLin/catering-startup-risk"
DATA_UPDATED = "2026-11-25"  # 產業數據、法規參數與查證資料的最後更新日
DISCLAIMER = "本工具為開店前試算，不構成投資或財務建議。"
SPLH_ZONES = ("虧損", "獲利偏低", "健康", "人力吃緊")
OWNER_ROLES = ("不領薪水", "領月薪")  # 老闆在店內的身分

# 老闆支薪的處理（畫面說明與假設表共用）
OWNER_PAY_NOTE = ("老闆領的月薪已算進人事成本，所以營業淨利（折舊前）不變；計算經濟淨利時再加回，"
                  "代表老闆開店每月實拿「月薪＋營業淨利」。只加回月薪，不含法定負擔，"
                  "因為那部分付給勞健保與勞退，不是老闆拿到的現金。三項檢查與回本月數仍看扣完薪水後的"
                  "營業淨利，因為這筆薪水是店確實付出去的現金。")

# 產業「營業利益率 + 折舊率」在畫面上的名稱（官方統計名稱見系統假設與資料來源表）
INDUSTRY_MARGIN_NAME = "產業營業淨利率（折舊前）"


# ---------------------------------------------------------------------------
# 系統假設與資料來源：所有固定參數的清單（畫面底部表格使用，由上方常數產生）
# 類別：公開資料／法規／設計假設／作者經驗
# ---------------------------------------------------------------------------

def _bench_text(t: tuple[float, float, float]) -> str:
    return f"平均 {t[0]:.2%}（歷年 {t[1]:.2%}–{t[2]:.2%}）"


_MOEA = ("經濟部統計處「批發、零售及餐飲業經營實況調查」2018–2024 六個調查年（2021 普查年無資料）；"
         "以營業額加權，大型業者影響較大")
_BENCH_NAMES = {"food": "食材成本率", "labor": "人事成本率", "rent": "租金率",
                "pre_dep_margin": "營業淨利率（折舊前）"}

ASSUMPTIONS: list[tuple[str, str, str, str]] = [
    *[("公開資料", f"{ind}{_BENCH_NAMES[k]}", _bench_text(v),
       _MOEA + ("；= 營業利益率 + 折舊率（原始統計名稱：營業利益率、折舊率）"
                if k == "pre_dep_margin" else ""))
      for ind, items in BENCHMARKS.items() for k, v in items.items()],
    ("法規", "基本工資（月薪）", f"{MIN_MONTHLY_WAGE_2026:,} 元", "勞動部公告，2026-01-01 起生效"),
    ("法規", "基本工資（時薪）", f"{MIN_HOURLY_WAGE_2026} 元", "勞動部公告，2026-01-01 起生效"),
    ("法規", "營業稅：小規模營業人", f"{TAX_RATES['小規模營業人（1%）']:.0%}",
     "加值型及非加值型營業稅法第 13 條（查定課徵）"),
    ("法規", "營業稅：使用統一發票", f"{TAX_RATES['使用統一發票（5%）']:.0%}",
     "加值型及非加值型營業稅法第 10 條"),
    ("法規", "正職法定負擔倍數", f"{FT_MULTIPLIER:.2f}",
     "依勞保、就保、健保、勞退（雇主提繳 6%）、職保的雇主負擔估算，2026 年約 19.8%；"
     "以投保薪資等於月薪計，實際依投保級距略有差異。可在進階設定調整"),
    ("法規", "兼職法定負擔倍數", f"{PT_MULTIPLIER:.2f}",
     "已查證（勞動部、健保署 2026 年費率）。兼職的勞保、勞退依實際薪資投保，職保有最低級距；"
     "健保若由店家投保，負擔更高。依投保方式約 1.16–1.26，預設取 1.20。可在進階設定調整"),
    ("設計假設", "正職每月工時", f"{FT_MONTHLY_HOURS} 小時",
     "每週 40 小時（勞動基準法第 30 條正常工時上限）× 每月 4.4 週"),
    ("設計假設", "兼職每月工時", f"每週工時 × {WEEKS_PER_MONTH:.2f} 週",
     "一年 52 週 ÷ 12 個月；依每位兼職的每週工時換算。勞基法沒有兼職每週 20 小時的上限，"
     f"兼職與正職同樣適用每週正常工時 {MAX_WEEKLY_HOURS} 小時（勞動基準法第 30 條），超過只提醒"),
    ("設計假設", "老闆支薪的處理", "經濟淨利加回老闆月薪，不含法定負擔", OWNER_PAY_NOTE
     + "依法負責人不是勞工，不適用基本工資，因此老闆月薪不做基本工資檢查。"),
    ("設計假設", "開店時薪與上班時薪", f"上班一個月以 {FT_MONTHLY_HOURS} 小時計",
     "開店時薪 ＝ 老闆每月實拿 ÷ 老闆每月在店工時；上班時薪 ＝ 去上班的月薪 ÷ "
     f"{FT_MONTHLY_HOURS} 小時。只比較時間，未計資金利息，完整比較看經濟淨利；不影響結論"),
    ("設計假設", "資金機會成本年報酬率", f"預設 {CAPITAL_RATE:.0%}（台股 ETF）",
     "啟動資金如果不開店，改放 ETF 或定存的年報酬率，在進階設定選擇或自訂。" + CAPITAL_RATE_SOURCE
     + "。簡化為單利：每月 ＝ 啟動資金 × 年報酬率 ÷ 12"),
    ("設計假設", "安全邊際提示門檻", f"{MOS_THRESHOLD:.0%}",
     "設計預設值，非官方標準；只用於風險說明，不影響結論"),
    ("設計假設", "容錯情境：營業額少", "、".join(f"−{d:.0%}" for d in SENSITIVITY_DROPS),
     "設計預設值；只用於風險說明，不影響結論"),
    ("設計假設", "老闆不領薪水時的工時估價",
     f"基本時薪 {MIN_HOURLY_WAGE_2026} 元 × 正職法定負擔倍數",
     "老闆不領薪水時，營業淨利（折舊前）包含老闆無償的勞動；以「改請員工做這些工時」估算，"
     "提醒營業淨利率與產業比較會偏高。只用於提醒，不影響結論"),
    ("設計假設", "「業界水準」與「健康下限」門檻", f"{INDUSTRY_MARGIN_NAME}歷年最低值",
     "取產業數據的歷年最低值作為最低可接受水準，而非平均值"),
    ("設計假設", "「人力吃緊上限」門檻", "人事成本率歷年最低值",
     "人事成本率低於產業歷年最低，視為人手可能不足"),
    ("作者經驗", f"養店期第 1–{RAMP_DEFAULT_MONTHS} 個月預設營業額比例",
     "、".join(f"{s:.0%}" for s in RAMP_DEFAULT),
     f"作者單一門市經驗，請依自身情況調整；第 {RAMP_DEFAULT_MONTHS + 1} 個月之後"
     f"預設沿用第 {RAMP_DEFAULT_MONTHS} 個月的值"),
    ("作者經驗", "養店期預設長度", f"{RAMP_DEFAULT_MONTHS} 個月",
     f"作者單一門市經驗，可調整為 0–{RAMP_MAX_MONTHS} 個月（0 代表沒有養店期）"),
    ("作者經驗", "範例門市數字", "在「案例」選單選擇作者門市",
     "作者經營的早午餐加盟門市 2025/04–2026/03 實際數字；只作範例，不進入計算公式"),
]


# ---------------------------------------------------------------------------
# 專有名詞：與一般定義的比較（畫面「專有名詞」收合欄使用）
# 每項為 (名詞, 與一般定義, 一般定義與來源, 本系統的算法, 說明)
# 與一般定義只有三種：GLOSSARY_STATUS 依序為相同、調整、業界無統一定義
# ---------------------------------------------------------------------------

GLOSSARY_STATUS = ("✅ 相同", "🔧 調整", "📌 業界無統一定義")
_SAME, _ADJ, _NONE = GLOSSARY_STATUS

GLOSSARY: list[tuple[str, str, str, str, str]] = [
    ("變動成本／邊際貢獻率", _SAME,
     "邊際貢獻率 ＝ 1 − 變動成本率（管理會計：本量利分析）",
     "變動成本 ＝ 食材＋包材＋外送抽成＋營業稅",
     "每賣 100 元能拿去付房租和人事的錢"),
    ("損益平衡營業額", _SAME,
     "固定成本 ÷ 邊際貢獻率（管理會計：本量利分析）",
     "同一般定義", "營業額做到這裡剛好不賺不賠"),
    ("安全邊際", _SAME,
     "（預估營業額 − 損益平衡營業額）÷ 預估營業額（管理會計）",
     "同一般定義", f"低於 {MOS_THRESHOLD:.0%} 時提醒；門檻為設計預設值"),
    ("毛利率", _SAME,
     "（營業額 − 食材成本）÷ 營業額（財務報表）",
     "同一般定義，但判斷改用邊際貢獻率",
     "毛利率沒扣包材、外送抽成、營業稅，用來判斷會偏樂觀"),
    ("法定負擔", _SAME,
     "雇主負擔的勞保、就保、健保、勞退、職保（勞動部、健保署費率）",
     f"薪資 × {FT_MULTIPLIER:.2f}", "實際依投保級距略有差異，取整數倍數；可調整"),
    ("固定成本（人事）", _ADJ,
     "人事實務上是半變動成本：兼職排班會隨來客調整",
     "人事全部當固定成本",
     "店開門就需要最少人力；假設生意變差不減人，結果偏保守"),
    ("營業淨利", _ADJ,
     "營業利益：扣除折舊後（經濟部經營實況調查）",
     "折舊前：不扣折舊；產業數字也加回折舊率",
     "裝潢設備已含在啟動資金，再扣折舊會重複計算"),
    ("啟動資金", _NONE,
     "泛指開店前投入的資金，各家範圍不一（常見：裝潢設備、頂讓金或加盟金、押金、周轉金）",
     "開店前投入的全部資金，含周轉金；回本月數以它為目標",
     "周轉金至少要撐過養店期最深的累計虧損，見「養店期與回本」逐月表的累計欄"),
    ("回本月數", _ADJ,
     "投資回收期：啟動資金 ÷ 每月淨利",
     "逐月累計，加入養店期與養店期的虧損",
     "更接近實際；作者門市直接相除 13.5 個月，含養店期 20.1 個月"),
    ("經濟淨利", _ADJ,
     "會計利潤 − 機會成本（經濟學）",
     "老闆實拿 − 去上班的月薪 − 資金放 ETF（或定存）的報酬",
     "比較開店和不開店；分成回本前（累計）與回本後（每月）；未扣設備耗損；不影響結論"),
    ("養店期", _NONE,
     "泛指開店初期營業額未達穩定的期間",
     f"預設 {RAMP_DEFAULT_MONTHS} 個月，營業額為穩定期的 "
     f"{min(RAMP_DEFAULT):.0%}–{max(RAMP_DEFAULT):.0%}",
     "比例來自作者單一門市經驗；可調整"),
    ("SPLH 健康區間", _NONE,
     "SPLH ＝ 營業額 ÷ 總工時，業界常用，但沒有統一的健康標準",
     "依每家店自己的成本推算區間",
     "沒有統一標準，所以不套固定數字；只做參考，不影響結論"),
]


# ---------------------------------------------------------------------------
# 輸入
# ---------------------------------------------------------------------------

@dataclass
class Plan:
    industry: str = "餐館業"
    # A 營收
    weekday_ticket: float = 0.0
    weekday_customers: float = 0.0
    weekday_days: float = 0.0
    weekend_ticket: float = 0.0
    weekend_customers: float = 0.0
    weekend_days: float = 0.0
    # B 變動成本
    food_rate: float = 0.0
    packaging_rate: float = 0.0
    delivery_share: float = 0.0
    delivery_commission: float = 0.0
    tax_type: str = "小規模營業人（1%）"
    # C 人力
    ft_salaries: list[float] = field(default_factory=list)  # 正職（不含老闆）每人月薪
    pt_staff: list[tuple[float, float]] = field(default_factory=list)  # 兼職每人（時薪, 每週工時）
    owner_role: str = OWNER_ROLES[0]  # 不領薪水／領月薪
    owner_salary: float = 0.0  # 老闆領月薪時的月薪；算進人事成本，經濟淨利再加回
    owner_weekly_hours: float = 0.0  # 老闆不領薪水時的每週在店工時：算進總工時，不算進人事成本
    # D 固定費用
    rent: float = 0.0
    utilities: float = 0.0
    other_fixed: float = 0.0
    # E 投資
    capital: float = 0.0
    contract_years: float = 0.0
    owner_alt_wage: float = 0.0
    # F 養店期
    ramp: list[float] = field(default_factory=lambda: default_ramp(RAMP_DEFAULT_MONTHS))
    # 進階設定
    capital_rate: float = CAPITAL_RATE
    ft_multiplier: float = FT_MULTIPLIER
    pt_multiplier: float = PT_MULTIPLIER


# ---------------------------------------------------------------------------
# 輸出
# ---------------------------------------------------------------------------

@dataclass
class Check:
    name: str
    passed: bool
    detail: str


@dataclass
class Criterion:
    """判斷表的一項通過標準。status：通過／未通過／略過。"""
    name: str
    actual: str
    standard: str
    status: str


@dataclass
class CostGap:
    key: str
    name: str
    cost: float  # 每月金額
    ratio: float  # 本計畫比率
    bench_avg: float
    gap: float  # 本計畫 − 產業平均（百分點，小數）
    cost_reduction: float  # 回到產業平均需減少的成本（高於平均時才有意義）
    revenue_increase: float | None  # 或需增加的營業額；變動成本無此解法時為 None


@dataclass
class Result:
    revenue: float
    variable_rate: float
    cm_rate: float
    contribution: float
    labor_cost: float
    fixed_cost: float
    owner_paid: bool  # 老闆是否領月薪
    owner_salary_addback: float  # 經濟淨利加回的老闆月薪（不領薪水時為 0）
    owner_take: float  # 老闆每月實拿 ＝ 營業淨利（折舊前）＋ 老闆月薪
    owner_monthly_hours: float  # 老闆每月在店工時
    owner_hourly: float  # 開店時薪 ＝ 老闆每月實拿 ÷ 老闆每月在店工時（工時 0 時為 nan）
    alt_hourly: float  # 上班時薪 ＝ 去上班的月薪 ÷ 176（未填時為 nan）
    cash_profit: float
    cash_margin: float
    opportunity_cost: float
    economic_profit: float
    capital_return: float  # 啟動資金每月的機會成本報酬 ＝ 資金 × 年報酬率 ÷ 12
    pre_months: float  # 前期長度 ＝ 含養店期回本月數（無法回本時為 inf，沒有資金時為 0）
    pre_economic: float  # 前期（開店到回本）累計經濟淨利；無法回本時為 nan
    catch_up_months: float  # 開店累計贏過不開店的月數；追不上時為 inf
    stable_roi: float  # 回本後每年營業淨利（折舊前）÷ 啟動資金；沒有資金時為 nan
    breakeven_revenue: float
    margin_of_safety: float
    total_hours: float
    splh: float
    splh_breakeven: float
    splh_healthy: float
    splh_industry: float
    splh_strained: float
    splh_zone: str
    ramp_schedule: list[tuple[int, float, float, float]]  # (月, 營業額, 營業淨利（折舊前）, 累計)
    payback_months: float  # 含養店期
    stable_payback_months: float  # 不含養店期，僅供對照
    contract_months: float
    ratios: dict[str, float]
    cost_gaps: list[CostGap]
    sensitivity: list[tuple[str, float, float]]
    legal_checks: list[Check]
    criteria: list[Criterion]  # 判斷表三項通過標準
    verdict: str
    verdict_sentence: str  # 白話結論，例如「可行：三項檢查全部通過」
    risks: list[str]
    highlights: list[str]  # 重點摘要的三句白話重點，依計算結果產生
    payback_text: str  # 含養店期回本月數的顯示文字
    stable_payback_text: str  # 不含養店期回本月數的顯示文字
    missing_inputs: list[str]  # 主要欄位為 0（可能尚未填寫）的項目名稱
    owner_unpaid_caution: str  # 老闆不領薪水且有在店工時時的提醒（不影響結論）；無則為空字串
    splh_caution: str  # SPLH 門檻僅供參考的提醒（不影響結論）；無則為空字串


def _safe_div(a: float, b: float) -> float:
    return a / b if b else float("nan")


def fmt_money(x: float | None) -> str:
    """金額取整數、千分位；-0 顯示為 0，nan / inf 顯示為「—」。"""
    if x is None or not math.isfinite(x):
        return "—"
    return f"{round(x) or 0:,}"


def fmt_yuan(x: float | None) -> str:
    """金額加上「元」；無法計算時顯示「—」。"""
    s = fmt_money(x)
    return s if s == "—" else f"{s} 元"


def pct_text(x: float) -> str:
    return "—" if not math.isfinite(x) else f"{x:.1%}"


def fmt_months(x: float) -> str:
    """月數取一位小數；無法回本（inf）顯示「無法回本」，nan 顯示「—」。"""
    if math.isinf(x):
        return "無法回本"
    return "—" if math.isnan(x) else f"{x:,.1f} 個月"


NO_CAPITAL_TEXT = "沒有啟動資金，無需回本"


def validate(p: Plan) -> None:
    """檢查輸入：金額、人數、工時、比率都不可為負數，否則拋出 ValueError。"""
    numeric = {k: v for k, v in vars(p).items() if isinstance(v, (int, float))}
    bad = [k for k, v in numeric.items() if v < 0]
    bad += [f"ft_salaries[{i}]" for i, v in enumerate(p.ft_salaries) if v < 0]
    bad += [f"pt_staff[{i}]" for i, (w, h) in enumerate(p.pt_staff) if w < 0 or h < 0]
    bad += [f"ramp[{i}]" for i, v in enumerate(p.ramp) if v < 0]
    if bad:
        raise ValueError(f"以下欄位不可為負數：{', '.join(bad)}")


def pt_monthly_pay(wage: float, weekly_hours: float) -> float:
    """一位兼職每月薪資（不含法定負擔）＝ 時薪 × 每週工時 × 52 ÷ 12。"""
    return wage * weekly_hours * WEEKS_PER_MONTH


def payback_with_ramp(capital: float, revenue: float, cm_rate: float, fixed_cost: float,
                      ramp: list[float]) -> tuple[float, list[tuple[int, float, float, float]]]:
    """逐月累計營業淨利（折舊前），回傳累計達到啟動資金的月數（內插，四捨五入到小數一位）。

    無法回本時回傳 inf。另回傳養店期加第一個穩定月的逐月明細。
    """
    schedule = []
    cum = 0.0
    payback = None
    for m, share in enumerate(list(ramp) + [1.0], start=1):
        rev = revenue * share
        profit = rev * cm_rate - fixed_cost
        prev = cum
        cum += profit
        schedule.append((m, rev, profit, cum))
        if payback is None and prev < capital <= cum:
            payback = (m - 1) + (capital - prev) / profit
    if capital <= 0:
        return 0.0, schedule
    if payback is None:
        stable_profit = revenue * cm_rate - fixed_cost
        if stable_profit <= 0:
            return float("inf"), schedule
        # 第 len(ramp)+1 個月之後每月固定賺 stable_profit
        months_done = len(ramp) + 1
        payback = months_done + (capital - cum) / stable_profit
    return round(payback, 1), schedule


def _highlights(cash_profit: float, payback_months: float, contract_months: float,
                capital: float, splh: float, splh_zone: str, splh_breakeven: float,
                splh_healthy: float, splh_strained: float,
                cost_gaps: list[CostGap]) -> list[str]:
    """重點摘要的三句白話重點：獲利與回本、SPLH 區間、成本結構。"""
    # 第 1 句：穩定期營業淨利（折舊前）與含養店期回本月數，並與租約比較
    if cash_profit <= 0:
        s1 = (f"穩定期營業淨利（折舊前）每月 {fmt_money(cash_profit)} 元，營運不賺錢，"
              "累計營業淨利（折舊前）永遠追不上啟動資金，無法回本。")
    elif capital <= 0:
        s1 = f"穩定期營業淨利（折舊前）每月 {fmt_money(cash_profit)} 元；{NO_CAPITAL_TEXT}。"
    else:
        s1 = (f"穩定期營業淨利（折舊前）每月 {fmt_money(cash_profit)} 元，"
              f"含養店期約 {fmt_months(payback_months)}回本")
        if not contract_months:
            s1 += "；租約未填，無法和租約比較。"
        else:
            diff = contract_months - payback_months
            contract = f"{contract_months:,.0f} 個月租約"
            if diff > 0:
                s1 += f"，比 {contract}提早 {fmt_months(diff)}。"
            elif diff == 0:
                s1 += f"，剛好等於 {contract}，沒有緩衝。"
            else:
                s1 += f"，超過 {contract} {fmt_months(-diff)}，租約到期前回不了本。"

    # 第 2 句：SPLH 落在哪個區間，附上區間範圍
    if math.isnan(splh):
        s2 = "總工時為 0，無法計算 SPLH。"
    elif not math.isfinite(splh_breakeven):
        s2 = (f"每工時營業額（SPLH）{fmt_money(splh)} 元，落在「{SPLH_ZONES[0]}」區間："
              "變動成本已吃掉全部營業額（邊際貢獻 ≤ 0），賣越多虧越多，"
              "營業額再高也付不起固定成本。")
    else:
        ranges = {
            "虧損": f"低於損益平衡 {fmt_money(splh_breakeven)} 元",
            "獲利偏低": f"{fmt_money(splh_breakeven)}–{fmt_money(splh_healthy)} 元",
            "健康": f"{fmt_money(splh_healthy)}–{fmt_money(splh_strained)} 元",
            "人力吃緊": f"高於 {fmt_money(splh_strained)} 元",
        }
        meaning = {
            "虧損": "每工時營業額不足以支付成本",
            "獲利偏低": "會賺錢，但獲利率低於業界最低水準",
            "健康": "人力與營業額相稱",
            "人力吃緊": "人手可能撐不住預估營業額",
        }
        s2 = (f"每工時營業額（SPLH）{fmt_money(splh)} 元，落在「{splh_zone}」區間"
              f"（{ranges[splh_zone]}），{meaning[splh_zone]}。")

    # 第 3 句：高於產業平均最多的成本項目，以及是否被其他項目抵銷
    above = max(cost_gaps, key=lambda g: g.gap)
    below = min(cost_gaps, key=lambda g: g.gap)
    total = sum(g.gap for g in cost_gaps)
    total_text = (f"三項合計比產業平均{'高' if total > 0 else '低'} "
                  f"{abs(total) * 100:.1f} 個百分點")
    if above.gap <= 0:
        s3 = (f"三項成本率都不高於產業平均，其中{below.name}最低，"
              f"比平均低 {-below.gap * 100:.1f} 個百分點；{total_text}。")
    else:
        s3 = (f"成本結構中，{above.name}高出產業平均最多"
              f"（本計畫 {above.ratio:.1%}，平均 {above.bench_avg:.1%}，"
              f"高 {above.gap * 100:.1f} 個百分點）")
        if below.gap < 0:
            verb = "完全抵銷" if total <= 0 else "部分抵銷"
            s3 += (f"，但被{below.name}{verb}（低於平均 {-below.gap * 100:.1f} 個百分點），"
                   f"{total_text}。")
        else:
            s3 += f"，沒有其他項目低於平均可以抵銷，{total_text}。"
    return [s1, s2, s3]


def evaluate(p: Plan) -> Result:
    validate(p)
    bench = BENCHMARKS[p.industry]

    # 1. 月營業額（穩定期）
    revenue = (p.weekday_ticket * p.weekday_customers * p.weekday_days
               + p.weekend_ticket * p.weekend_customers * p.weekend_days)

    # 2. 邊際貢獻率
    tax_rate = TAX_RATES[p.tax_type]
    variable_rate = (p.food_rate + p.packaging_rate
                     + p.delivery_share * p.delivery_commission + tax_rate)
    cm_rate = 1 - variable_rate
    contribution = revenue * cm_rate

    # 3. 人事成本與固定成本（老闆領月薪時，月薪比照正職算進人事成本）
    if p.owner_role not in OWNER_ROLES:
        raise ValueError(f"老闆身分必須是：{'、'.join(OWNER_ROLES)}")
    owner_paid = p.owner_role == OWNER_ROLES[1]
    owner_salary = p.owner_salary if owner_paid else 0.0
    labor_cost = ((sum(p.ft_salaries) + owner_salary) * p.ft_multiplier
                  + sum(pt_monthly_pay(w, h) for w, h in p.pt_staff) * p.pt_multiplier)
    fixed_cost = labor_cost + p.rent + p.utilities + p.other_fixed

    # 4. 營業淨利（折舊前）、營業淨利率（折舊前）、經濟淨利
    cash_profit = contribution - fixed_cost
    cash_margin = _safe_div(cash_profit, revenue)
    capital_return = p.capital * p.capital_rate / 12
    opportunity_cost = p.owner_alt_wage + capital_return
    owner_take = cash_profit + owner_salary  # 只加回月薪，不含法定負擔
    economic_profit = owner_take - opportunity_cost

    # 開店時薪與上班時薪（只比較時間，不影響結論）
    owner_monthly_hours = (FT_MONTHLY_HOURS if owner_paid
                           else p.owner_weekly_hours * WEEKS_PER_MONTH)
    owner_hourly = _safe_div(owner_take, owner_monthly_hours)
    alt_hourly = _safe_div(p.owner_alt_wage, FT_MONTHLY_HOURS)

    # 5. 損益平衡與安全邊際
    breakeven_revenue = fixed_cost / cm_rate if cm_rate > 0 else float("inf")
    margin_of_safety = (_safe_div(revenue - breakeven_revenue, revenue)
                        if math.isfinite(breakeven_revenue) else float("nan"))

    # 6. SPLH 區間（以總工時計算）
    total_hours = (len(p.ft_salaries) * FT_MONTHLY_HOURS
                   + sum(h for _, h in p.pt_staff) * WEEKS_PER_MONTH + owner_monthly_hours)
    splh = _safe_div(revenue, total_hours)

    def revenue_for_margin(margin: float) -> float:
        """營業淨利率（折舊前）剛好等於 margin 時所需的營業額。"""
        return fixed_cost / (cm_rate - margin) if cm_rate > margin else float("inf")

    splh_breakeven = _safe_div(breakeven_revenue, total_hours)
    splh_healthy = _safe_div(revenue_for_margin(bench["pre_dep_margin"][1]), total_hours)
    splh_industry = _safe_div(revenue_for_margin(bench["pre_dep_margin"][0]), total_hours)
    splh_strained = _safe_div(_safe_div(labor_cost, total_hours), bench["labor"][1])

    loss, low, healthy, strained = SPLH_ZONES
    if math.isnan(splh):
        splh_zone = "—"
    elif not splh >= splh_breakeven:
        splh_zone = loss
    elif not splh >= splh_healthy:
        splh_zone = low
    elif splh > splh_strained:
        splh_zone = strained
    else:
        splh_zone = healthy

    # 7. 回本（含養店期）
    contract_months = p.contract_years * 12
    payback_months, ramp_schedule = payback_with_ramp(p.capital, revenue, cm_rate,
                                                      fixed_cost, p.ramp)
    stable_payback_months = (round(p.capital / cash_profit, 1) if cash_profit > 0
                             else float("inf"))
    no_capital = p.capital <= 0 and cash_profit > 0
    payback_text = NO_CAPITAL_TEXT if no_capital else fmt_months(payback_months)
    stable_payback_text = NO_CAPITAL_TEXT if no_capital else fmt_months(stable_payback_months)

    # 開店 vs 不開店：以回本月數分成前期（累計）與後期（每月）
    # 前期累計營業淨利剛好拿回啟動資金，資金本身的報酬為 0，所以前期經濟淨利
    # ＝ 月數 ×（老闆月薪 − 去上班月薪 − 資金每月報酬）；後期每月經濟淨利即 economic_profit
    pre_months = 0.0 if p.capital <= 0 else payback_months
    if math.isfinite(pre_months):
        pre_economic = pre_months * (owner_salary - p.owner_alt_wage - capital_return)
        if pre_economic >= 0:
            catch_up_months = pre_months  # 回本時已經不輸不開店
        elif economic_profit > 0:
            catch_up_months = round(pre_months - pre_economic / economic_profit, 1)
        else:
            catch_up_months = float("inf")
    else:
        pre_economic, catch_up_months = float("nan"), float("inf")
    stable_roi = _safe_div(cash_profit * 12, p.capital) if p.capital > 0 else float("nan")

    # 8. 成本結構
    food_total_rate = p.food_rate + p.packaging_rate
    ratios = {
        "food": food_total_rate,
        "labor": _safe_div(labor_cost, revenue),
        "rent": _safe_div(p.rent, revenue),
        "cash_margin": cash_margin,
    }
    cost_items = (
        # key, 名稱, 每月金額, 是否為固定成本（增加營業額可稀釋）
        ("food", "食材成本率（含包材）", revenue * food_total_rate, False),
        ("labor", "人事成本率", labor_cost, True),
        ("rent", "租金率", p.rent, True),
    )
    cost_gaps = []
    for key, name, cost, is_fixed in cost_items:
        avg = bench[key][0]
        cost_gaps.append(CostGap(
            key=key, name=name, cost=cost, ratio=ratios[key], bench_avg=avg,
            gap=ratios[key] - avg,
            cost_reduction=cost - revenue * avg,
            # 食材隨營業額等比例增加，增加營業額無法降低食材率，故不提供此解法
            revenue_increase=(cost / avg - revenue) if is_fixed else None,
        ))

    sensitivity = []
    scenarios = [("預估營業額", 1.0)] + [(f"營業額少 {d:.0%}", 1 - d) for d in SENSITIVITY_DROPS]
    for label, factor in scenarios:
        r = revenue * factor
        sensitivity.append((label, r, r * cm_rate - fixed_cost))

    # ---------------- 法規檢查（不影響結論） ----------------
    legal_checks: list[Check] = []
    # detail：未通過時寫成一句完整說明（誰、多少錢、低於多少），直接顯示在頁面上
    low_ft = [(i, s) for i, s in enumerate(p.ft_salaries, start=1) if s < MIN_MONTHLY_WAGE_2026]
    legal_checks.append(Check(
        "正職月薪不低於基本工資", not low_ft,
        (f"{'、'.join(f'正職 {i} 月薪 {s:,.0f} 元' for i, s in low_ft)}，"
         f"低於 2026 年基本工資月薪 {MIN_MONTHLY_WAGE_2026:,} 元") if low_ft
        else f"2026 年基本工資月薪 {MIN_MONTHLY_WAGE_2026:,} 元"))
    # 老闆不是勞工，不適用基本工資，故老闆月薪不檢查
    low_pt = [(i, w) for i, (w, h) in enumerate(p.pt_staff, start=1)
              if h and w < MIN_HOURLY_WAGE_2026]
    if any(h for _, h in p.pt_staff):
        legal_checks.append(Check(
            "兼職時薪不低於基本時薪", not low_pt,
            (f"{'、'.join(f'兼職 {i} 時薪 {w:,.0f} 元' for i, w in low_pt)}，"
             f"低於 2026 年基本時薪 {MIN_HOURLY_WAGE_2026} 元") if low_pt
            else f"2026 年基本時薪 {MIN_HOURLY_WAGE_2026} 元"))

    # ---------------- 判斷表：三項通過標準 ----------------
    # 結論規則：第 1 項未通過 → 不可行；第 1 項通過、第 2 項未通過 → 不建議；
    # 只有第 3 項未通過 → 可行，但獲利偏低；全部通過（第 2 項可略過）→ 可行
    min_margin = bench["pre_dep_margin"][1]
    profit_ok = cash_profit > 0
    payback_ok = (None if not contract_months
                  else payback_months <= contract_months)  # None = 略過
    margin_ok = cash_margin >= min_margin  # nan 時為 False

    def status(ok: bool | None) -> str:
        return "略過" if ok is None else ("通過" if ok else "未通過")

    criteria = [
        Criterion("① 營運是否賺錢", f"穩定期營業淨利（折舊前）{fmt_money(cash_profit)} 元／月",
                  "大於 0 元", status(profit_ok)),
        Criterion("② 能否在租約內回本",
                  payback_text if no_capital else f"含養店期回本 {payback_text}",
                  (f"不超過租約 {contract_months:,.0f} 個月" if contract_months
                   else "租約未填"), status(payback_ok)),
        Criterion("③ 獲利是否達業界水準", f"營業淨利率（折舊前）{pct_text(cash_margin)}",
                  f"至少 {min_margin:.1%}（{p.industry}歷年最低值）",
                  status(margin_ok)),
    ]
    not_viable, not_advised, low_profit, viable = VERDICTS
    if not profit_ok:
        verdict = not_viable
        verdict_sentence = f"{not_viable}：營運不賺錢，穩定期營業淨利（折舊前）未大於 0"
    elif payback_ok is False:
        verdict = not_advised
        verdict_sentence = (f"{not_advised}：無法在租約內回本（含養店期回本 {payback_text}，"
                            f"租約 {contract_months:,.0f} 個月）")
    elif not margin_ok:
        verdict = low_profit
        verdict_sentence = f"{low_profit}：營運賺錢" + (
            "、能在租約內回本" if payback_ok else "") + "，但營業淨利率（折舊前）未達業界水準"
    else:
        verdict = viable
        verdict_sentence = (f"{viable}：三項檢查全部通過" if payback_ok
                            else f"{viable}：其餘檢查全部通過（租約未填，回本檢查略過）")

    # ---------------- 風險說明（只說明，不影響結論） ----------------
    risks: list[str] = []
    for g in cost_gaps:
        if g.gap > 0:
            text = (f"{g.name}高於產業平均：本計畫 {g.ratio:.1%}，產業平均 {g.bench_avg:.1%}"
                    f"（{g.gap * 100:+.1f} 個百分點）。回到產業平均需每月減少成本 "
                    f"{fmt_money(g.cost_reduction)} 元")
            if g.revenue_increase is not None:
                text += f"，或增加營業額 {fmt_money(g.revenue_increase)} 元"
            risks.append(text + "。")
    if margin_of_safety < MOS_THRESHOLD or math.isnan(margin_of_safety):
        mos = "—" if math.isnan(margin_of_safety) else f"{margin_of_safety:.1%}"
        risks.append(f"安全邊際偏低：{mos}，低於 {MOS_THRESHOLD:.0%}。")
    for label, _, profit in sensitivity[1:]:
        risks.append(f"{label} 時，每月營業淨利（折舊前）為 {fmt_money(profit)} 元。")
    if splh_zone == strained:
        risks.append(f"SPLH 進入人力吃緊區：{fmt_money(splh)} 元，高於上限 {fmt_money(splh_strained)} 元，"
                     "人手可能不足以支撐預估營業額。")
    if economic_profit < 0:
        risks.append(f"經濟淨利為負：每月 {fmt_money(economic_profit)} 元，"
                     "老闆開店每月實拿的錢，扣除去上班的月薪與資金放 ETF（或定存）的報酬後為負，不如不開店。")

    # ---------------- 老闆不領薪水的提醒（只提醒，不影響結論） ----------------
    # 營業淨利包含老闆無償的勞動，和產業（多數有支薪的管理人力）比較會偏高；
    # SPLH 的「人力吃緊上限」以人事成本推算，老闆工時沒有對應的人事成本，門檻會偏低
    owner_unpaid_caution = splh_caution = ""
    if not owner_paid and owner_monthly_hours == 0 and revenue > 0:
        owner_unpaid_caution = (
            "老闆不領薪水：若老闆有在店裡工作，營業淨利（折舊前）包含老闆無償的勞動，"
            "營業淨利率和產業比較會偏高。請在「C 人力」填寫老闆每週在店工時，系統會估算影響。"
            "此提醒不影響結論。")
    elif not owner_paid and owner_monthly_hours > 0 and revenue > 0:
        imputed_wage = owner_monthly_hours * MIN_HOURLY_WAGE_2026 * p.ft_multiplier
        adjusted_margin = (cash_profit - imputed_wage) / revenue
        owner_unpaid_caution = (
            f"老闆不領薪水：營業淨利（折舊前）包含老闆每月約 {owner_monthly_hours:,.0f} 小時的無償勞動，"
            "營業淨利率和產業比較會偏高，第 ③ 項請保守看待。若改以基本時薪"
            f" {MIN_HOURLY_WAGE_2026} 元請人做這些工時（含法定負擔），每月約 {fmt_yuan(imputed_wage)}，"
            f"營業淨利率會降為 {pct_text(adjusted_margin)}。此提醒不影響結論。")
        splh_caution = ("老闆不領薪水：老闆工時算進總工時，但沒有對應的人事成本，"
                        "「人力吃緊上限」會偏低，僅供參考。")

    return Result(
        revenue=revenue, variable_rate=variable_rate, cm_rate=cm_rate,
        contribution=contribution, labor_cost=labor_cost, fixed_cost=fixed_cost,
        owner_paid=owner_paid, owner_salary_addback=owner_salary, owner_take=owner_take,
        owner_monthly_hours=owner_monthly_hours, owner_hourly=owner_hourly,
        alt_hourly=alt_hourly,
        cash_profit=cash_profit, cash_margin=cash_margin, opportunity_cost=opportunity_cost,
        economic_profit=economic_profit, capital_return=capital_return, pre_months=pre_months,
        pre_economic=pre_economic, catch_up_months=catch_up_months, stable_roi=stable_roi,
        breakeven_revenue=breakeven_revenue,
        margin_of_safety=margin_of_safety, total_hours=total_hours, splh=splh,
        splh_breakeven=splh_breakeven, splh_healthy=splh_healthy,
        splh_industry=splh_industry, splh_strained=splh_strained, splh_zone=splh_zone,
        ramp_schedule=ramp_schedule, payback_months=payback_months,
        stable_payback_months=stable_payback_months, contract_months=contract_months,
        ratios=ratios, cost_gaps=cost_gaps, sensitivity=sensitivity,
        legal_checks=legal_checks, criteria=criteria, verdict=verdict,
        verdict_sentence=verdict_sentence, risks=risks,
        highlights=_highlights(cash_profit, payback_months, contract_months, p.capital, splh,
                               splh_zone, splh_breakeven, splh_healthy, splh_strained,
                               cost_gaps),
        payback_text=payback_text, stable_payback_text=stable_payback_text,
        missing_inputs=[name for name, value in (("食材成本率", p.food_rate),
                                                 ("人事（員工薪資）", labor_cost),
                                                 ("月租金", p.rent),
                                                 ("啟動資金", p.capital),
                                                 ("租約年限", p.contract_years)) if value == 0],
        owner_unpaid_caution=owner_unpaid_caution, splh_caution=splh_caution,
    )


# ---------------------------------------------------------------------------
# 計算明細：把畫面上的主要數字拆成算式（金額與畫面其他地方用同一套四捨五入）
# ---------------------------------------------------------------------------

def _num(x: float) -> str:
    """輸入值顯示：千分位，最多兩位小數，去掉多餘的 0。"""
    return f"{x:,.2f}".rstrip("0").rstrip(".")


def _rate(x: float) -> str:
    """比率顯示：最多兩位小數，去掉多餘的 0（35.75%、1.5%、33%）。"""
    return _num(x * 100) + "%"


def open_vs_not(p: Plan, r: Result) -> tuple[str, list[tuple[str, float, float]], str]:
    """開店 vs 不開店（去上班＋資金放 ETF 或定存），以回本月數分成前期與後期。

    回傳（一句結論, 表格列 [(項目, 前期累計, 後期每月)], 資金報酬率說明）。
    無法回本時表格為空。
    """
    T = r.pre_months
    if not math.isfinite(T):
        return ("營運不賺錢、無法回本，開店追不上不開店。", [], "")
    if p.capital <= 0:
        headline = (f"沒有啟動資金：每月經濟淨利 {fmt_yuan(r.economic_profit)}，"
                    + ("開店比不開店划算。" if r.economic_profit > 0 else "開店不如不開店。"))
    elif not math.isfinite(r.catch_up_months):
        headline = (f"回本後每月經濟淨利 {fmt_yuan(r.economic_profit)}，不大於 0，"
                    "開店一直追不上「不開店：去上班＋資金放 ETF（或定存）」。")
    elif r.catch_up_months <= T:
        headline = f"回本（第 {fmt_months(T)}）時，開店就已經不輸給不開店。"
    else:
        headline = (f"開店要到第 **{fmt_months(r.catch_up_months)}**，累積的錢才贏過"
                    f"「不開店：去上班＋資金放 ETF（或定存）」；回本在第 {fmt_months(T)}。")
    rows = [
        ("營業淨利（折舊前）", p.capital if p.capital > 0 else 0.0, r.cash_profit),
        ("− 拿回啟動資金", -p.capital if p.capital > 0 else 0.0, 0.0),
    ]
    if r.owner_paid:
        rows.append(("＋ 老闆月薪", r.owner_salary_addback * T, r.owner_salary_addback))
    rows += [
        ("− 去上班的月薪", -p.owner_alt_wage * T, -p.owner_alt_wage),
        ("− 資金放 ETF（或定存）的報酬", -r.capital_return * T, -r.capital_return),
        ("＝ 經濟淨利", r.pre_economic, r.economic_profit),
    ]
    roi = ""
    if p.capital > 0:
        roi = (f"資金報酬率：前期開店剛好拿回本金，報酬 0%；同期間資金放 ETF（或定存）約 "
               f"{p.capital_rate * T / 12:.1%}。後期開店每年營業淨利約為啟動資金的 "
               f"{r.stable_roi:.0%}，ETF（或定存）為每年 {p.capital_rate:.1%}。")
    return headline, rows, roi


def calculation_details(p: Plan, r: Result) -> list[tuple[str, list[str]]]:
    """回傳 [(區塊標題, [每一行算式])]，供畫面「計算明細」逐項顯示。"""
    bench = BENCHMARKS[p.industry]
    rev = r.revenue
    sections = []

    sections.append(("營業額", [
        f"平日：{_num(p.weekday_ticket)} 元 × {_num(p.weekday_customers)} 人 × "
        f"{_num(p.weekday_days)} 天 = {fmt_yuan(p.weekday_ticket * p.weekday_customers * p.weekday_days)}",
        f"假日：{_num(p.weekend_ticket)} 元 × {_num(p.weekend_customers)} 人 × "
        f"{_num(p.weekend_days)} 天 = {fmt_yuan(p.weekend_ticket * p.weekend_customers * p.weekend_days)}",
        f"合計：{fmt_yuan(rev)}",
    ]))

    tax_rate = TAX_RATES[p.tax_type]
    sections.append(("變動成本", [
        f"食材：{fmt_yuan(rev)} × {_rate(p.food_rate)} = {fmt_yuan(rev * p.food_rate)}",
        f"包材：{fmt_yuan(rev)} × {_rate(p.packaging_rate)} = {fmt_yuan(rev * p.packaging_rate)}",
        f"外送抽成：{fmt_yuan(rev)} × 外送占比 {_rate(p.delivery_share)} × 抽成 "
        f"{_rate(p.delivery_commission)} = {fmt_yuan(rev * p.delivery_share * p.delivery_commission)}",
        f"營業稅：{fmt_yuan(rev)} × {_rate(tax_rate)} = {fmt_yuan(rev * tax_rate)}",
        f"合計：{fmt_yuan(rev * r.variable_rate)}（變動成本率 {_rate(round(r.variable_rate, 6))}，"
        f"邊際貢獻率 {r.cm_rate:.2%}）",
    ]))

    labor = []
    if r.owner_paid:
        labor.append(f"老闆：{_num(p.owner_salary)} 元 × {p.ft_multiplier:.2f} = "
                     f"{fmt_yuan(p.owner_salary * p.ft_multiplier)}")
    labor += [f"正職 {i}：{_num(s)} 元 × {p.ft_multiplier:.2f} = {fmt_yuan(s * p.ft_multiplier)}"
              for i, s in enumerate(p.ft_salaries, start=1)]
    labor += [f"兼職 {i}：時薪 {_num(w)} 元 × 每週 {_num(h)} 小時 × {WEEKS_PER_MONTH:.2f} 週 × "
              f"{p.pt_multiplier:.2f} = {fmt_yuan(pt_monthly_pay(w, h) * p.pt_multiplier)}"
              for i, (w, h) in enumerate(p.pt_staff, start=1) if w or h]
    if not labor:
        labor.append("沒有員工")
    labor.append(f"合計：{fmt_yuan(r.labor_cost)}（倍數為雇主法定負擔，見系統假設與資料來源）")
    sections.append(("人事", labor))

    sections.append(("固定成本", [
        f"人事：{fmt_yuan(r.labor_cost)}",
        f"租金：{fmt_yuan(p.rent)}",
        f"水電瓦斯：{fmt_yuan(p.utilities)}",
        f"其他固定費用：{fmt_yuan(p.other_fixed)}",
        f"合計：{fmt_yuan(r.fixed_cost)}",
        f"營業淨利（折舊前）＝ 營業額 {fmt_yuan(rev)} − 變動成本 {fmt_yuan(rev * r.variable_rate)}"
        f" − 固定成本 {fmt_yuan(r.fixed_cost)} = {fmt_yuan(r.cash_profit)}",
    ]))

    opportunity = [
        f"老闆去上班的月薪：{fmt_yuan(p.owner_alt_wage)}",
        f"資金報酬（不開店改放 ETF 或定存）：啟動資金 {fmt_yuan(p.capital)} × 年報酬率 "
        f"{_rate(p.capital_rate)} ÷ 12 = {fmt_yuan(r.capital_return)}",
    ]
    if r.owner_paid:
        opportunity += [
            f"老闆領的薪水（加回）：{fmt_yuan(r.owner_salary_addback)}（只加回月薪，不含法定負擔）",
            f"合計：{fmt_yuan(r.opportunity_cost)}；經濟淨利 ＝ 營業淨利 {fmt_yuan(r.cash_profit)} ＋ "
            f"老闆月薪 {fmt_yuan(r.owner_salary_addback)} − 機會成本 {fmt_yuan(r.opportunity_cost)}"
            f" = {fmt_yuan(r.economic_profit)}",
        ]
    else:
        opportunity.append(
            f"合計：{fmt_yuan(r.opportunity_cost)}；經濟淨利 ＝ {fmt_yuan(r.cash_profit)} − "
            f"{fmt_yuan(r.opportunity_cost)} = {fmt_yuan(r.economic_profit)}")
    if r.owner_monthly_hours:
        opportunity.append(
            f"開店時薪 ＝ 老闆每月實拿 {fmt_yuan(r.owner_take)} ÷ {_num(r.owner_monthly_hours)} 小時"
            f" = {fmt_yuan(r.owner_hourly)}")
        if p.owner_alt_wage:
            opportunity.append(
                f"上班時薪 ＝ {fmt_yuan(p.owner_alt_wage)} ÷ {FT_MONTHLY_HOURS} 小時"
                f" = {fmt_yuan(r.alt_hourly)}")
    sections.append(("機會成本", opportunity))

    h = r.total_hours
    hours = f"{_num(h)} 小時"
    lo_margin, avg_margin = bench["pre_dep_margin"][1], bench["pre_dep_margin"][0]
    pt_hours = sum(h for _, h in p.pt_staff) * WEEKS_PER_MONTH
    owner_part = (f"老闆（領月薪）{FT_MONTHLY_HOURS} 小時" if r.owner_paid
                  else f"老闆每週 {_num(p.owner_weekly_hours)} 小時 × {WEEKS_PER_MONTH:.2f} 週")
    splh = [
        f"總工時：正職 {len(p.ft_salaries)} 人 × {FT_MONTHLY_HOURS} 小時 + 兼職 {len(p.pt_staff)} 人"
        f"每週合計 {_num(sum(h for _, h in p.pt_staff))} 小時 × {WEEKS_PER_MONTH:.2f} 週"
        f"（{_num(pt_hours)} 小時）+ {owner_part} = {hours}",
    ]
    if not h:
        splh.append("總工時為 0，無法計算 SPLH。")
    else:
        splh += [
            f"本計畫 SPLH ＝ 營業額 {fmt_yuan(rev)} ÷ {hours} = {fmt_yuan(r.splh)}",
            f"損益平衡 SPLH ＝ 固定成本 {fmt_yuan(r.fixed_cost)} ÷ 邊際貢獻率 {r.cm_rate:.2%}"
            f" ÷ {hours} = {fmt_yuan(r.splh_breakeven)}",
            f"健康下限 ＝ 固定成本 {fmt_yuan(r.fixed_cost)} ÷（邊際貢獻率 {r.cm_rate:.2%} − "
            f"{INDUSTRY_MARGIN_NAME}歷年最低 {lo_margin:.2%}）÷ {hours} = {fmt_yuan(r.splh_healthy)}",
            f"產業平均水準 ＝ 固定成本 {fmt_yuan(r.fixed_cost)} ÷（邊際貢獻率 {r.cm_rate:.2%} − "
            f"{INDUSTRY_MARGIN_NAME}平均 {avg_margin:.2%}）÷ {hours} = {fmt_yuan(r.splh_industry)}",
            f"人力吃緊上限 ＝ 人事 {fmt_yuan(r.labor_cost)} ÷ {hours} ÷ 產業人事成本率歷年最低 "
            f"{bench['labor'][1]:.2%} = {fmt_yuan(r.splh_strained)}",
        ]
    sections.append(("SPLH 四個門檻", splh))
    return sections


# ---------------------------------------------------------------------------
# 範例：作者經營的早午餐加盟門市（2025/04–2026/03 實際數字，作為回測）
# 未列出的欄位使用 Plan 預設值
# ---------------------------------------------------------------------------

EXAMPLE_STORE = {
    "industry": "餐館業",
    "weekday_ticket": 146, "weekday_customers": 104, "weekday_days": 14,
    "weekend_ticket": 190, "weekend_customers": 122, "weekend_days": 8.5,
    "food_rate": 0.3575, "packaging_rate": 0.015,
    "delivery_share": 0.045, "delivery_commission": 0.33,
    "tax_type": "小規模營業人（1%）",
    "owner_role": "領月薪", "owner_salary": 45_000,  # 老闆本人在店內領月薪
    "ft_salaries": [42_000],  # 正職（不含老闆）
    "pt_staff": [(200, 17), (200, 8)],  # 兼職 A、B：時薪 200 元，每週 17、8 小時
    "rent": 33_000, "utilities": 12_217, "other_fixed": 4_500,
    "capital": 900_000, "contract_years": 3, "owner_alt_wage": 48_000,
}

# ---------------------------------------------------------------------------
# 案例清單：畫面「案例」選單的選項。新增案例時，在上方定義一個 dict（欄位同 Plan，
# 未列出的欄位使用 Plan 預設值），再加到這裡即可。
# ---------------------------------------------------------------------------

CASES: dict[str, dict] = {
    "作者門市（2025/04–2026/03）": EXAMPLE_STORE,
}
