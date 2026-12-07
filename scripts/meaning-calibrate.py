"""How close is close enough, measured on the live index (server/meaning.py).

THRESHOLD and BAND for Gemini were set on Oct 25 from nine queries against the
live index; LOCAL_THRESHOLD and LOCAL_BAND are the on-server embedder's. This
brings the index up to date with whichever embedder is set, then prints, for
the same nine queries, the eight best scores with what they are, and where the
current floor and band would cut. On Gemini's public-only index, three of the
nine had nothing to find ("jazz show", "fancy sushi counter" and nonsense). The
on-server index has the trip's jazz clubs and the saved sushi counters, so there
only the nonsense query should show nothing, and the rest their few real matches
(Nov 19).

Read-only apart from the index itself, which the app would build the same way.
Run in the container, as the app's user:

    cd <app-dir> && docker exec -i -u 99:100 super-app python - < scripts/meaning-calibrate.py
"""

from core import llm
from server import meaning

QUERIES = ["taco place in Roma", "the frida museums", "something with salmon and rice", "mezcal bar",
           "an italian spot", "cookies", "jazz show", "fancy sushi counter", "qwzx blorp vantle"]

config = llm.LLMConfig.from_env()
backend = llm.embed_backend(config)
local = backend == "local"
floor, band = (meaning.LOCAL_THRESHOLD, meaning.LOCAL_BAND) if local else (meaning.THRESHOLD, meaning.BAND)
print("embedder: {}  floor {}  band {}".format(backend, floor, band))
print("index:", meaning.refresh(config))

conn = meaning._connect()
rows = conn.execute("SELECT section, title, vector FROM things").fetchall()
conn.close()
for query in QUERIES:
    q = llm.embed(["task: search result | query: {}".format(query)], config)[0]
    scored = sorted(((sum(a * b for a, b in zip(q, meaning._unpack(v))), s, t) for s, t, v in rows), reverse=True)
    cutoff = max(floor, scored[0][0] - band)
    kept = sum(1 for s in scored if s[0] >= cutoff)
    print("\n{!r}: best {:.3f}, median {:.3f}, {} kept".format(query, scored[0][0], scored[len(scored) // 2][0], kept))
    for score, section, title in scored[:8]:
        print("   {} {:.3f}  {:<8} {}".format("+" if score >= cutoff else " ", score, section, title[:60]))
