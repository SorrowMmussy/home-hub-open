"""Trading module for Home Hub: a polite spider for market news and scheduled events, and paper
trading signals (sleeves, risk layer, paper ledger, alert outbox, backtests; CLI only).

The core finds it through the ``homehub.modules`` entry point (``trading``) and calls
:func:`register`. Paper only: IBKR is used for read-only market data, no order is ever placed.
"""

from pathlib import Path

from fastapi import FastAPI
from homehub.modules import ModuleContext, ModuleSpec

from homehub_trading.api import router
from homehub_trading.config import TradingConfig
from homehub_trading.contrarian import store as contrarian_store  # sleeve D: tables and guard
from homehub_trading.contrarian.api import router as contrarian_router
from homehub_trading.runner import run_spider

__version__ = "0.1.0"

MIGRATIONS = Path(__file__).parent / "migrations" / "versions"
__all__ = ["MIGRATIONS", "contrarian_store", "register"]


def register(app: FastAPI, ctx: ModuleContext) -> Path:
    """Mount the routers at ``/api/trading`` (the spider) and ``/api/trading/contrarian``
    (sleeve D) and return the module's Alembic versions folder.

    ``app.state.trading_runner`` (``force -> object``) runs the spider for
    ``POST /api/trading/spider/run``; tests replace it.

    Declared ``grant`` / ``none``: one data set, the owner's. The core gate answers every route
    403 to a person the owner has not ticked Trading for; a ticked person gets full access.
    """
    ctx.declare(ModuleSpec(access="grant", spaces="none"))
    config = TradingConfig.from_env()
    app.state.trading_config = config
    if not hasattr(app.state, "trading_runner"):
        app.state.trading_runner = lambda force: run_spider(
            ctx.session_factory, config, force=force
        )
    app.include_router(router)
    app.include_router(contrarian_router)  # sleeve D: /api/trading/contrarian
    return MIGRATIONS
