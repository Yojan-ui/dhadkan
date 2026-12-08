"""Before / after the larger real datasets, read from the evaluation records (nothing typed in by hand).

    python -m edge.before_after [--before-eval eval_20261116T080746Z.json]   -> docs/DATA_MORE_RESULTS.md

Sections:
  1. What is on disk now (clips / bearings per dataset), counted from data/raw.
  2. Autoencoders on the DCASE 2020 development test split (same test clips before and after; only the
     amount of normal training data changed): edge/train.py records.
  3. Per-machine detectors (edge/compare.py): held-out development IDs 04/06 and the UNSEEN evaluation
     IDs 01/03/05. "Before" is the compare record run with DHADKAN_TRAIN_PER_ID=100 (the 16 Nov amount of
     training data and the 16 Nov autoencoders); "after" is the newest record with no cap.
  4. Early warning on run-to-failure bearings (edge/bearings.py).
  5. Healthy or faulty on the 12 unseen machines: supervised classifiers and their ensemble vs the
     detector (edge/classify.py).
  6. Which bearing fault: the stronger models vs the current random forest, three tests (edge/faultmodels.py).
"""

import argparse
import json
from pathlib import Path
from typing import Any

from .config import RAW, ROOT, RUNS

OUT = ROOT / "docs" / "DATA_MORE_RESULTS.md"
DEFAULT_BEFORE_EVAL = "eval_20261116T080746Z.json"
SHOW = ("rms", "ae", "rms+ae", "all")


def _load(p: Path) -> dict[str, Any]:
    return json.loads(p.read_text(encoding="utf-8"))


def pct(v: float | None) -> str:
    return "n/a" if v is None else f"{100 * v:.1f}"


def inventory() -> list[str]:
    rows = ["| dataset | what | count |", "|---|---|---|"]
    for folder, label in (
        ("dcase2020", "DCASE 2020 dev (IDs 00-06)"),
        ("dcase2020_eval", "DCASE 2020 eval IDs (01-05)"),
    ):
        for mtype in ("fan", "pump", "slider", "valve"):
            d = RAW / folder / mtype
            if not d.exists():
                continue
            tr = len(list((d / "train").glob("*.wav")))
            te_n = len(list((d / "test").glob("normal_*.wav")))
            te_a = len(list((d / "test").glob("anomaly_*.wav")))
            rows.append(
                f"| {label} | {mtype}: train normal / test normal / test anomaly | {tr} / {te_n} / {te_a} |"
            )
    due = RAW / "mimii_due" / "gearbox"
    if due.exists():
        rows.append(f"| MIMII DUE gearbox | clips | {len(list(due.rglob('*.wav')))} |")
    for folder, label in (("ims", "NASA IMS"), ("femto", "FEMTO-ST PRONOSTIA"), ("xjtu", "XJTU-SY")):
        m = RAW / folder / "meta.json"
        if not m.exists():
            continue
        meta = _load(m)
        if folder == "ims":
            rows.append(f"| {label} | run-to-failure tests (4 bearing failures) | {len(meta['tests'])} |")
        else:
            b = meta["bearings"]
            snaps = sum(v["snapshots"] for v in b.values())
            rows.append(f"| {label} | run-to-failure bearings / snapshots | {len(b)} / {snaps} |")
    cw = RAW / "cwru" / "index.json"
    if cw.exists():
        rows.append(f"| CWRU | recordings | {len(_load(cw))} |")
    return rows


def ae_section(before: dict[str, Any], after: dict[str, Any], bname: str, aname: str) -> list[str]:
    out = [
        f"Before: `docs/runs/{bname}`. After: `docs/runs/{aname}`. Same official test clips; AUC and pAUC in %.",
        "",
        "| type | train clips before -> after | AUC before -> after | pAUC before -> after | detection at alarm before -> after | false alarms before -> after |",
        "|---|---|---|---|---|---|",
    ]
    for t, a in after["types"].items():
        b = before["types"].get(t)
        if not b:
            continue
        ob, oa = b["overall"], a["overall"]
        tb = b["training"].get("train_clips") or round(b["training"]["train_windows"] / 19)
        ta = a["training"].get("train_clips") or round(a["training"]["train_windows"] / 19)
        out.append(
            f"| {t} | {tb} -> {ta} | {pct(ob['auc'])} -> {pct(oa['auc'])} | {pct(ob['pauc'])} -> {pct(oa['pauc'])} "
            f"| {pct(ob.get('detection_rate'))} -> {pct(oa.get('detection_rate'))} "
            f"| {pct(ob.get('false_alarm_rate'))} -> {pct(oa.get('false_alarm_rate'))} |"
        )
    if "train_clips" not in next(iter(before["types"].values()))["training"]:
        out += ["", "(Before-run clip counts are its training windows / 19 windows per 10 s clip.)"]
    return out


