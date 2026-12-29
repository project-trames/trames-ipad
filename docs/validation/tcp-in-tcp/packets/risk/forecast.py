"""Shrink sparse Bernoulli cells to the estimate of their parent group."""
from collections import Counter
import csv

from experiment import AGES, CELLS, ROOT, read

# Nested partitions of the sender state. See Sender::observe for the bit layout.
BITS = (0, 2, 3, 5, 6, 8, 9)
STRENGTH = 20
THRESHOLD = .10


def fit():
    counts, hits = Counter(), Counter()
    for r in read("fit", "E"):
        for bits in BITS:
            key = r["age"], bits, r["cell"] % (1 << bits)
            counts[key] += 1
            hits[key] += int(r["events"] > 0)
    table = {}
    for age in AGES:
        for cell in range(CELLS):
            for bits in BITS:
                key = age, bits, cell % (1 << bits)
                n, y = counts[key], hits[key]
                if bits == 0:
                    p = (y + .5) / (n + 1)
                    base = p
                else:
                    p = (y + STRENGTH * p) / (n + STRENGTH)
                if bits == 2:
                    rtt = p
            table[age, cell] = (base, rtt, p)
    return table


def freeze():
    table = fit()
    candidates, alarms = Counter(), Counter()
    for r in read("fit", "E"):
        age, cell = r["age"], r["cell"]
        group = age, cell % 4
        candidates[group] += 1
        alarms[group] += int(table[age, cell][-1] >= THRESHOLD)
    rule = ROOT / "rules.txt"
    with rule.open("w") as dest:
        for age in (120, 200):
            rates = [table[age, i][-1] for i in range(CELLS)]
            print(f"risk{age}", age, *[1_000_000 * int(p >= THRESHOLD) for p in rates], file=dest)
            control = [round(1e6 * alarms[age, i % 4] / max(1, candidates[age, i % 4]))
                       for i in range(CELLS)]
            print(f"coin{age}", age, *control, file=dest)
            print(f"all{age}", age, *([1_000_000] * CELLS), file=dest)
    with (ROOT / "risk.csv").open("w") as dest:
        writer = csv.writer(dest, lineterminator="\n")
        writer.writerow(["age", "cell", "age_only", "age_srtt", "full"])
        for key, row in table.items():
            writer.writerow([*key, *row])
    return rule


def wait_rules():
    # Freeze the very same 120 ms gate and change only the time of the copy.
    base = (ROOT / "rules.txt").read_text()
    rule = ROOT / "follow.txt"
    with rule.open("w") as dest:
        dest.write(base)
        for line in base.splitlines():
            name, age, rates = line.split(maxsplit=2)
            if age == "120":
                print(name.replace("120", "_wait"), age, rates, file=dest)
    return rule
