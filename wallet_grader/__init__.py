"""solana-copytrade-wallet-grader: grade whether copying a Solana wallet is likely to work.

Read-only. Public data only. No keys, no signing, no trading.
"""

from .analysis import grade_wallet, parse_delay
from .model import Trade

__all__ = ["grade_wallet", "parse_delay", "Trade"]
__version__ = "0.1.0"
