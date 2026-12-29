"""Run identical file transfers in a fixed order and retain every trial."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import subprocess

from build import OUT, build

DETERMINISTIC = ("clean", "shallow", "pulse")
SEEDED = ("random", "long", "burst", "mixed")
POLICIES = ("adaptive", "rate", "direct", "stock", "prior", "matched", "constant",
            "mild", "inner600", "outer100", "rate_strong", "rate_matched", "rate_mild")
COLUMNS = (
    "case,seed,policy,bytes,ms,wire,inner_retx,inner_rto,outer_retx,outer_rto,"
    "hol_ms,max_stall_ms,fifo_drops,random_drops,burst_drops,loss_events,"
    "mean_beta_bp,first_cut_ms,first_inner_rto_ms,first_outer_rto_ms,"
    "outer_headers,encapsulation,fifo_payload,k_ppm"
)


def one(job):
    case, seed, kib = job
    text = subprocess.check_output(
        [OUT / "tunnel", case, str(seed), str(kib)], text=True)
    rows = list(csv.reader(text.splitlines()))
    assert [r[2] for r in rows] == list(POLICIES)
    for row in rows:
        assert len(row) == len(COLUMNS.split(","))
        assert row[:2] == [case, str(seed)] and int(row[3]) == kib * 1024
    return text


def folder(kib):
    return OUT if kib == 4096 else OUT / f"{kib}KiB"


def run(jobs, seeds, kib):
    path = folder(kib) / "runs.csv"
    path.parent.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=jobs) as pool, path.with_suffix(".tmp").open("w") as f:
        print(COLUMNS, file=f)
        for case in DETERMINISTIC + SEEDED:
            group = seeds if case in SEEDED else seeds[:1]
            for result in pool.map(one, [(case, s, kib) for s in group]):
                f.write(result)
            print(case, len(group) * len(POLICIES), "transfers verified", flush=True)
    path.with_suffix(".tmp").replace(path)
    return path


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--runs", type=int, default=256, help="seeds per stochastic link")
    p.add_argument("--start", type=int, default=1000)
    p.add_argument("--kib", type=int, default=4096)
    args = p.parse_args()
    if min(args.jobs, args.runs, args.kib) < 1 or args.start < 0:
        p.error("positive sizes and nonnegative seed required")
    build()
    print(run(args.jobs, range(args.start, args.start + args.runs), args.kib))
