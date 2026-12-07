"""The trip section: a trip planned in Notion, checked here.

**Notion stays the canonical copy.** This section reads the trip's Itinerary
and Places databases, works out what is unbooked and how urgently, and checks
every stop against the place's recorded opening hours. It does not write back.
Research — re-verifying hours, finding events — builds on the same snapshot.

`boot()` is called by `server/main.py` at startup rather than at import, as
career's is: importing a module should not create a database.
"""

from apps.trip.db import boot
from apps.trip.routes import api_router

API_ROUTERS = (api_router,)

__all__ = ["API_ROUTERS", "api_router", "boot"]
