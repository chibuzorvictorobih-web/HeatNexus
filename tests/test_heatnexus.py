from csv import DictReader
from pathlib import Path
from random import Random
import unittest

from heatnexus import (
    Economics, Pump, Stream, compare_cases, investment_uncertainty,
    parse_streams, screen_pump, target_network,
)

DATA = Path(__file__).resolve().parents[1] / "data"


def load(name):
    with (DATA / f"{name}.csv").open(encoding="utf-8") as handle:
        return parse_streams(list(DictReader(handle)))


class HeatNexusTests(unittest.TestCase):
    def test_published_targets(self):
        n = target_network(load("benchmark"), 20, pump=Pump())
        self.assertAlmostEqual(n["heating"], 2900)
        self.assertAlmostEqual(n["cooling"], 600)
        self.assertAlmostEqual(n["recovery"], 7700)
        self.assertEqual(n["pinches"], [90])
        for match in n["matches"]:
            self.assertGreaterEqual(match["Min. approach (K)"], 20)
            self.assertGreater(match["Exergy destroyed (kW)"], 0)

    def test_equal_capacity_countercurrent_area(self):
        streams = [Stream("H", "hot", 100, 50, 2), Stream("C", "cold", 30, 80, 2)]
        n = target_network(streams, 20, u=0.5)
        self.assertAlmostEqual(n["heating"], 0)
        self.assertAlmostEqual(n["cooling"], 0)
        self.assertAlmostEqual(n["area"], 10)

    def test_zero_direct_recovery_and_pump_off(self):
        streams = [Stream("H", "hot", 50, 30, 10), Stream("C", "cold", 60, 100, 10)]
        n = target_network(streams, 20)
        self.assertAlmostEqual(n["heating"], 400)
        self.assertAlmostEqual(n["cooling"], 200)
        self.assertEqual(n["matches"], [])
        self.assertEqual(screen_pump(n, Pump(capacity=0))["electric"], 0)

    def test_pump_capacity_and_energy_balance(self):
        streams = load("demo")
        pump = Pump(capacity=100)
        n = target_network(streams, 20, pump=pump)
        hp = screen_pump(n, pump)
        cases = compare_cases(streams, n, hp, pump, Economics())
        self.assertAlmostEqual(hp["heating"], 100)
        self.assertAlmostEqual(hp["heating"], hp["electric"] + hp["recovered"])
        self.assertAlmostEqual(cases[2]["Heating (kW)"], n["heating"] - 100)
        self.assertAlmostEqual(cases[2]["Cooling (kW)"], n["cooling"] - hp["recovered"])

    def test_zero_uncertainty_recovers_base_npv(self):
        streams, pump, econ = load("demo"), Pump(), Economics(discount=0)
        n = target_network(streams, 20, pump=pump)
        cases = compare_cases(streams, n, screen_pump(n, pump), pump, econ)
        _, summary = investment_uncertainty(cases, econ, 0, 0, 0)
        for case, row in zip(cases[1:], summary):
            self.assertAlmostEqual(row["Median NPV"], case["NPV"], places=6)

    def test_interval_matching_attains_heat_cascade(self):
        rng = Random(6)
        for _ in range(100):
            streams = []
            for index in range(10):
                lo, hi = sorted(rng.sample(range(5, 250), 2))
                kind = "hot" if index < 5 else "cold"
                start, end = (hi, lo) if kind == "hot" else (lo, hi)
                streams.append(Stream(str(index), kind, start, end, rng.uniform(1, 50)))
            delta = rng.uniform(1, 60)
            n = target_network(streams, delta, pump=Pump())
            cold = sum(s.duty for s in streams if s.kind == "cold")
            hot = sum(s.duty for s in streams if s.kind == "hot")
            self.assertAlmostEqual(n["recovery"] + n["heating"], cold)
            self.assertAlmostEqual(n["recovery"] + n["cooling"], hot)
            self.assertAlmostEqual(sum(s.duty for s in n["hot_residual"]), n["cooling"])
            self.assertAlmostEqual(sum(s.duty for s in n["cold_residual"]), n["heating"])
            for match in n["matches"]:
                self.assertGreaterEqual(match["Min. approach (K)"] + 1e-8, delta)

    def test_validation_rejects_wrong_direction(self):
        with self.assertRaisesRegex(ValueError, "hot streams must cool"):
            parse_streams([
                dict(stream="H", type="hot", supply_c=20, target_c=50, cp_kw_per_k=2),
                dict(stream="C", type="cold", supply_c=30, target_c=50, cp_kw_per_k=2),
            ])


if __name__ == "__main__":
    unittest.main()