def compare_section(before: dict[str, Any], after: dict[str, Any], bname: str, aname: str) -> list[str]:
    out = [
        f"Before: `docs/runs/{bname}` (cap {before['protocol'].get('train_per_id_cap')} training clips per machine). "
        f"After: `docs/runs/{aname}` (cap {after['protocol'].get('train_per_id_cap')}). "
        f"Chosen on selection units: before **{before['chosen']}**, after **{after['chosen']}**.",
        "Recall and false alarms at the alarm level (risk >= 1). In %.",
        "",
    ]
    for group in ("held_out", "unseen"):
        b, a = before.get(group), after.get(group)
        if not a:
            continue
        title = {"held_out": "Held-out development IDs 04 / 06 + gearbox section 02",
                 "unseen": "UNSEEN machines: DCASE 2020 evaluation IDs 01 / 03 / 05 (no model saw them)"}[group]  # fmt: skip
        out += [
            f"**{title}**",
            "",
            "| detector | AUC before -> after | pAUC | recall | false alarms |",
            "|---|---|---|---|---|",
        ]
        for n in SHOW:
            if n not in a:
                continue
            x, y = (b or {}).get(n, {}), a[n]
            out.append(
                f"| {n} | {pct(x.get('auc'))} -> {pct(y['auc'])} | {pct(x.get('pauc'))} -> {pct(y['pauc'])} "
                f"| {pct(x.get('recall'))} -> {pct(y['recall'])} | {pct(x.get('false_alarm_rate'))} -> {pct(y['false_alarm_rate'])} |"
            )
        out.append("")
    return out


def bearings_section(rec: dict[str, Any], name: str) -> list[str]:
    if "pr51_rule" not in rec:  # records from before 8 Dec 2026: two systems
        return _bearings_section_v1(rec, name)
    r, p, b = rec["chosen_rule"], rec["pr51_rule"], rec["before_rule"]
    c = rec["constants"]

    def rule(x: dict[str, Any]) -> str:
        return f"smoothed over {x['smooth_snapshots']} snapshots >= {x['level']} held {x['hold_snapshots']}"

    out = [
        f"Record: `docs/runs/{name}`. Three systems on the same bearings: **before** = health score v1 with the "
        f"dashboard's old rule ({rule(b)}); **PR #51** = v1 with the rule chosen on calibration bearings ({rule(p)}); "
        f"**now** = v2 (robust healthy baseline, spread floor {c['sd_floor_log10']} log10) with same-shaft "
        f"attribution (a bearing keeps its alarm only at >= {c['shaft_ratio']} x the loudest on its shaft) and the "
        f"rule chosen on calibration bearings ({rule(r)})"
        + (
            "."
            if r.get("met_limits", True)
            else f" (NO rule met both limits: early-alarm share <= {r['limits']['early_alarm_share_max']} and "
            f"warning on >= {r['limits']['warned_share_min']} of the bearings; this is the one with the fewest early alarms)."
        ),
        "Lead share = (end of run - first alarm) / life. Early-alarm share = alarm on between the healthy start and "
        "half the life (counts real early wear as false). Quiet-alarm share = the same window, cut where the "
        f"bearing's broadband RMS first reaches {c['onset_rms']}x its healthy level (the nearest thing to a "
        "false-alarm rate these sets allow; no set labels when wear began). Mean over bearings.",
        "",
        "| bearings | n | warned before / PR #51 / now | median lead (h) | median lead share | early-alarm share "
        "| quiet-alarm share | bearings with quiet alarms |",
        "|---|---|---|---|---|---|---|---|",
    ]

    def three(v: dict[str, Any], k: str) -> str:
        return " / ".join(str(v[s].get(k)) for s in ("before", "pr51", "after"))

    for g, v in rec["summary"].items():
        if not v["after"].get("bearings"):
            continue
        out.append(
            f"| {g} | {v['after']['bearings']} | {three(v, 'warned')} | {three(v, 'median_lead_h')} "
            f"| {three(v, 'median_lead_share')} | {three(v, 'mean_early_alarm_share')} "
            f"| {three(v, 'mean_quiet_alarm_share')} | {three(v, 'bearings_with_quiet_alarms')} |"
        )
    if rec.get("healthy_ims"):
        out += [
            "",
            "IMS test-2 bearings that never failed (every alarm is false), alarm share after the healthy start, "
            "before / PR #51 / now:",
            "",
        ]
        for n, h in rec["healthy_ims"].items():
            out.append(
                f"- {n}: {pct(h['before_alarm_share'])}% / {pct(h['pr51_alarm_share'])}% / "
                f"{pct(h['after_alarm_share'])}%"
            )
    return out


