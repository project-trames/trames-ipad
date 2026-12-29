"""Fit an ACK-stall forecast, freeze decisions, then replay independent files."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build import OUT, build

ROOT = OUT / "risk"
KNOWN = ("random", "long", "burst", "mixed")
SHIFT = ("vary", "reverse")
AGES = (80, 120, 160, 200)
CELLS = 512
HEADERS = {
    "S": "policy,bytes,ms,wire,inner_retx,inner_rto,outer_retx,outer_rto,hol_ms,stall_ms,copies,dropped",
    "T": "ms",
    "E": "age,ms,until,srtt,cell,lead,events",
    "D": "age,ms,dropped,resumed,left,inner_rto,inner_retx",
    "L": "age,ms,dropped,resumed,left,inner_rto,inner_retx",
}
# No file is shared between fitting, evaluation or the size check.
SPLITS = {
    "fit": (KNOWN, range(3000, 3512), 4096),
    "test": (KNOWN + SHIFT, range(4000, 4256), 4096),
    "large": (KNOWN + SHIFT, range(5000, 5064), 8192),
    "check": (("clean", "shallow", "pulse"), [6000], 4096),
    "follow": (KNOWN + SHIFT, range(7000, 7256), 4096),
    "confirm": (KNOWN, range(8000, 9024), 4096),
    "confirm8": (KNOWN, range(10000, 10512), 8192),
}


def one(job):
    case, seed, kib, rule, replay = job
    cmd = [OUT / "tunnel", "risk", case, str(seed), str(kib)]
    if rule:
        cmd.append(rule)
        if not replay:
            cmd.append("--no-replay")
    lines = subprocess.check_output(cmd, text=True).splitlines()
    return case, seed, lines


def collect(split, jobs, rule=None):
    cases, seeds, kib = SPLITS[split]
    directory = ROOT / split
    directory.mkdir(parents=True, exist_ok=True)
    policies = ["stock"]
    if rule:
        policies.extend(line.split()[0] for line in rule.read_text().splitlines())
    files = {k: (directory / (k + ".tmp")).open("w") for k in HEADERS}
    replay = not split.startswith("confirm")
    for k, head in HEADERS.items():
        print("case,seed," + head, file=files[k])
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for case in cases:
            for c, seed, lines in pool.map(one, [(case, s, kib, rule, replay) for s in seeds]):
                assert c == case
                assert [r.split(",")[1] for r in lines if r.startswith("S,")] == policies
                for line in lines:
                    kind, row = line.split(",", 1)
                    assert row.count(",") == HEADERS[kind].count(",")
                    print(f"{c},{seed},{row}", file=files[kind])
            print(split, case, len(seeds) * len(policies), "transfers verified", flush=True)
    for k, file in files.items():
        file.close()
        Path(file.name).replace(directory / (k + ".csv"))


def read(split, kind):
    with (ROOT / split / (kind + ".csv")).open() as source:
        for row in csv.DictReader(source):
            yield {k: v if k in ("case", "policy") else int(v) for k, v in row.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=4)
    stages = ("all", "fit", "eval", "follow", "confirm")
    parser.add_argument("--stage", choices=stages, default="all")
    args = parser.parse_args()
    if args.stage in ("all", "fit"):
        build()
        collect("fit", args.jobs)
    if args.stage in ("all", "eval"):
        from forecast import freeze
        rule = freeze()
        for split in ("check", "test", "large"):
            collect(split, args.jobs, rule)
    if args.stage in ("all", "follow"):
        from forecast import wait_rules
        collect("follow", args.jobs, wait_rules())
    if args.stage in ("all", "confirm"):
        rule = ROOT / "confirm.txt"
        with rule.open("w") as dest:
            for line in (ROOT / "follow.txt").read_text().splitlines():
                if line.startswith(("risk_wait ", "coin_wait ")):
                    print(line, file=dest)
        for split in ("confirm", "confirm8"):
            collect(split, args.jobs, rule)
