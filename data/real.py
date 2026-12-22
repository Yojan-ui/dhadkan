"""Download the real datasets Dhadkan is evaluated on. Resumable; skips what is already there.

    python -m data.real [dcase2020] [ims] [cwru]        # default: all three
    python -m data.real dcase2020-full dcase2020-eval femto xjtu   # the larger sets (see docs/DATA_MORE.md)

DCASE 2020 Task 2 development set (pump, fan, valve, slider): official train (normal only) and
  test (normal + anomalous) splits, Zenodo record 3678171, CC BY-NC-SA 4.0.
NASA IMS bearings (Lee, Qiu, Yu, Lin, Rexnord / U. Cincinnati), run-to-failure, via the NASA
  Prognostics Center of Excellence data repository. Only the bearing channels that failed (plus
  test 2's healthy bearings, for false-alarm checks) are kept, as float16 arrays + timestamps.
CWRU Bearing Data Center (Case Western Reserve University): 12 kHz drive-end fault files and the
  normal baseline. The fault label of every file is parsed from the link text on CWRU's own pages.

Larger sets (6 Dec 2026, docs/DATA_MORE.md has sizes and licences):
dcase2020-full  every normal training clip of the development machine IDs (not only the first 100 per ID).
dcase2020-eval  the DCASE 2020 Task 2 EVALUATION machine IDs (01, 03, 05): additional training set (normal
  only, Zenodo 3727685), evaluation test set (Zenodo 3841772) and its ground truth (Zenodo 3951620).
  CC BY-NC-SA 4.0 (non-commercial). The trained models never see these machines: a clean held-out test.
femto  FEMTO-ST PRONOSTIA run-to-failure bearings (IEEE PHM 2012), NASA PCoE repository, data set 10.
xjtu   XJTU-SY run-to-failure bearings (Wang, Lei, Li, Li, IEEE Trans. Reliability 2020), author's mirrors.
"""

import io
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
LOG = RAW / "download_real.log"
UA = {"User-Agent": "dhadkan-data-downloader"}

DCASE_RECORD = "https://zenodo.org/records/3678171/files/{name}?download=1"
DCASE_TYPES = ("pump", "fan", "valve", "slider")
DCASE_TRAIN_PER_ID = 100  # of ~900-1,000 per machine ID; the whole test split is always downloaded
DCASE_EVAL_TRAIN = "https://zenodo.org/records/3727685/files/eval_data_train_{mtype}.zip?download=1"
DCASE_EVAL_TEST = "https://zenodo.org/records/3841772/files/eval_data_test_{mtype}.zip?download=1"
DCASE_EVAL_TRUTH = "https://zenodo.org/records/3951620/files/eval_data_list.csv?download=1"
FEMTO_URL = "https://phm-datasets.s3.amazonaws.com/NASA/10.+FEMTO+Bearing.zip"
# The NASA bucket answered 403 Access Denied on 6 Dec 2026; this public GitHub copy of the same challenge files
# (Learning_set / Test_set / Full_Test_Set) is the fallback.
FEMTO_MIRROR = (
    "https://codeload.github.com/wkzs111/phm-ieee-2012-data-challenge-dataset/zip/refs/heads/master"
)
# XJTU-SY has no single archive; these are the author's own mirrors (github.com/WangBiaoXJTU/xjtu-sy-bearing-datasets).
# The Dropbox link was disabled on 6 Dec 2026; the six XJTU-SY_Bearing_Datasets.partNN.rar volumes of the
# MediaFire copy (www.mediafire.com/folder/m3sij67rizpb4) go in data/raw/xjtu/work and are unpacked from there.
XJTU_URLS = ("https://www.dropbox.com/sh/qka3b73wuvn5l7a/AADr6oXKbafhOlrBLCNgonzua?dl=1",)
XJTU_MEDIAFIRE = "https://www.mediafire.com/folder/m3sij67rizpb4/XJTU-SY_Bearing_Datasets"
IMS_URL = "https://phm-datasets.s3.amazonaws.com/NASA/4.+Bearings.zip"
# Which channel is which bearing, and which bearing failed how, per the IMS readme (checked in RESULTS.md).
IMS_KEEP = {
    "1st_test": {"b3": 4, "b4": 6},
    "2nd_test": {"b1": 0, "b2": 1, "b3": 2, "b4": 3},
    "3rd_test": {"b3": 2},
}
CWRU_PAGES = {
    "fault_12k_de": "https://engineering.case.edu/bearingdatacenter/12k-drive-end-bearing-fault-data",
    "normal": "https://engineering.case.edu/bearingdatacenter/normal-baseline-data",
}


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    RAW.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


