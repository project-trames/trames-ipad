"""Score held-out forecasts, single-copy replays and online policies separately."""
import csv
import random
import statistics
from collections import Counter, defaultdict
from functools import lru_cache

from experiment import AGES, KNOWN, ROOT, SHIFT, SPLITS, read
from forecast import THRESHOLD, fit
from report import DRAWS, bootstrap, contrast, write

GROUPS = {"known": KNOWN, **{case: (case,) for case in KNOWN + SHIFT}}
POLICIES = ("stock", "risk120", "coin120", "all120", "risk200", "coin200", "all200")
WAIT = ("risk_wait", "coin_wait", "all_wait")


def modes(split):
    if split == "fit":
        return POLICIES[:1]
    if split.startswith("confirm"):
        return ("stock", "risk_wait", "coin_wait")
    return POLICIES + WAIT if split == "follow" else POLICIES


@lru_cache(maxsize=None)
def draws(n):
    rng = random.Random(20261229)
    return [rng.choices(range(n), k=n) for _ in range(DRAWS)]


def trials(split):
    # Validate event labels again from the separate raw timer stream.
    names, seeds, kib = SPLITS[split]
    times, stats, replays = defaultdict(list), {}, {}
    for t in read(split, "T"):
        times[t["case"], t["seed"]].append(t["ms"])
    for r in read(split, "S"):
        key = r["case"], r["seed"], r["policy"]
        assert key not in stats and r["bytes"] == kib * 1024
        assert r["copies"] >= r["dropped"] >= 0
        stats[key] = r
    policies = modes(split)
    assert set(stats) == {(c, s, p) for c in names for s in seeds for p in policies}
    for c in names:
        for s in seeds:
            stock = stats[c, s, "stock"]
            assert stock["inner_rto"] == len(times[c, s])
            for p in policies:
                r = stats[c, s, p]
                if not r["copies"]:
                    assert r == dict(stock, policy=p)
    kinds = () if split == "fit" or split.startswith("confirm") else ("D",)
    if split == "follow":
        kinds += ("L",)
    for kind in kinds:
        for r in read(split, kind):
            key = kind, r["case"], r["seed"], r["age"], r["ms"]
            assert key not in replays
            replays[key] = r
    windows, prev = defaultdict(list), {}
    for r in read(split, "E"):
        c, s, age, t = r["case"], r["seed"], r["age"], r["ms"]
        key = c, s, age
        assert age in AGES and t >= prev.get(key, 0) and r["until"] > t
        prev[key] = r["until"]
        inside = [ms for ms in times[c, s] if t < ms < r["until"]]
        assert len(inside) == r["events"] and r["lead"] == (inside[0] - t if inside else 0)
        if inside and kinds:
            d = replays.pop(("D", c, s, age, t))
            d["fewer"] = d["inner_rto"] < stats[c, s, "stock"]["inner_rto"]
            d["more"] = d["inner_rto"] > stats[c, s, "stock"]["inner_rto"]
            r["replay"] = d
            if split == "follow" and age == 120 and r["lead"] > 2 * max(1, r["srtt"]):
                r["delayed"] = replays.pop(("L", c, s, age, t))
        windows[c, age].append(r)
    assert not replays
    print(split, len(stats), "files,", sum(len(a) for a in windows.values()), "windows,",
          sum(map(len, times.values())), "stock RTOs,",
          sum(("replay" in r) + ("delayed" in r) for w in windows.values() for r in w),
          "single-copy replays")
    return stats, windows


def pct(a, b):
    return 100 * a / b if b else ""


def ap(rows, idx):
    # Precision at each distinct score, weighted by its increment in recall.
    groups = defaultdict(Counter)
    for r in rows:
        groups[r["pred"][idx]][bool(r["events"])] += 1
    n = hits = 0
    weighted = 0.
    for _, labels in sorted(groups.items(), reverse=True):
        n += sum(labels.values())
        hits += labels[True]
        weighted += labels[True] * hits / n
    return pct(weighted, hits)


