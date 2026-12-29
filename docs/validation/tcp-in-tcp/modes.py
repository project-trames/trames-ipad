"""Optional numerical check of the closed-loop linearization. Requires NumPy."""
import numpy as np

from model import Config, Observer, PRIOR, TARGET, critical_gain, transfer


def radius(g, d):
    coefficients = np.zeros(d + 2)
    coefficients[:2] = [1, -1]
    coefficients[-1] += g
    return max(abs(np.roots(coefficients)))


def check(cfg, c=0.94):
    d, i = cfg.outer_delay, cfg.inner_delay
    k = cfg.gain(PRIOR)
    q_star = TARGET + (1 - c) / k
    b_star = (1 - c) / cfg.inner_gain - (1 - c) / k
    assert 0 < b_star < cfg.buffer

    # Newest first. Retain enough history to reconstruct all three lags,
    # including the previous endpoint of the oldest difference.
    n = max(i, d + 3) + 1
    base = np.array([q_star] * n + [b_star] * n + [c] * 3 + Observer(cfg.decay).scores)

    def advance(state):
        q, b, a, scores = np.split(state, [n, 2 * n, 2 * n + 3])
        obs = Observer(cfg.decay)
        obs.scores = list(scores)
        obs.history = [(a[j - 1], False, b[d + j], q[d + j]) for j in (3, 2, 1)]
        u = max(0, 1 - cfg.inner_gain * (q[i] + b[i] - TARGET))
        s = transfer(cfg, obs, 0, c, u, b[0], q[0], b[d], q[d])
        return np.r_[s.network, q[:-1], s.buffer, b[:-1], s.admitted, a[:-1], obs.scores]

    np.testing.assert_allclose(base, advance(base), rtol=0, atol=1e-12)
    eps = 1e-6
    columns = [(advance(base + eps * v) - advance(base - eps * v)) / (2 * eps)
               for v in np.eye(len(base))]
    modes = np.linalg.eigvals(np.column_stack(columns))
    predicted = max(cfg.decay, radius(k, d), radius(cfg.inner_gain, i))
    measured = max(abs(modes))
    np.testing.assert_allclose(predicted, measured, rtol=1e-7)
    print(f"{d},{i},{cfg.scale_delay},{len(base)},{predicted:.9f},{measured:.9f}")


if __name__ == "__main__":
    for delay in range(41):
        bound = critical_gain(delay)
        assert radius(bound * 0.999999, delay) < 1 < radius(bound * 1.000001, delay)
    print("outer_delay,inner_delay,scaled,states,predicted,finite_difference")
    for outer, inner, scaled in [(1, 2, False), (2, 3, False), (2, 3, True), (1, 5, False)]:
        check(Config(outer_delay=outer, inner_delay=inner, scale_delay=scaled, noise=0))
