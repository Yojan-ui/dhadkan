"""The demo clips' scores, worked out while the container image is built (Dockerfile).

A small host (Render's free plan: a tenth of a processor) needs about 20 seconds to score one reading of 12 machines,
so after every start the first 15 readings alone took 5 minutes. The clips it replays ship with the image and a
recording's score never changes, so the build scores each one once, with the same models and the same code
(sim.Cluster.hear), and the server starts with the results. Demo mode's bearing is not in here.

Only a small server (DHADKAN_LOW_MEM=1) reads the file. If it is missing, or was made with other models or code, every
clip is scored when it is first played, as before.

    python -m server.clip_scores     # write the file
"""

import gzip
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from edge.config import MACHINE_TYPES, MODELS, ROOT

if TYPE_CHECKING:
    from .sim import Cluster

FILE = ROOT / "clip_scores.json.gz"
Key = tuple[str, str, str]  # source, clip, mode: sim.Cluster.clip_key


def made_with() -> str:
    """The models and the code that decide a score. Another value: the file is out of date."""
    files = [p for t in MACHINE_TYPES for p in ((MODELS / t).glob("m*.*"))]
    files += [*(ROOT / "edge").glob("*.py"), *(ROOT / "server" / f for f in ("app.py", "brain.py", "sim.py"))]
    h = hashlib.sha256()
    for f in sorted(files):
        if f.suffix != ".keras":  # the training copy: not in the image, and not what scores
            h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()


def load(path: Path | None = None) -> tuple[dict[Key, dict[str, Any]], dict[Key, str]]:
    """(scores, views) by clip; both empty when there is no file that fits."""
    try:
        got = json.loads(gzip.decompress((path or FILE).read_bytes()))
        if got["made_with"] != made_with():
            print("note: the clip scores are from other models or code; clips are scored as they play")
            return {}, {}
        scores, views = {}, {}
        for *key, r, view in got["clips"]:
            quality, row = r["measured"]
            r["measured"] = (quality, np.array(row, dtype=np.float64))
            scores[tuple(key)], views[tuple(key)] = r, view
        return scores, views
    except FileNotFoundError:
        return {}, {}
    except Exception as e:  # never a reason not to start
        print(f"note: clip scores not read ({type(e).__name__}); clips are scored as they play")
        return {}, {}


def build(c: "Cluster", view: Any, path: Path | None = None) -> int:
    """Score every clip the machines replay. `view`: app.Live._view."""
    out = []
    done = set()
    for mid, pool in c.pools().items():
        for mode, label in (("normal", 0), ("fault", 1)):
            for tick, _ in enumerate(pool[label]):
                audio, clip = c.audio(mid, tick, mode, 0.0)
                key = c.clip_key(mid, clip, mode)
                if key is None or key in done:
                    continue
                done.add(key)
                r = c.hear(mid, tick, audio)
                seen = json.dumps(view(mid, clip, mode, audio, r))
                quality, row = r["measured"]
                out.append([*key, {**r, "measured": [quality, row.tolist()]}, seen])
    text = json.dumps({"made_with": made_with(), "clips": out}, default=lambda x: x.item())
    (path or FILE).write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))
    return len(out)


def main() -> None:
    from .app import create_app

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        live = create_app(Path(d) / "node.db", Path(d) / "registry.db", stream=False).state.live
        live.c.low_mem = True
        print(f"{build(live.c, live._view)} clips scored into {FILE.name}")


if __name__ == "__main__":
    main()
