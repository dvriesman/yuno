"""Kubo Market payment routing analysis & simulation engine.

Two capabilities, sharing one auth-rate primitive (``rates.auth_rate_by``):

* :mod:`routing_analyzer.analyzer` (CR1) — historical routing performance:
  authorization rates by segment, best processor per segment, and a
  "missed opportunity" revenue analysis.
* :mod:`routing_analyzer.simulator` (CR2) — apply a routing configuration to
  historical data and compare simulated vs. actual auth rate and approved volume.
* :mod:`routing_analyzer.recommender` (Stretch Goal 1) — auto-generate an optimal
  routing configuration from history and quantify the expected improvement.
"""

from routing_analyzer.analyzer import RoutingAnalyzer
from routing_analyzer.recommender import RoutingRecommender
from routing_analyzer.simulator import RoutingSimulator

__all__ = ["RoutingAnalyzer", "RoutingSimulator", "RoutingRecommender"]
