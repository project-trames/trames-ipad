"""Pool equal-size transfers; resample seeds in pairs, never packets."""
import argparse
import csv
import hashlib
import math
import random
from collections import defaultdict

from run import DETERMINISTIC, POLICIES, SEEDED, folder

PAIRS = [("adaptive", s) for s in ("stock", "matched", "prior", "constant", "mild")]
PAIRS += [("rate", s) for s in ("stock", "rate_matched", "rate_strong", "rate_mild")]
PAIRS += [("inner600", "stock"), ("outer100", "stock")]
DRAWS = 4000


def load(path):
    groups = defaultdict(dict)
    with path.open() as source:
        for r in csv.DictReader(source):
            key = r.pop("case"), r.pop("policy")
            seed = int(r.pop("seed"))
            row = {k: int(v) for k, v in r.items()}
            assert seed not in groups[key]
            emitted = sum(row[k] for k in ("bytes", "inner_retx", "outer_retx",
                                           "encapsulation", "outer_headers"))
            assert emitted == row["wire"] + row["fifo_payload"]
            groups[key][seed] = row
    assert len(groups) == len(POLICIES) * (len(DETERMINISTIC) + len(SEEDED))
    assert len({r["bytes"] for rows in groups.values() for r in rows.values()}) == 1
    return groups


def summarize(rows):
    n = len(rows)

    def total(col):
        return sum(r[col] for r in rows)

    cuts = [r["mean_beta_bp"] for r in rows if r["loss_events"]]
    return [
        n, total("bytes") * 0.008 / total("ms"), 100 * total("bytes") / total("wire"),
        100 * total("inner_retx") / total("bytes"), sum(r["inner_retx"] > 0 for r in rows),
        total("inner_rto"), 100 * total("outer_retx") / total("bytes"), total("outer_rto"),
        total("hol_ms") / n, sorted(r["max_stall_ms"] for r in rows)[math.ceil(n * 0.95) - 1],
        total("fifo_drops") / n, total("random_drops") / n, total("burst_drops") / n,
        total("loss_events") / n, sum(cuts) / len(cuts) / 1e4 if cuts else "",
        total("k_ppm") / n / 1e6 if total("k_ppm") else "",
    ]


def bootstrap(rows, draws):
    # Offsets in every draw refer to the same sorted seed list for both policies.
    def sums(name):
        values = [r[name] for r in rows]
        yield sum(values)
        for draw in draws:
            yield sum(map(values.__getitem__, draw))

    return list(zip(sums("ms"), sums("wire"), sums("inner_retx")))


def contrast(a, b, size):
    def differences(x, y):
        return (100 * (y[0] / x[0] - 1),
                100 * size * (1 / x[1] - 1 / y[1]),
                100 * (x[2] - y[2]) / size)

    results = []
    for col in zip(*(differences(x, y) for x, y in zip(a, b))):
        boot = sorted(col[1:])
        results.extend([col[0], boot[DRAWS // 40 - 1], boot[39 * DRAWS // 40 - 1]])
    return results


def write(path, header, rows):
    with path.open("w") as dest:
        writer = csv.writer(dest, lineterminator="\n")
        writer.writerow(header.split(","))
        for row in rows:
            writer.writerow([f"{x:.6f}" if isinstance(x, float) else x for x in row])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kib", type=int, default=4096)
    kib = p.parse_args().kib
    dest = folder(kib)
    path = dest / "runs.csv"
    groups = load(path)
    assert next(iter(groups["clean", "stock"].values()))["bytes"] == kib * 1024
    print("runs.csv sha256", hashlib.sha256(path.read_bytes()).hexdigest())
    summary, pairs = [], []
    for case in DETERMINISTIC + SEEDED:
        seeds = sorted(groups[case, "stock"])
        n = len(seeds)
        assert n and (case not in DETERMINISTIC or n == 1)
        if case in SEEDED:
            assert seeds == sorted(groups[SEEDED[0], "stock"])
        rng = random.Random(20261229)
        draws = [rng.choices(range(n), k=n) for _ in range(DRAWS)] if n > 1 else []
        totals = {}
        for policy in POLICIES:
            values = groups[case, policy]
            assert sorted(values) == seeds
            rows = [values[s] for s in seeds]
            summary.append([case, policy, *summarize(rows)])
            if draws and policy != "direct":
                totals[policy] = bootstrap(rows, draws)
        if draws:
            size = n * groups[case, "stock"][seeds[0]]["bytes"]
            for test, ref in PAIRS:
                wins = sum(groups[case, test][s]["ms"] < groups[case, ref][s]["ms"] for s in seeds)
                ties = sum(groups[case, test][s]["ms"] == groups[case, ref][s]["ms"] for s in seeds)
                pairs.append([case, test, ref, n, wins, ties,
                              *contrast(totals[test], totals[ref], size)])
    write(dest / "summary.csv",
          "case,policy,runs,goodput_mbps,efficiency_pct,inner_retx_pct,inner_retx_runs,"
          "inner_rto_total,outer_retx_pct,outer_rto_total,mean_hol_ms,p95_max_stall_ms,"
          "mean_fifo_drops,mean_random_drops,mean_burst_drops,mean_cuts,mean_beta,mean_k", summary)
    write(dest / "paired.csv",
          "case,test,reference,runs,faster,tied,goodput_delta_pct,g_lo,g_hi,"
          "efficiency_delta_pp,e_lo,e_hi,inner_retx_delta_pp,i_lo,i_hi", pairs)


if __name__ == "__main__":
    main()
