"""網頁底部 CTA 區塊：依結論挑選項目、把這次的試算數字帶入文案。

不含 Streamlit，方便測試；設定在 monetization.json。
計算與結論只來自 engine，本模組不改變任何試算結果。
"""
import json
import math
from dataclasses import dataclass
from pathlib import Path

from engine import Result, fmt_money, fmt_months, pct_text

CONFIG_PATH = Path(__file__).with_name("monetization.json")


@dataclass
class Offer:
    key: str
    tier: str
    title: str
    url: str  # 空字串代表連結尚未設定


@dataclass
class CTA:
    message: str
    primary: Offer | None
    secondary: Offer | None


def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def placeholders(r: Result, config: dict) -> dict:
    """文案可用的變數，數字格式與網頁其他地方一致。"""
    one_pct = r.revenue * 0.01  # 食材成本率降 1 個百分點，營業淨利增加的金額
    contract = f"{r.contract_months:,.0f} 個月"
    if math.isfinite(r.payback_months):
        payback_clause = f"含養店期要 {fmt_months(r.payback_months)}才回本，超過租約 {contract}"
    else:
        payback_clause = f"含養店期在租約 {contract}內無法回本"
    return {
        "cash_profit": fmt_money(r.cash_profit),
        "cash_margin": pct_text(r.cash_margin),
        "revenue_1pct": fmt_money(one_pct),
        "revenue_1pct_year": fmt_money(one_pct * 12),
        "payback_clause": payback_clause,
        "weekly_slots": config.get("b0_weekly_slots", ""),
    }


def _offer(key: str | None, config: dict, values: dict, source: str,
           preview: bool) -> Offer | None:
    if not key:
        return None
    raw = config["offers"][key]
    url = raw.get("url", "").format(source=source)
    if not url and not preview:
        return None
    return Offer(key, raw.get("tier", ""), raw["title"].format(**values), url)


def build_cta(r: Result, config: dict, preview: bool = False) -> CTA | None:
    """依這次的結論組出 CTA；沒有任何可顯示的項目時回傳 None（整個區塊不顯示）。"""
    rule = config.get("by_verdict", {}).get(r.verdict)
    if not rule:
        return None
    values = placeholders(r, config)
    source = config.get("verdict_codes", {}).get(r.verdict, "")
    primary = _offer(rule.get("primary"), config, values, source, preview)
    secondary = _offer(rule.get("secondary"), config, values, source, preview)
    if primary is None and secondary is None:
        return None
    return CTA(rule["message"].format(**values), primary, secondary)