def brier(rows, seeds):
    # Pair entire files. In the pooled comparison carry all four links for
    # the same seed together, even when one link has no eligible window.
    losses = [[0.] * 3 for _ in seeds]
    for r in rows:
        entry = losses[r["seed"] - seeds[0]]
        for i, p in enumerate(r["pred"]):
            entry[i] += (p - bool(r["events"])) ** 2
    age, rtt, full = map(sum, zip(*losses))
    base = [r[1] for r in losses]
    test = [r[2] for r in losses]
    skill = []
    for indexes in draws(len(seeds)):
        b = sum(map(base.__getitem__, indexes))
        if b:
            skill.append(100 * (1 - sum(map(test.__getitem__, indexes)) / b))
    skill.sort()
    return [age / len(rows), rtt / len(rows), full / len(rows), 100 * (1 - full / rtt),
            skill[(len(skill) - 1) // 40], skill[(39 * len(skill) - 1) // 40]]


def forecasts(split, stats, windows, table, scores, cards, replays):
    seeds = SPLITS[split][1]
    for group, cases in GROUPS.items():
        total = sum(stats[c, s, "stock"]["inner_rto"] for s in seeds for c in cases)
        for age in AGES:
            rows = [r for c in cases for r in windows[c, age]]
            if not rows:
                continue
            key = [split, group, age]
            for r in rows:
                r["pred"] = table[age, r["cell"]]
            positive = [r for r in rows if r["events"]]
            alerts = [r for r in rows if r["pred"][-1] >= THRESHOLD]
            correct = [r for r in alerts if r["events"]]
            covered = sum(r["events"] for r in correct)
            scores.append(key + [len(rows), len(positive), total, sum(r["events"] for r in rows),
                                 len(alerts), len(correct), covered, pct(len(positive), len(rows)),
                                 pct(len(correct), len(alerts)), pct(len(correct), len(positive)),
                                 pct(covered, total), sum(r["lead"] >= r["srtt"] for r in correct),
                                 statistics.median(r["lead"] for r in correct) if correct else "",
                                 ap(rows, 1), ap(rows, 2), *brier(rows, seeds)])
            bounds = (0, .01, .05, .10, .20, .50, 1.)
            for lo, hi in zip(bounds, bounds[1:]):
                members = [r for r in rows if lo <= r["pred"][-1] < hi]
                if members:
                    cards.append(key + [lo, hi, len(members),
                                        100 * statistics.mean(r["pred"][-1] for r in members),
                                        pct(sum(r["events"] > 0 for r in members), len(members))])
            # No change of endpoint after acting. Judge whether the original
            # at-risk interval still contains a timeout, and check full files.
            replays.append(key + [
                len(positive), sum(r["replay"]["dropped"] for r in positive),
                sum(r["replay"]["resumed"] < r["until"] for r in positive),
                sum(r["replay"]["left"] == 0 for r in positive),
                sum(r["replay"]["fewer"] for r in positive),
                sum(r["replay"]["more"] for r in positive),
                len(correct), sum(r["replay"]["dropped"] for r in correct),
                sum(r["replay"]["left"] == 0 for r in correct)])


def first_actions(split, windows, stats, table):
    # Nothing can have changed the trace before its first intervention.
    # Check the Rust gate and cancellation against Python on every file.
    for policy in modes(split):
        if policy == "stock" or policy.startswith("coin"):
            continue
        wait = policy.endswith("_wait")
        age = 120 if wait else int(policy[-3:])
        triggered = set()
        for c in SPLITS[split][0]:
            for r in windows[c, age]:
                if wait and r["ms"] + 2 * max(1, r["srtt"]) >= r["until"]:
                    continue
                if policy.startswith("all") or table[age, r["cell"]][-1] >= THRESHOLD:
                    triggered.add((c, r["seed"]))
        assert triggered == {(c, s) for (c, s, p), r in stats.items() if p == policy and r["copies"]}


def delayed(windows, out):
    for group, cases in GROUPS.items():
        rows = [r for c in cases for r in windows[c, 120] if r["events"]]
        for kind, items in (("positive", rows),
                            ("true_alert", [r for r in rows if r["pred"][-1] >= THRESHOLD])):
            late = [r["delayed"] for r in items if "delayed" in r]
            out.append([group, kind, len(items), sum(r["replay"]["dropped"] for r in items),
                        sum(r["replay"]["left"] == 0 for r in items), len(late),
                        sum(r["dropped"] for r in late), sum(r["left"] == 0 for r in late)])


def effects(split, stats, summary, pairs):
    seeds = SPLITS[split][1]
    for group, cases in GROUPS.items():
        if cases[0] not in SPLITS[split][0]:
            continue
        paired, timeouts = {}, {}
        for policy in modes(split):
            rows = [{k: sum(stats[c, s, policy][k] for c in cases)
                     for k in ("bytes", "ms", "wire", "inner_retx", "inner_rto", "copies", "dropped")}
                    for s in seeds]
            cols = {k: sum(r[k] for r in rows) for k in rows[0]}
            size = cols["bytes"]
            summary.append([split, group, policy, len(seeds) * len(cases),
                            size * .008 / cols["ms"], pct(size, cols["wire"]),
                            pct(cols["inner_retx"], size), cols["inner_rto"],
                            cols["copies"], cols["dropped"]])
            paired[policy] = bootstrap(rows, draws(len(seeds)))
            timeouts[policy] = [r["inner_rto"] for r in rows]
        for policy in modes(split)[1:]:
            refs = ["stock"]
            if policy.startswith("risk"):
                refs.append(policy.replace("risk", "coin"))
            if policy == "risk_wait" and "risk120" in paired:
                refs.append("risk120")
            for ref in refs:
                diff = [a - b for a, b in zip(timeouts[policy], timeouts[ref])]
                boot = sorted(sum(map(diff.__getitem__, d)) for d in draws(len(seeds)))
                scale = 100 / (len(seeds) * len(cases))
                pairs.append([split, group, policy, ref,
                              *contrast(paired[policy], paired[ref], size), scale * sum(diff),
                              scale * boot[DRAWS // 40 - 1], scale * boot[39 * DRAWS // 40 - 1]])


def main():
    trials("fit")
    trials("check")
    table = fit()
    with (ROOT / "risk.csv").open() as src:
        frozen = {(int(r[0]), int(r[1])): tuple(map(float, r[2:])) for r in list(csv.reader(src))[1:]}
    assert table == frozen
    scores, cards, replays, summary, pairs = [], [], [], [], []
    wait = []
    for split in ("test", "large", "follow", "confirm", "confirm8"):
        stats, windows = trials(split)
        first_actions(split, windows, stats, table)
        if not split.startswith("confirm"):
            forecasts(split, stats, windows, table, scores, cards, replays)
        effects(split, stats, summary, pairs)
        if split == "follow":
            delayed(windows, wait)
    write(ROOT / "wait.csv",
          "group,scope,windows,immediate_dropped,immediate_cleared,still_before_first_rto,"
          "deferred_dropped,deferred_cleared", wait)
    write(ROOT / "forecast.csv",
          "split,group,age,windows,positive_windows,total_rtos,eligible_rtos,alerts,true_alerts,"
          "covered_rtos,prevalence_pct,precision_pct,recall_pct,rtos_covered_pct,"
          "true_alerts_one_srtt,median_lead_ms,ap_srtt_pct,ap_full_pct,"
          "brier_age,brier_srtt,brier_full,skill_vs_srtt_pct,lo,hi", scores)
    write(ROOT / "calibration.csv",
          "split,group,age,low,high,windows,predicted_pct,observed_pct", cards)
    write(ROOT / "replay.csv",
          "split,group,age,replays,dropped,earlier_ack,clear_original_interval,"
          "fewer_file_rtos,more_file_rtos,true_alerts,dropped_among_alerts,cleared_among_alerts", replays)
    write(ROOT / "outcomes.csv",
          "split,group,policy,files,goodput_mbps,efficiency_pct,inner_retx_pct,"
          "inner_rtos,copies,dropped", summary)
    write(ROOT / "paired.csv",
          "split,group,policy,reference,goodput_delta_pct,g_lo,g_hi,"
          "efficiency_delta_pp,e_lo,e_hi,inner_retx_delta_pp,i_lo,i_hi,"
          "inner_rto_delta_per_100_files,r_lo,r_hi", pairs)


if __name__ == "__main__":
    main()
