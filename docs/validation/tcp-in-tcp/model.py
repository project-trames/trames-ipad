"""Two serial rate limits with delayed feedback. Synthetic fluid model, no sockets."""
import argparse
import csv
import math
import random
import statistics
import sys
from dataclasses import dataclass
from typing import NamedTuple


# Rates are relative to the fixed operating point. One slot at that rate
# is also the unit of queue occupancy. Neither controller is told capacity.
TARGET = 0.30
STRONG, WEAK = 0.90, 0.50
PRIOR = 0.10
SCALE = 0.06
PROFILE = (1.00, 0.75, 0.95, 0.80)


@dataclass(frozen=True)
class Config:
    outer_delay: int = 1
    inner_delay: int = 2
    inner_gain: float = 0.40
    buffer: float = 0.80
    noise: float = 0.015
    decay: float = 0.98
    scale_delay: bool = False

    def __post_init__(self):
        if min(self.outer_delay, self.inner_delay) < 0:
            raise ValueError("delays must be nonnegative")
        if not all(map(math.isfinite, (self.buffer, self.decay, self.inner_gain, self.noise))):
            raise ValueError("parameters must be finite")
        if not (0 < self.buffer and 0 <= self.decay <= 1 and
                self.inner_gain >= 0 and self.noise >= 0):
            raise ValueError("invalid queue size, decay, gain or noise")

    def gain(self, p):
        # For d >= 1 this optional envelope guarantees d * max(k) < 1.
        divisor = max(1, self.outer_delay) if self.scale_delay else 1
        return (STRONG - (STRONG - WEAK) * p) / divisor


def critical_gain(delay):
    """First unit-circle crossing of z**delay * (z - 1) + gain."""
    return 2 * math.sin(math.pi / (4 * delay + 2))


class Observer:
    """Discounted Gaussian scores relative to a zero-change predictor.

    Only admitted writes, buffer occupancy and delayed network queue samples
    are visible. An observation made in slot t first affects slot t + 1.
    """
    def __init__(self, decay):
        self.decay = decay
        # Predict from the local queue alone or both queues, with unknown
        # gain and an extra lag relative to the outer observation.
        self.models = [(both, h, lag) for both in (False, True)
                       for h in (0.25, 0.50) for lag in range(3)]
        self.scores = [0.0] * len(self.models)
        self.history = []

    def observe(self, admitted, full, local, network):
        self.history.append((admitted, full, local, network))
        self.history = self.history[-4:]
        self.scores = [s * self.decay for s in self.scores]
        if len(self.history) == 4 and not (full or self.history[-2][1]):
            delta = admitted - self.history[-2][0]
            for j, (both, h, lag) in enumerate(self.models):
                a, b = self.history[-2 - lag], self.history[-1 - lag]
                mu = -h * (b[2] - a[2] + (b[3] - a[3] if both else 0))
                self.scores[j] += mu * (delta - 0.5 * mu) / SCALE**2

    @property
    def p(self):
        # Null, local-only, both. Shift all log weights before exponentiating.
        offset = max(0.0, max(self.scores))
        weights = [math.exp(s - offset) for s in self.scores]
        half = len(weights) // 2
        both = PRIOR * sum(weights[half:]) / half
        local_only = 0.40 * sum(weights[:half]) / half
        return both / (0.50 * math.exp(-offset) + local_only + both)


class Step(NamedTuple):
    t: int
    capacity: float
    offered: float
    admitted: float
    sent: float
    delivered: float
    buffer: float
    network: float
    full: bool
    p: float
    k: float


def transfer(config, obs, t, c, u, local, network, lagged_b, lagged_q,
             fixed=None, guard=True):
    """Move fluid, then provide the observer with the allowed measurements."""
    p = obs.p
    k = config.gain(p) if fixed is None else fixed
    limit = max(0.0, 1 - k * (lagged_q - TARGET))
    x = min(limit, local + u)
    y = min(c, network + x)
    b = min(config.buffer, local + u - x)
    q = network + x - y
    full = b >= config.buffer
    a = b - local + x if full else u
    obs.observe(a, full and guard, lagged_b, lagged_q)
    return Step(t, c, u, a, x, y, b, q, full, p, k)


