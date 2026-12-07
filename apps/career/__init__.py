"""The career section: résumé ground truth, tailoring, and job research.

Imported as a package under `apps.` rather than added to `sys.path` the way
dining, kitchen and city are. Those three predate the merge and each owns a
top-level name — which is why `apps/city/app.py` had to become `city.py`, since
dining's package is also called `app`. A new section has no such history and
adds no fourth name for a fifth to collide with.

`boot()` is called by `server/main.py` at startup rather than at import here:
importing a module should not create a database, and the test suite imports
this package constantly.
"""

from apps.career.db import boot
from apps.career.routes import api_router

API_ROUTERS = (api_router,)

__all__ = ["API_ROUTERS", "api_router", "boot"]