def _bearings_section_v1(rec: dict[str, Any], name: str) -> list[str]:
    r, b = rec["chosen_rule"], rec["before_rule"]
    out = [
        f"Record: `docs/runs/{name}`. Rule before: 3-snapshot mean >= {b['level']} held {b['hold_snapshots']} snapshots. "
        f"Rule after (chosen on calibration bearings only): smoothed over {r.get('smooth_snapshots', 3)} snapshots "
        f">= {r['level']} held {r['hold_snapshots']}"
        + (
            "."
            if r.get("met_limits", True)
            else f" (NO rule met both limits: early-alarm share <= {r['limits']['early_alarm_share_max']} and warning on "
            f">= {r['limits']['warned_share_min']} of the bearings; this is the one with the fewest early alarms)."
        ),
        "Lead share = (end of run - first alarm) / life. Early-alarm share = alarm on between the healthy start and "
        "half the life (a proxy for false alarms: no set labels when wear began).",
        "",
        "| bearings | n | warned before -> after | median lead (h) | median lead share | early-alarm share |",
        "|---|---|---|---|---|---|",
    ]
    for g, v in rec["summary"].items():
        x, y = v["before"], v["after"]
        if not y.get("bearings"):
            continue
        out.append(
            f"| {g} | {y['bearings']} | {x['warned']} -> {y['warned']} | {x['median_lead_h']} -> {y['median_lead_h']} "
            f"| {x['median_lead_share']} -> {y['median_lead_share']} | {x['mean_early_alarm_share']} -> {y['mean_early_alarm_share']} |"
        )
    if rec.get("healthy_ims"):
        out += [
            "",
            "IMS test-2 bearings that never failed (every alarm is false), alarm share after the healthy start:",
            "",
        ]
        for n, h in rec["healthy_ims"].items():
            out.append(f"- {n}: {pct(h['before_alarm_share'])}% -> {pct(h['after_alarm_share'])}%")
    return out


def classify_section(rec: dict[str, Any], name: str) -> list[str]:
    res = rec["unseen_machines"]
    out = [
        f"Record: `docs/runs/{name}`. Trained on {rec['train_clips']} labelled clips of {len(rec['train_machines'])} "
        f"development machines; tested on {rec['test_clips']} clips of {len(rec['test_machines'])} machines none of the "
        f"models ever heard. Pretrained network: {rec['pretrained']}. In %, operating point p >= 0.5 "
        "(@fa5: the level 5% of the development machines' normal clips reach; detector: risk >= 1).",
        "",
        "| model | AUC | pAUC | precision | recall | false alarms | F1 | calibration error |",
        "|---|---|---|---|---|---|---|---|",
    ]
    order = [
        "detector",
        *[n for n in res if n not in ("detector", "ensemble", "runtime")],
        "runtime",
        "ensemble",
    ]
    for n in order:
        if n not in res:
            continue
        o = res[n]["overall"]
        out.append(f"| {n} | {pct(o['auc'])} | {pct(o['pauc'])} | {pct(o['precision'])} | {pct(o['recall'])} "
                   f"| {pct(o['false_alarm_rate'])} | {pct(o['f1'])} | {pct(o.get('ece'))} |")  # fmt: skip
    best = "ensemble" if "ensemble" in res else order[-1]
    out += ["", f"Per machine type ({best} vs detector, AUC %):", ""]
    for t in ("fan", "pump", "slider", "valve"):
        if t in res[best] and t in res["detector"]:
            c = res[best][t]["confusion"]
            out.append(f"- {t}: {pct(res['detector'][t]['auc'])} -> {pct(res[best][t]['auc'])}; confusion at p >= 0.5: "
                       f"{c['normal_as_normal']} normal ok, {c['normal_as_faulty']} false alarms, "
                       f"{c['faulty_as_normal']} missed, {c['faulty_as_faulty']} caught")  # fmt: skip
    return out


