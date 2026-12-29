"""Run with python3 -m unittest discover -s docs/validation/tcp-in-tcp."""
import math
import unittest

from model import Config, Observer, PRIOR, STRONG, TARGET, WEAK, critical_gain, simulate


class ModelTest(unittest.TestCase):
    def test_conservation_and_limits(self):
        for source in ("both", "local", "none", "switch"):
            cfg = Config(buffer=0.25, outer_delay=2, inner_delay=5)
            b, q = 0, TARGET
            rows = simulate(source, cfg)
            self.assertTrue(any(s.full for s in rows))
            for s in rows:
                self.assertAlmostEqual(b + s.admitted, s.buffer + s.sent)
                self.assertAlmostEqual(q + s.sent, s.network + s.delivered)
                self.assertTrue(0 <= s.buffer <= cfg.buffer and s.network >= 0)
                self.assertTrue(0 <= s.delivered <= s.capacity)
                self.assertTrue(0 <= s.admitted <= s.offered + 1e-12)
                self.assertTrue(0 <= s.p <= 1 and WEAK <= s.k <= STRONG)
                self.assertAlmostEqual(s.k, cfg.gain(s.p))
                b, q = s.buffer, s.network

    def test_total_queue_and_steady_state(self):
        cfg = Config(noise=0, buffer=2)
        results = []
        for k in (STRONG, WEAK, None):
            rows = simulate(config=cfg, capacities=[0.8] * 900, fixed=k)
            self.assertTrue(all(not s.full and s.delivered == s.capacity for s in rows))
            self.assertAlmostEqual(rows[-1].network, TARGET + 0.2 / rows[-1].k)
            self.assertAlmostEqual(rows[-1].buffer + rows[-1].network, TARGET + 0.2 / cfg.inner_gain)
            results.append(rows)
        for triplet in zip(*results):
            self.assertLess(max(s.buffer + s.network for s in triplet)
                            - min(s.buffer + s.network for s in triplet), 1e-12)

    def test_limit_inactive_with_empty_buffer_and_small_demand(self):
        args = dict(capacities=[0.8] * 50, replay=[0.3] * 50)
        for k in (STRONG, WEAK):
            self.assertTrue(all(s.sent == 0.3 and s.buffer == 0
                                for s in simulate(fixed=k, **args)))

    def test_delay_is_causal(self):
        cfg = Config(noise=0, outer_delay=2, inner_delay=3)
        a = simulate(config=cfg, capacities=[1.0] * 16)
        b = simulate(config=cfg, capacities=[0.75] * 16)
        for key, first in (("sent", 3), ("offered", 4), ("p", 4)):
            changed = next(i for i, (x, y) in enumerate(zip(a, b))
                           if abs(getattr(x, key) - getattr(y, key)) > 1e-10)
            self.assertEqual(changed, first)

    def test_censor_both_endpoints_and_forget(self):
        obs = Observer(0.5)
        for i in range(4):
            obs.observe(1 - 0.1 * i, False, 0, 0.2 * i)
        self.assertGreater(obs.p, PRIOR)
        scores = obs.scores
        obs.observe(1, True, 0, 1)
        obs.observe(0, False, 0, 2)
        self.assertEqual(obs.scores, [s * 0.25 for s in scores])
        for _ in range(60):
            obs.observe(0, True, 0, 0)
        self.assertAlmostEqual(obs.p, PRIOR)

    def test_same_trace_can_be_open_loop(self):
        rows = simulate()
        replay = [s.offered for s in rows]
        self.assertEqual(rows, simulate(replay=replay))
        changed = [0.85] * len(rows)
        self.assertNotEqual(simulate(capacities=changed),
                            simulate(capacities=changed, replay=replay))

    def test_fixed_gain_isolates_the_effect_of_censoring(self):
        a = simulate("none", fixed=STRONG)
        b = simulate("none", fixed=STRONG, guard=False)
        self.assertEqual([s._replace(p=0) for s in a], [s._replace(p=0) for s in b])
        self.assertLess(sum(s.p for s in a), sum(s.p for s in b))

    def test_delay_threshold_and_switching_bound(self):
        for d in range(9):
            theta = math.pi / (2 * d + 1)
            z = complex(math.cos(theta), math.sin(theta))
            self.assertLess(abs(z**d * (z - 1) + critical_gain(d)), 1e-12)
            cfg = Config(outer_delay=d, scale_delay=True)
            self.assertTrue(0 < cfg.gain(1) <= cfg.gain(0) < critical_gain(d))
            self.assertLess(d * cfg.gain(0), 1)
            # Test the unsaturated recurrence on both sides of the crossing.
            for factor in (0.95, 1.05):
                xs = [1.0] * (d + 1)
                for _ in range(500 * (d + 1)):
                    xs.append(xs[-1] - factor * critical_gain(d) * xs[-1 - d])
                peak = max(map(abs, xs[-(4 * d + 2):]))
                self.assertTrue(peak < 0.01 if factor < 1 else peak > 100)