def fetch(url: str, out: Path, tries: int = 8) -> Path:
    """Stream `url` to `out`, resuming a partial file; retries with backoff."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_suffix(out.suffix + ".part")
    for attempt in range(tries):
        have = part.stat().st_size if part.exists() else 0
        req = urllib.request.Request(url, headers={**UA, **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r, part.open("ab" if have else "wb") as f:
                total = have + int(r.headers.get("Content-Length", 0))
                last = time.time()
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    if time.time() - last > 30:
                        log(f"  {out.name}: {f.tell() / 1e9:.2f} / {total / 1e9:.2f} GB")
                        last = time.time()
            part.rename(out)
            return out
        except Exception as e:  # network hiccup or rate limit: wait and resume
            wait = min(300, 10 * 2**attempt)
            log(f"  {out.name}: {e!r}; retry in {wait}s")
            time.sleep(wait)
    raise SystemExit(f"could not download {url}")


def fetch_parallel(url: str, out: Path, parts: int = 8) -> Path:
    """Large files: download byte ranges on several connections at once (each part resumes)."""
    from concurrent.futures import ThreadPoolExecutor

    if out.exists():
        return out
    head = urllib.request.urlopen(urllib.request.Request(url, headers=UA, method="HEAD"), timeout=60)
    size = int(head.headers.get("Content-Length", 0))
    if not size or head.headers.get("Accept-Ranges") != "bytes":
        return fetch(url, out)
    edges = [size * i // parts for i in range(parts + 1)]

    def part(i: int) -> Path:
        p = out.with_suffix(out.suffix + f".p{i}")
        lo, hi = edges[i], edges[i + 1] - 1
        for attempt in range(10):
            have = p.stat().st_size if p.exists() else 0
            if have >= hi - lo + 1:
                return p
            req = urllib.request.Request(url, headers={**UA, "Range": f"bytes={lo + have}-{hi}"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r, p.open("ab") as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
            except Exception as e:
                wait = min(300, 10 * 2**attempt)
                log(f"  {out.name} part {i}: {e!r}; retry in {wait}s")
                time.sleep(wait)
        raise SystemExit(f"could not download part {i} of {url}")

    out.parent.mkdir(parents=True, exist_ok=True)
    log(f"  {out.name}: {size / 1e9:.2f} GB on {parts} connections")
    with ThreadPoolExecutor(parts) as ex:
        files = list(ex.map(part, range(parts)))
    with out.with_suffix(out.suffix + ".part").open("wb") as f:
        for p in files:
            f.write(p.read_bytes())
            p.unlink()
    out.with_suffix(out.suffix + ".part").rename(out)
    return out


def dcase2020(train_per_id: int = DCASE_TRAIN_PER_ID) -> None:
    """The full official test split, and the first `train_per_id` normal training clips of each machine ID.

    Clips are read straight out of the Zenodo zips with HTTP range requests (data/download.py), so the
    rest of each 1 GB archive is never downloaded.
    """
    from concurrent.futures import ThreadPoolExecutor

    from .download import _zip
    from .download import fetch as fetch_member

    for mtype in DCASE_TYPES:
        url = DCASE_RECORD.format(name=f"dev_data_{mtype}.zip")
        names = [n for n in _zip(url).namelist() if n.endswith(".wav")]
        test = sorted(n for n in names if re.match(rf"{mtype}/test/", n))
        by_id: dict[str, list[str]] = {}
        for n in sorted(n for n in names if re.match(rf"{mtype}/train/normal_id_\d\d_", n)):
            by_id.setdefault(re.search(r"id_(\d\d)", n).group(1), []).append(n)  # type: ignore[union-attr]
        train = [n for ids in by_id.values() for n in ids[:train_per_id]]
        log(
            f"dcase2020 {mtype}: {len(test)} test + {len(train)} train clips (of {sum(map(len, by_id.values()))})"
        )
        out = RAW / "dcase2020"
        with ThreadPoolExecutor(4) as ex:
            done = list(ex.map(lambda m, u=url, o=out: fetch_member(u, m, o), test + train))
        log(f"dcase2020 {mtype}: {done.count('ok')} downloaded, {done.count('skip')} already there")
        meta = {"record": "https://zenodo.org/records/3678171", "test": len(test), "train_used": len(train),
                "train_available": {k: len(v) for k, v in by_id.items()}}  # fmt: skip
        (out / mtype / "subset.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")


def ims() -> None:
    dest = RAW / "ims"
    if (dest / "meta.json").exists():
        log("ims: already prepared")
        return
    z = fetch_parallel(IMS_URL, dest / "bearings.zip", 8)
    work = dest / "work"
    work.mkdir(parents=True, exist_ok=True)
    log("ims: unpacking (zip -> 7z -> rar)")
    with zipfile.ZipFile(z) as zf:
        zf.extractall(work)
    for archive in sorted(work.rglob("*.7z")):
        subprocess.run(["bsdtar", "-xf", str(archive), "-C", str(work)], check=True)
    meta: dict = {"source": IMS_URL, "tests": {}}
    for test, chans in IMS_KEEP.items():
        rar = next(work.rglob(f"{test}.rar"), None)
        own = work / f"x_{test}"  # each test unpacks into its own folder, whatever it is called inside
        own.mkdir(exist_ok=True)
        if rar:
            subprocess.run(["bsdtar", "-xf", str(rar), "-C", str(own)], check=True)
        stamp = re.compile(r"\d{4}\.\d\d\.\d\d\.\d\d\.\d\d\.\d\d$")
        files = sorted(
            (f for f in own.rglob("*") if f.is_file() and stamp.match(f.name)), key=lambda f: f.name
        )
        if not files:
            log(f"ims {test}: no snapshot files found")
            continue
        log(f"ims {test}: {len(files)} snapshots, keeping {list(chans)}")
        arrs = {b: [] for b in chans}
        for f in files:
            x = np.loadtxt(f, dtype=np.float32)
            for b, c in chans.items():
                arrs[b].append(x[:, c].astype(np.float16))
        stamps = [time.mktime(time.strptime(f.name, "%Y.%m.%d.%H.%M.%S")) for f in files]
        np.save(dest / f"{test}_t.npy", np.array(stamps))
        for b, a in arrs.items():
            np.save(dest / f"{test}_{b}.npy", np.stack(a))
        meta["tests"][test] = {
            "snapshots": len(files),
            "first": files[0].name,
            "last": files[-1].name,
            "bearings": list(chans),
        }
    readme = next(work.rglob("*.pdf"), None)
    if readme:
        readme.replace(dest / "IMS_readme.pdf")
    (dest / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    subprocess.run(["rm", "-rf", str(work)], check=True)
    z.unlink()
    log("ims: done")


def cwru() -> None:
    dest = RAW / "cwru"
    dest.mkdir(parents=True, exist_ok=True)
    index = []
    for url in CWRU_PAGES.values():
        html = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read().decode()
        for href, label in re.findall(r'href="([^"]+\.mat)"[^>]*>([^<]*)<', html):
            label = label.strip()
            # keep normal, inner race, ball and outer race centred @6:00 (the load zone)
            m = re.match(r"(Normal|IR|B|OR)(\d{3})?(@6)?_(\d)$", label)
            if not m or (m.group(1) == "OR" and m.group(3) != "@6"):
                continue
            kind = {"Normal": "normal", "IR": "inner_race", "B": "ball", "OR": "outer_race"}[m.group(1)]
            index.append({"file": href.rsplit("/", 1)[1], "url": href, "label": label, "fault": kind,
                          "size_in": None if kind == "normal" else int(m.group(2)) / 1000,
                          "load_hp": int(m.group(4)), "page": url})  # fmt: skip
    for row in index:
        out = dest / row["file"]
        if not out.exists():
            fetch(row["url"], out)
    (dest / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    log(f"cwru: {len(index)} files ({sum(r['fault'] != 'normal' for r in index)} faults)")


DEMO_TEST_PER_LABEL = (
    30  # per unit the dashboard replays: this many normal and this many anomalous test clips
)


def demo(per_label: int = DEMO_TEST_PER_LABEL) -> None:
    """Only the DCASE clips the dashboard's machines replay (data/sim/cluster.json), so a fresh clone can
    run `make demo` in minutes. Per unit: the first `per_label` normal and anomalous official test clips,
    and training clips 91-100 of that ID, the held-out "normal reference" (edge/data.py takes the last
    10 training clips present as validation). Demo mode's NASA IMS bearing needs no download: it ships as
    edge/models/ims_demo_pack.npz. The gearbox subset comes from data/download.py.
    """
    from concurrent.futures import ThreadPoolExecutor

    from .download import _zip
    from .download import fetch as fetch_member

    cluster = json.loads((Path(__file__).parent / "sim" / "cluster.json").read_text(encoding="utf-8"))
    units = sorted({m["source"] for m in cluster["machines"] if m["type"] in DCASE_TYPES})
    for mtype in sorted({u.split("/")[0] for u in units}):
        url = DCASE_RECORD.format(name=f"dev_data_{mtype}.zip")
        names = sorted(n for n in _zip(url).namelist() if n.endswith(".wav"))
        want = []
        for unit in (u for u in units if u.startswith(mtype + "/")):
            i = unit.split("_")[-1]
            for lab in ("normal", "anomaly"):
                want += [n for n in names if re.match(rf"{mtype}/test/{lab}_id_{i}_", n)][:per_label]
            want += [n for n in names if re.match(rf"{mtype}/train/normal_id_{i}_", n)][
                DCASE_TRAIN_PER_ID - 10 : DCASE_TRAIN_PER_ID
            ]
        log(f"demo {mtype}: {len(want)} clips for {[u for u in units if u.startswith(mtype)]}")
        with ThreadPoolExecutor(4) as ex:
            done = list(ex.map(lambda m, u=url: fetch_member(u, m, RAW / "dcase2020"), want))
        log(f"demo {mtype}: {done.count('ok')} downloaded, {done.count('skip')} already there")


def dcase2020_full() -> None:
    """Every normal training clip of the development machine IDs (~2.8-3.7k per type, ~4 GB in all)."""
    dcase2020(train_per_id=10**6)


def parse_truth(text: str) -> dict[str, dict[str, int]]:
    """eval_data_list.csv: a line with only a machine type opens its block; then `file,original name,label`."""
    out: dict[str, dict[str, int]] = {}
    mtype = None
    for line in text.splitlines():
        cols = [c.strip() for c in line.split(",") if c.strip()]
        if len(cols) == 1 and not cols[0].endswith(".wav"):
            mtype = cols[0]
            out.setdefault(mtype, {})
        elif len(cols) >= 3 and cols[0].endswith(".wav") and mtype:
            out[mtype][Path(cols[0]).name] = int(cols[-1])
    return out


def dcase2020_eval() -> None:
    """Evaluation machine IDs: all normal training clips and the labelled test clips.

    Saved as data/raw/dcase2020_eval/<type>/train/normal_id_XX_*.wav and test/{normal|anomaly}_id_XX_<file>,
    the development set's own naming, so edge/data.py reads both the same way. The label comes from the
    official ground truth; the file name inside the test zip carries none.
    """
    from concurrent.futures import ThreadPoolExecutor

    from .download import _zip
    from .download import fetch as fetch_member

    out = RAW / "dcase2020_eval"
    truth_file = out / "eval_data_list.csv"
    if not truth_file.exists():
        fetch(DCASE_EVAL_TRUTH, truth_file)
    truth = parse_truth(truth_file.read_text(encoding="utf-8"))
    for mtype in DCASE_TYPES:
        url = DCASE_EVAL_TRAIN.format(mtype=mtype)
        train = sorted(n for n in _zip(url).namelist() if re.search(r"(^|/)train/normal_id_\d\d_.*\.wav$", n))
        log(f"dcase2020-eval {mtype}: {len(train)} train clips")
        root = out if all(n.startswith(f"{mtype}/") for n in train) else out / mtype
        with ThreadPoolExecutor(4) as ex:
            done = list(ex.map(lambda m, u=url, o=root: fetch_member(u, m, o), train))
        log(
            f"dcase2020-eval {mtype} train: {done.count('ok')} downloaded, {done.count('skip')} already there"
        )

        url = DCASE_EVAL_TEST.format(mtype=mtype)
        test = sorted(n for n in _zip(url).namelist() if re.search(r"(^|/)test/id_\d\d_.*\.wav$", n))
        labels = truth.get(mtype, {})
        missing = [n for n in test if Path(n).name not in labels]
        if missing:
            sys.exit(
                f"dcase2020-eval {mtype}: {len(missing)} test clips have no ground truth, e.g. {missing[0]}"
            )
        stage = out / "_unlabelled"

        def dst(n: str, m: str = mtype, lab: dict[str, int] = labels) -> Path:
            return out / m / "test" / f"{'anomaly' if lab[Path(n).name] else 'normal'}_{Path(n).name}"

        todo = [n for n in test if not dst(n).exists()]
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(lambda m, u=url, o=stage: fetch_member(u, m, o), todo))
        for n in todo:
            dst(n).parent.mkdir(parents=True, exist_ok=True)
            (stage / n).replace(dst(n))
        n_anom = sum(labels[Path(n).name] for n in test)
        log(f"dcase2020-eval {mtype} test: {len(test)} clips ({len(test) - n_anom} normal, {n_anom} anomaly)")
        meta = {"train_record": "https://zenodo.org/records/3727685", "test_record": "https://zenodo.org/records/3841772",
                "truth_record": "https://zenodo.org/records/3951620", "licence": "CC BY-NC-SA 4.0",
                "train": len(train), "test": len(test), "test_anomalous": n_anom}  # fmt: skip
        (out / mtype / "subset.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")


def _unpack_all(archive: Path, work: Path) -> None:
    """Unpack an archive and every archive inside it (zip / rar / 7z / tar), with bsdtar."""
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run(["bsdtar", "-xf", str(archive), "-C", str(work)], check=True)
    seen: set[Path] = set()
    while True:
        inner = [
            a
            for a in sorted(work.rglob("*"))
            if a.is_file() and a.suffix.lower() in (".zip", ".rar", ".7z", ".tar", ".gz") and a not in seen
            # multi-volume rar: only the first part is opened, bsdtar reads the rest
            and not re.search(r"\.part(?!0*1\.rar$)\d+\.rar$", a.name.lower())
        ]
        if not inner:
            return
        for a in inner:
            seen.add(a)
            dest = a.parent / (a.stem + "_x")
            dest.mkdir(exist_ok=True)
            r = subprocess.run(["bsdtar", "-xf", str(a), "-C", str(dest)], check=False)
            if r.returncode == 0:
                a.unlink()
            else:
                log(f"  could not unpack {a.relative_to(work)} (left in place)")


def _extract_volumes(volumes: list[Path], work: Path) -> int:
    """Multi-volume RAR (XJTU-SY's MediaFire copy): bsdtar opens one file and stops at the end of part 1, so
    hand libarchive every volume at once (archive_read_open_filenames) through ctypes. Returns files written.
    """
    import ctypes
    import ctypes.util

    lib = ctypes.CDLL(ctypes.util.find_library("archive") or "libarchive.so")
    lib.archive_read_new.restype = ctypes.c_void_p
    lib.archive_entry_pathname.restype = ctypes.c_char_p
    lib.archive_error_string.restype = ctypes.c_char_p
    for f in ("archive_read_support_format_all", "archive_read_support_filter_all", "archive_read_free"):
        getattr(lib, f).argtypes = [ctypes.c_void_p]
    lib.archive_read_open_filenames.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_char_p),
        ctypes.c_size_t,
    ]
    lib.archive_read_next_header.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    lib.archive_entry_pathname.argtypes = [ctypes.c_void_p]
    lib.archive_entry_set_pathname.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.archive_read_extract.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    lib.archive_error_string.argtypes = [ctypes.c_void_p]
    names = (ctypes.c_char_p * (len(volumes) + 1))(*[str(v).encode() for v in volumes], None)
    a = lib.archive_read_new()
    lib.archive_read_support_format_all(a)
    lib.archive_read_support_filter_all(a)
    if lib.archive_read_open_filenames(a, names, 1 << 20) != 0:
        raise RuntimeError(f"libarchive could not open {volumes[0].name}: {lib.archive_error_string(a)}")
    work.mkdir(parents=True, exist_ok=True)
    entry, n = ctypes.c_void_p(), 0
    try:
        while (r := lib.archive_read_next_header(a, ctypes.byref(entry))) != 1:  # 1 = ARCHIVE_EOF
            if r < -20:  # ARCHIVE_FAILED / ARCHIVE_FATAL
                raise RuntimeError(f"libarchive: {lib.archive_error_string(a)}")
            name = lib.archive_entry_pathname(entry).decode()
            if name.startswith(("/", "\\")) or ".." in Path(name).parts:
                raise RuntimeError(f"unsafe path in archive: {name}")
            lib.archive_entry_set_pathname(entry, str(work / name).encode())
            if lib.archive_read_extract(a, entry, 0) < -20:
                raise RuntimeError(f"libarchive: {name}: {lib.archive_error_string(a)}")
            n += 1
    finally:
        lib.archive_read_free(a)
    return n


def _femto_csv(path: Path) -> tuple[float, np.ndarray]:
    """acc_XXXXX.csv: hour, minute, second, microsecond, horizontal g, vertical g (some files use ';')."""
    text = path.read_text(encoding="utf-8")
    x = np.loadtxt(io.StringIO(text.replace(";", ",")), delimiter=",", dtype=np.float64)
    secs = x[0, 0] * 3600 + x[0, 1] * 60 + x[0, 2] + x[0, 3] * 1e-6
    return float(secs), x[:, 4].astype(np.float32)


def _femto_times(secs: "Sequence[float]") -> np.ndarray:
    """Clock seconds of each snapshot -> seconds since the run began.

    A run that crosses midnight wraps from ~24 h to ~0 h; only that counts as a new day. A few files carry a
    stamp out of order (Bearing1_1 acc_02121/02122 say 09:38:46 in a 15:32 run): those take the time halfway
    between their good neighbours instead of being read as a day boundary.
    """
    t = np.array(secs, dtype=np.float64)
    wrap = (np.diff(t) < -3600) & (t[:-1] > 20 * 3600) & (t[1:] < 4 * 3600)
    t = t + 86_400 * np.concatenate([[0], np.cumsum(wrap)])
    good = np.ones(len(t), dtype=bool)
    last = t[0]
    for i in range(1, len(t)):
        if t[i] <= last:
            good[i] = False
        else:
            last = t[i]
    if not good.all():
        idx = np.arange(len(t))
        t[~good] = np.interp(idx[~good], idx[good], t[good])
    return t - t[0]


def femto() -> None:
    """17 run-to-failure bearings, horizontal accelerometer, 0.1 s at 25.6 kHz every 10 s.

    Learning_set (6 bearings) and Full_Test_Set (11 bearings, the full runs; Test_set is the same runs cut
    short, so it is skipped when the full run is there). Runs end when vibration passes 20 g (the
    organisers' failure criterion), so the end of a run is that criterion, not a seized bearing.
    """
    dest = RAW / "femto"
    if (dest / "meta.json").exists():
        log("femto: already prepared")
        return
    sources = ((FEMTO_URL, dest / "femto.zip"), (FEMTO_MIRROR, dest / "femto_github.zip"))
    source, z = next(((u, f) for u, f in sources if f.exists()), (None, None))
    for url, out in sources if z is None else ():
        try:
            z = fetch_parallel(url, out, 8) if url == FEMTO_URL else fetch(url, out, tries=4)
            source = url
            break
        except (OSError, SystemExit) as e:  # urllib's HTTPError (e.g. 403) is an OSError
            log(f"femto: {url} failed: {e}")
    if z is None:
        sys.exit("femto: no source could be downloaded")
    work = dest / "work"
    log("femto: unpacking")
    _unpack_all(z, work)
    found: dict[str, Path] = {}
    for d in sorted(p for p in work.rglob("Bearing*_*") if p.is_dir()):
        if not any(d.glob("acc_*.csv")):
            continue
        rank = 2 if "full" in str(d).lower() else 1 if "learn" in str(d).lower() else 0
        old = found.get(d.name)
        old_rank = (
            -1
            if old is None
            else 2 if "full" in str(old).lower() else 1 if "learn" in str(old).lower() else 0
        )
        if rank > old_rank:
            found[d.name] = d
    meta: dict = {"source": source, "bearings": {}}
    for name, d in sorted(found.items()):
        files = sorted(d.glob("acc_*.csv"))
        secs, snaps = zip(*(_femto_csv(f) for f in files), strict=True)
        t = _femto_times(secs)
        np.save(dest / f"{name}_t.npy", t)
        np.save(dest / f"{name}.npy", np.stack(snaps).astype(np.float16))
        split = "learning" if "learn" in str(d).lower() else "test"
        meta["bearings"][name] = {"snapshots": len(files), "hours": round(float(t[-1]) / 3600, 2),
                                  "set": split, "folder": str(d.relative_to(work))}  # fmt: skip
        log(f"femto {name}: {len(files)} snapshots, {meta['bearings'][name]['hours']} h ({split})")
    if not meta["bearings"]:
        sys.exit("femto: no Bearing*/acc_*.csv folders found; archive layout changed?")
    (dest / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    shutil.rmtree(work)
    z.unlink()
    log("femto: done")


def _xjtu_csv(path: Path) -> np.ndarray:
    """Horizontal channel of one XJTU-SY snapshot; empty if the file is torn (cut short or NUL-padded)."""
    try:
        return np.loadtxt(path, delimiter=",", skiprows=1, usecols=0, dtype=np.float32)
    except ValueError:
        return np.zeros(0, dtype=np.float32)


def xjtu() -> None:
    """15 run-to-failure bearings, horizontal accelerometer, 1.28 s at 25.6 kHz every minute.

    Layout after unpacking: <condition, e.g. 35Hz12kN>/Bearing1_1/1.csv ... n.csv, two columns
    (horizontal, vertical) with a header row. Kept: horizontal channel as float16, one row per minute.
    If no mirror can be fetched, put the unpacked folders (or the archives) in data/raw/xjtu/work by hand.
    """
    dest = RAW / "xjtu"
    if (dest / "meta.json").exists():
        log("xjtu: already prepared")
        return
    work = dest / "work"
    vols = sorted(work.glob("*.part*.rar")) if work.exists() else []
    if vols and not any(work.rglob("*.csv")):  # archives put here by hand (e.g. the MediaFire copy)
        log(f"xjtu: unpacking {len(vols)} RAR volumes")
        try:
            log(f"xjtu: {_extract_volumes(vols, work)} files unpacked")
        except RuntimeError as e:
            # libarchive 3.8 stops with "Header CRC error" at the part05 -> part06 boundary of this copy, whose
            # volumes match the published SHA-256. Each volume read alone gives every file that lies inside it;
            # a file torn at the error is dropped below by its row count.
            log(f"xjtu: {e}; reading each volume on its own")
            for v in vols:
                log(f"xjtu: {v.name}: {_extract_volumes([v], work)} files")
        for v in vols:
            v.unlink()
    if not work.exists() or not any(work.rglob("*.csv")):
        for url in XJTU_URLS:
            try:
                z = fetch(url, dest / "xjtu_download.zip", tries=4)
                _unpack_all(z, work)
                z.unlink()
                break
            except (SystemExit, subprocess.CalledProcessError) as e:
                log(f"xjtu: {url} failed: {e}")
    meta: dict = {"sources": [*XJTU_URLS, XJTU_MEDIAFIRE] if vols else list(XJTU_URLS), "bearings": {}}
    for d in sorted(p for p in work.rglob("Bearing*_*") if p.is_dir() and any(p.glob("*.csv"))):
        files = sorted(d.glob("*.csv"), key=lambda f: int(re.sub(r"\D", "", f.stem) or 0))
        snaps = [_xjtu_csv(f) for f in files]
        n = int(
            np.median([len(s) for s in snaps])
        )  # 32,768 points; a short file is torn, not a short snapshot
        keep = [i for i, s in enumerate(snaps) if len(s) >= n]
        dropped = [f.name for f, s in zip(files, snaps, strict=True) if len(s) < n]
        minute = np.array([int(re.sub(r"\D", "", files[i].stem)) - 1 for i in keep], dtype=np.float64)
        np.save(dest / f"{d.name}.npy", np.stack([snaps[i][:n] for i in keep]).astype(np.float16))
        np.save(dest / f"{d.name}_t.npy", 60.0 * minute)  # file n.csv is minute n-1 of the run
        meta["bearings"][d.name] = {"snapshots": len(keep), "hours": round(float(minute[-1] + 1) / 60, 2),
                                    "condition": d.parent.name, "dropped_torn_files": dropped}  # fmt: skip
        log(
            f"xjtu {d.name}: {len(keep)} snapshots ({d.parent.name}){f', dropped torn {dropped}' if dropped else ''}"
        )
    if not meta["bearings"]:
        sys.exit("xjtu: no Bearing*/<n>.csv folders found; download by hand into data/raw/xjtu/work")
    (dest / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    shutil.rmtree(work)
    log("xjtu: done")


def main() -> None:
    which = sys.argv[1:] or ["dcase2020", "ims", "cwru"]
    steps = {"dcase2020": dcase2020, "ims": ims, "cwru": cwru, "demo": demo, "dcase2020-full": dcase2020_full,
             "dcase2020-eval": dcase2020_eval, "femto": femto, "xjtu": xjtu}  # fmt: skip
    for name in which:
        steps[name]()


if __name__ == "__main__":
    io.DEFAULT_BUFFER_SIZE = 1 << 20
    main()