def faultmodels_section(rec: dict[str, Any], name: str) -> list[str]:
    out = [
        f"Record: `docs/runs/{name}`. Classes: {', '.join(rec['classes'])}. Window-level, pooled over folds. In %.",
        "",
    ]
    for test, title in (("leave_one_load_out", "Unseen load (easy: same damaged bearings at every load)"),
                        ("leave_one_size_out", "Unseen fault size (hard: a damage never seen in training)")):  # fmt: skip
        out += [f"**{title}**", "", "| model | accuracy | macro F1 | " + " | ".join(f"{c} recall" for c in rec["classes"]) + " |",
                "|---" * (3 + len(rec["classes"])) + "|"]  # fmt: skip
        for m, r in rec[test]["pooled"].items():
            rc = [pct((r["per_class"].get(c) or {}).get("recall")) for c in rec["classes"]]
            out.append(f"| {m} | {pct(r['accuracy'])} | {pct(r['macro_f1'])} | " + " | ".join(rc) + " |")
        out.append("")
    ims = rec.get("ims_cross_rig")
    if ims:
        out += [
            "**Other rig (NASA IMS, trained on CWRU only)**",
            "",
            "| model | accuracy | macro F1 | majority call per bearing (truth in brackets) |",
            "|---|---|---|---|",
        ]
        for m in ("rf_order", "gbm_transfer", "ensemble_transfer"):
            r = ims[m]
            calls = "; ".join(f"{w} {v} ({ims['truth'][w]})" for w, v in r["per_bearing_majority"].items())
            out.append(f"| {m} | {pct(r['accuracy'])} | {pct(r['macro_f1'])} | {calls} |")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before-eval", default=DEFAULT_BEFORE_EVAL)
    args = ap.parse_args()
    lines = ["# More real data: before and after", "",
             "Generated by `python -m edge.before_after` from the records in docs/runs. Sources, licences and the",
             "commands are in [DATA_MORE.md](DATA_MORE.md).", "", "## On disk", "", *inventory(), ""]  # fmt: skip

    evals = sorted(RUNS.glob("eval_*.json"))
    bp = RUNS / args.before_eval
    later = [p for p in evals if p.name > bp.name]
    if bp.exists() and later:
        # types may be retrained in separate runs (as their data finished downloading): newest record per type
        merged: dict[str, Any] = {"types": {}}
        names = []
        for p in later:
            rec = _load(p)
            merged["types"].update(rec["types"])
            names.append(p.name)
        lines += ["## Autoencoders, DCASE 2020 development test split", "",
                  *ae_section(_load(bp), merged, bp.name, " + ".join(names)), ""]  # fmt: skip

    comps = [(p, _load(p)) for p in sorted(RUNS.glob("compare_*.json"))]
    capped = [c for c in comps if c[1]["protocol"].get("train_per_id_cap") and c[1].get("unseen")]
    full = [c for c in comps if not c[1]["protocol"].get("train_per_id_cap") and c[1].get("unseen")]
    if capped and full:
        lines += ["## Per-machine detectors", "",
                  *compare_section(capped[-1][1], full[-1][1], capped[-1][0].name, full[-1][0].name)]  # fmt: skip

    bear = sorted(RUNS.glob("bearings_*.json"))
    if bear:
        lines += [
            "## Early warning on run-to-failure bearings",
            "",
            *bearings_section(_load(bear[-1]), bear[-1].name),
            "",
        ]
    cl = sorted(RUNS.glob("classify_*.json"))
    if cl:
        lines += [
            "## Healthy or faulty: classifiers on unseen machines",
            "",
            *classify_section(_load(cl[-1]), cl[-1].name),
            "",
        ]
    fm = sorted(RUNS.glob("faultmodels_*.json"))
    if fm:
        lines += ["## Which bearing fault", "", *faultmodels_section(_load(fm[-1]), fm[-1].name), ""]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
