"""MVP strategies (doc 02 §3.3)."""

from tradex_quant.strategies.mean_reversion import PullbackMeanReversion
from tradex_quant.strategies.trend_rotation import TrendRotation

__all__ = ["REGISTRY", "PullbackMeanReversion", "TrendRotation"]

REGISTRY = {TrendRotation.id: TrendRotation, PullbackMeanReversion.id: PullbackMeanReversion}
