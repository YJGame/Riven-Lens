"""Batch Build Optimizer Auditor & WFSim Top-KPM Benchmark Tool for 裂罅透镜 (Riven Lens).

Runs all weapons in `data/wfsim_benchmark_top.json` (69 verified high-KPM primary/secondary/melee/archgun
benchmarks) through `optimize_sp_baseline_build()` in ~3 seconds, checking hard invariants:
  1. No duplicate / mutually exclusive Mods;
  2. No Steel Path bare-Blast armor brick (0 Viral, 0 Corrosive, 0 standalone Heat);
  3. Valid WFSim v2 share URL with string-only `payload[5]` evolutions;
  4. Overlap against WFSim #1 real-KPM builds + clickable WFSim URLs for spot-checking.

Usage:
    python scripts/audit_builds.py
    python scripts/audit_builds.py --save-baseline
    python scripts/audit_builds.py --diff
    python scripts/audit_builds.py --limit 20
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.build_optimizer import compute_build_stat_summary  # noqa: E402
from src.build_sp_engine import optimize_sp_baseline_build  # noqa: E402
from src.evaluator import RivenEvaluation  # noqa: E402
from src.wfsim_bridge import build_wfsim_url, decode_wfsim_share_code  # noqa: E402

BENCHMARK_PATH = ROOT / "data" / "wfsim_benchmark_top.json"
WEAPONS_RIVEN_PATH = ROOT / "data" / "weapons_riven.json"
SNAPSHOT_PATH = ROOT / "data" / "audit_builds_last.json"


def _load_weapon_meta() -> Dict[str, Dict[str, Any]]:
    raw = json.loads(WEAPONS_RIVEN_PATH.read_text(encoding="utf-8")).get("weapons", {})
    by_slug: Dict[str, Dict[str, Any]] = {}
    for zh, info in raw.items():
        if isinstance(info, dict) and info.get("slug"):
            rec = dict(info)
            rec["zh_name"] = zh
            by_slug[str(info["slug"])] = rec
    return by_slug


def run_audit(limit: int = 0) -> Dict[str, Any]:
    bench = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    weapons = list(bench.get("weapons") or [])
    if limit > 0:
        weapons = weapons[:limit]
    w_meta = _load_weapon_meta()

    t0 = time.perf_counter()
    results: List[Dict[str, Any]] = []
    violations: List[str] = []
    overlap_sum = 0.0
    arc_hits = 0

    for item in weapons:
        slug = str(item.get("slug") or "")
        en_name = str(item.get("en_name") or "")
        zh_name = str(item.get("zh_name") or en_name)
        w_cls = str(item.get("weapon_class") or "rifle")
        ref_kpm = float(item.get("kpm") or 0.0)
        ref_mods = set(item.get("mods") or [])
        ref_arcs = set(item.get("arcanes") or [])

        meta = w_meta.get(slug, {})
        ev = RivenEvaluation(
            weapon_name=zh_name,
            weapon_name_en=en_name,
            weapon_slug=slug,
            weapon_class=w_cls,
            disposition=float(meta.get("disposition") or 1.0),
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=float(meta.get("crit_chance") or 0.22),
            weapon_crit_mult=float(meta.get("crit_mult") or 2.0),
            weapon_status_chance=float(meta.get("status_chance") or 0.22),
        )
        res = optimize_sp_baseline_build(ev, tier="sp_ready", use_riven=False)
        got_mods = list(res.mod_ids)
        got_arc = res.arcane.id if res.arcane is not None else ""
        summary = res.stat_summary or compute_build_stat_summary(
            ev,
            None,
            [s.mod for s in res.mods],
            res.arcane,
            scenario="steel_path",
            valence_element=res.valence_element,
            valence_bonus=res.valence_bonus,
        )
        elems = {str(x[0]).lower() for x in (getattr(summary, "element_breakdown", None) or ()) if x}

        # Hard invariants
        if len(got_mods) != len(set(got_mods)):
            violations.append(f"[DUP_MOD] {zh_name} ({slug}): {got_mods}")
        if len(got_mods) < 8:
            violations.append(f"[UNDERFILLED_{len(got_mods)}/8] {zh_name} ({slug}, {w_cls}): {got_mods}")
        good_armor_elems = {"viral", "corrosive", "heat", "magnetic", "toxin", "病毒", "腐蚀", "火焰", "磁力", "毒素"}
        if w_cls in ("rifle", "shotgun", "pistol") and elems and not (elems & good_armor_elems):
            violations.append(f"[ARMOR_BRICK] {zh_name} ({slug}): elems={sorted(elems)} mods={got_mods}")
        if w_cls in ("rifle", "shotgun", "pistol") and ("爆炸" in elems or "blast" in elems) and ("病毒" not in elems and "viral" not in elems and "腐蚀" not in elems and "corrosive" not in elems):
            violations.append(f"[ACCIDENTAL_BLAST] {zh_name} ({slug}): elems={sorted(elems)} mods={got_mods}")

        link = build_wfsim_url(
            ev,
            None,
            custom_mods=got_mods,
            custom_arcanes=[got_arc] if got_arc else [],
            custom_exilus=res.exilus_mod.id if res.exilus_mod else None,
            valence_element=res.valence_element,
            valence_bonus=res.valence_bonus,
            use_riven=False,
        )
        if not link.ok:
            violations.append(f"[WFSIM_URL_FAIL] {zh_name}: {link.error}")
        else:
            code = urllib.parse.parse_qs(urllib.parse.urlparse(link.url).query)["b"][0]
            payload = decode_wfsim_share_code(code)
            if not all(isinstance(x, str) for x in (payload[5] or [])):
                violations.append(f"[WFSIM_NON_STR_EVO] {zh_name}: {payload[5]}")

        overlap = len(ref_mods & set(got_mods))
        overlap_sum += overlap / max(1, len(ref_mods))
        arc_match = bool(got_arc and got_arc in ref_arcs)
        if arc_match:
            arc_hits += 1

        results.append(
            {
                "slug": slug,
                "zh_name": zh_name,
                "en_name": en_name,
                "weapon_class": w_cls,
                "ref_kpm": ref_kpm,
                "overlap": overlap,
                "ref_count": len(ref_mods),
                "arc_match": arc_match,
                "got_mods": got_mods,
                "ref_mods": list(item.get("mods") or []),
                "got_arc": got_arc,
                "ref_arcs": list(item.get("arcanes") or []),
                "elems": sorted(elems),
                "wfsim_url": link.url if link.ok else "",
            }
        )

    elapsed = time.perf_counter() - t0
    return {
        "count": len(results),
        "elapsed_sec": round(elapsed, 2),
        "avg_mod_overlap_pct": round(100.0 * overlap_sum / max(1, len(results)), 1),
        "arcane_hit_rate_pct": round(100.0 * arc_hits / max(1, len(results)), 1),
        "violations": violations,
        "results": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Batch audit local build optimizer against WFSim Top-KPM benchmarks.")
    ap.add_argument("--limit", type=int, default=0, help="Only audit top N weapons by KPM (0 = all).")
    ap.add_argument("--save-baseline", action="store_true", help="Save current results as diff baseline.")
    ap.add_argument("--diff", action="store_true", help="Show only weapons whose builds changed since last baseline.")
    args = ap.parse_args()

    report = run_audit(limit=args.limit)
    print(
        f"=== Build Optimizer Audit ({report['count']} weapons in {report['elapsed_sec']}s) ===\n"
        f"  WFSim #1 Mod Overlap : {report['avg_mod_overlap_pct']}%\n"
        f"  WFSim #1 Arcane Match: {report['arcane_hit_rate_pct']}%\n"
        f"  Hard Rule Violations : {len(report['violations'])}"
    )
    for v in report["violations"]:
        print("  !", v)

    if args.diff and SNAPSHOT_PATH.exists():
        prev = {r["slug"]: r for r in json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8")).get("results", [])}
        changed = []
        for r in report["results"]:
            p = prev.get(r["slug"])
            if p and (p["got_mods"] != r["got_mods"] or p["got_arc"] != r["got_arc"]):
                changed.append((p, r))
        print(f"\n--- Diff vs last baseline: {len(changed)} weapons changed ---")
        for p, r in changed:
            print(f"  {r['zh_name']} ({r['slug']}): overlap {p['overlap']}/8 -> {r['overlap']}/8 | arc {p['got_arc']} -> {r['got_arc']}")
            print(f"    OLD: {p['got_mods']}")
            print(f"    NEW: {r['got_mods']}")
    else:
        print("\n--- Lowest Overlap (Top 10 to inspect) ---")
        by_gap = sorted(report["results"], key=lambda r: (r["overlap"], -r["ref_kpm"]))[:10]
        for r in by_gap:
            print(
                f"  {r['zh_name']:14s} ({r['weapon_class']:7s} | {r['ref_kpm']:5.1f} KPM) "
                f"overlap={r['overlap']}/{r['ref_count']} arc={'OK' if r['arc_match'] else r['got_arc'] + ' vs ' + '/'.join(r['ref_arcs'])}"
            )
            print(f"    GOT: {r['got_mods']}")
            print(f"    REF: {r['ref_mods']}")

    if args.save_baseline:
        SNAPSHOT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nSaved diff baseline to {SNAPSHOT_PATH}")

    return 1 if report["violations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
