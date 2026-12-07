"""Money: bank accounts, cards and Robinhood, read through Plaid and kept only
on this server.

Read-only by construction (`plaid.py`), polled rather than called back
(`jobs.py`), and every answer passes the privacy gate (`privacy.py`). The plan
behind it is the Money doc's Scoping, Design, Sorting and privacy, and Build
tabs.

`boot()` is called by `server/main.py` at startup rather than at import, as
career's and trip's are: importing a module should not create a database.
"""

from apps.money.db import boot
from apps.money.routes import api_router

API_ROUTERS = (api_router,)

__all__ = ["API_ROUTERS", "api_router", "boot"]