def simulate(source="both", config=Config(), seed=0, fixed=None, *,
             guard=True, capacities=None, replay=None):
    """Return slot records with end-of-slot queues and start-of-slot p, k."""
    if capacities is None:
        capacities = [c for _ in range(3) for c in PROFILE for _ in range(40)]
    rng = random.Random(seed)
    obs = Observer(config.decay)
    q, b, rows = [TARGET], [0.0], []
    for t, c in enumerate(capacities):
        i = max(0, t - config.inner_delay)
        j = max(0, t - config.outer_delay)
        if replay is not None:
            u = replay[t]
        else:
            kind = source
            if kind == "switch":
                kind = "both" if t < 2 * len(capacities) // 3 else "none"
            signal = {"both": b[i] + q[i] - TARGET, "local": b[i], "none": 0.0}[kind]
            u = max(0.0, 1 - config.inner_gain * signal + rng.gauss(0, config.noise))

        s = transfer(config, obs, t, c, u, b[t], q[t], b[j], q[j], fixed, guard)
        b.append(s.buffer)
        q.append(s.network)
        rows.append(s)
    return rows


def metrics(rows):
    n = len(rows)
    totals = sorted(s.buffer + s.network for s in rows)
    return {
        "p": statistics.fmean(s.p for s in rows),
        "k": statistics.fmean(s.k for s in rows),
        "util_%": 100 * sum(s.delivered for s in rows) / sum(s.capacity for s in rows),
        "buffer": statistics.fmean(s.buffer for s in rows),
        "network": statistics.fmean(s.network for s in rows),
        "total": statistics.fmean(totals),
        "p95": totals[math.ceil(0.95 * n) - 1],
        "variation": sum(abs(a.sent - b.sent) for a, b in zip(rows, rows[1:])) / (n - 1),
        "full_%": 100 * sum(s.full for s in rows) / n,
    }


def compare(source, config, runs):
    samples = {}
    for seed in range(runs):
        auto = metrics(simulate(source, config, seed))
        samples.setdefault("adaptive", []).append(auto)
        # The matched gain uses hindsight. It checks whether a lower constant
        # gain accounts for the result without giving the predictor a free win.
        for policy, k in (("strong", config.gain(0)), ("prior", config.gain(PRIOR)),
                          ("matched", auto["k"]), ("weak", config.gain(1))):
            samples.setdefault(policy, []).append(metrics(simulate(source, config, seed, k)))
        # Same fixed strong trajectory as 'strong', but don't censor full writes.
        raw = simulate(source, config, seed, config.gain(0), guard=False)
        samples.setdefault("uncensored", []).append(metrics(raw))
    for policy, group in samples.items():
        yield policy, {key: statistics.fmean(m[key] for m in group) for key in group[0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=32)
    parser.add_argument("--outer-delay", type=int, default=1)
    parser.add_argument("--inner-delay", type=int, default=2)
    parser.add_argument("--inner-gain", type=float, default=0.4)
    parser.add_argument("--buffer", type=float, default=0.8)
    parser.add_argument("--noise", type=float, default=0.015)
    parser.add_argument("--decay", type=float, default=0.98)
    parser.add_argument("--scale-delay", action="store_true",
                        help="divide policy gains by max(1, outer_delay)")
    parser.add_argument("--trace", choices=["both", "local", "none", "switch"])
    parser.add_argument("--seed", type=int, default=0, help="trace seed")
    parser.add_argument("--fixed", type=float, help="absolute gain for trace (overrides policy)")
    args = parser.parse_args()
    if args.runs < 1 or (args.fixed is not None and not args.trace):
        parser.error("runs must be positive and --fixed requires --trace")
    if args.fixed is not None and not (math.isfinite(args.fixed) and args.fixed >= 0):
        parser.error("fixed gain must be finite and nonnegative")
    config = Config(args.outer_delay, args.inner_delay, args.inner_gain,
                    args.buffer, args.noise, args.decay, args.scale_delay)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    if args.trace:
        writer.writerow(Step._fields)
        writer.writerows(simulate(args.trace, config, args.seed, args.fixed))
        return
    header = True
    for source in ("both", "local", "none", "switch"):
        for policy, summary in compare(source, config, args.runs):
            if header:
                writer.writerow(("source", "policy", *summary))
                header = False
            writer.writerow((source, policy, *(f"{v:.6f}" for v in summary.values())))


if __name__ == "__main__":
    main()
