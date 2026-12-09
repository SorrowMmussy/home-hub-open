"""Trading costs (always on): IBKR-like commissions plus slippage.

- US stocks and US ETFs: $0.0035 a share, at least $0.35, at most 1 % of the trade value
  (IBKR Pro tiered, before exchange and regulatory fees, which are tiny for small orders).
- UCITS ETFs on the London Stock Exchange: a fixed fee, default EUR 3 a trade.
- Slippage: every fill is 0.05 % worse than the reference price (buys higher, sells lower).
"""

from homehub_trading.data.protocol import Instrument
from homehub_trading.settings import CostModel


def commission_eur(
    inst: Instrument, qty: float, price: float, costs: CostModel, usd_per_eur: float
) -> float:
    """Commission of one fill in EUR. ``price`` is in the instrument's currency."""
    if qty <= 0:
        return 0.0
    if not inst.is_us:
        return costs.etf_fee_eur
    value_usd = qty * price
    fee = max(costs.min_usd, costs.per_share_usd * qty)
    fee = min(fee, costs.max_pct * value_usd)
    return fee / usd_per_eur


def fill_price(price: float, buy: bool, costs: CostModel) -> float:
    return price * (1 + costs.slippage) if buy else price * (1 - costs.slippage)


def round_trip_pct(
    inst: Instrument, value_eur: float, price: float, costs: CostModel, usd_per_eur: float
) -> float:
    """Costs of buying and selling ``value_eur`` as a share of it (for reports and sizing)."""
    if value_eur <= 0 or price <= 0:
        return 0.0
    qty = value_eur * usd_per_eur / price if inst.is_us else value_eur / price
    fees = 2 * commission_eur(inst, qty, price, costs, usd_per_eur)
    return fees / value_eur + 2 * costs.slippage
