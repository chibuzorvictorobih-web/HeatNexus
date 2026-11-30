"""Thermodynamic targeting, exchanger allocation and investment screening."""

from collections import defaultdict
from dataclasses import dataclass
from math import isfinite, log, log1p
from random import Random
from statistics import quantiles

EPS = 1e-7
KELVIN = 273.15
FIELDS = ("stream", "type", "supply_c", "target_c", "cp_kw_per_k")
MAX_STREAMS = 24


@dataclass(frozen=True)
class Stream:
    name: str
    kind: str
    supply: float
    target: float
    cp: float

    @property
    def duty(self):
        return self.cp * abs(self.supply - self.target)


def parse_streams(rows):
    if not 2 <= len(rows) <= MAX_STREAMS:
        raise ValueError(f"Enter between 2 and {MAX_STREAMS} streams.")
    streams = []
    names = set()
    for idx, row in enumerate(rows, 1):
        label = f"Row {idx}"
        try:
            name = str(row["stream"] or "").strip()
            kind = str(row["type"]).strip().lower()
            supply, target, cp = (float(row[field]) for field in FIELDS[2:])
        except (KeyError, ValueError, TypeError):
            raise ValueError(f"{label}: enter a stream name, type and three numeric values.") from None
        if name.lower() in {"", "nan", "none", "<na>"} or len(name) > 60:
            raise ValueError(f"{label}: enter a stream name of 1–60 characters.")
        if name.casefold() in names:
            raise ValueError(f"{label}: duplicate stream name {name}.")
        if not all(isfinite(x) for x in (supply, target, cp)):
            raise ValueError(f"{label}: all numbers must be finite.")
        if not all(-200 <= x <= 2000 for x in (supply, target)):
            raise ValueError(f"{label}: temperatures must be between −200 and 2,000 °C.")
        if not 0.001 <= cp <= 1_000_000:
            raise ValueError(f"{label}: heat capacity flow must be 0.001–1,000,000 kW/K.")
        if kind not in {"hot", "cold"}:
            raise ValueError(f"{label}: stream type must be hot or cold.")
        if abs(supply - target) < 0.001 or (supply > target) != (kind == "hot"):
            raise ValueError(f"{label}: hot streams must cool and cold streams must heat by at least 0.001 K.")
        streams.append(Stream(name, kind, supply, target, cp))
        names.add(name.casefold())
    if {stream.kind for stream in streams} != {"hot", "cold"}:
        raise ValueError("Include at least one hot stream and one cold stream.")
    return streams


@dataclass
class Segment:
    name: str
    low: float
    high: float
    duty: float


@dataclass(frozen=True)
class Pump:
    capacity: float = 150
    evaporator_c: float = 48
    condenser_c: float = 124
    approach: float = 5
    carnot_fraction: float = 0.55


def target_network(streams, delta, u=0.65, ambient=25, pump=None):
    """Maximise direct recovery by allocating hot supply from each shifted interval."""
    shifted = []
    for stream in streams:
        offset = -delta / 2 if stream.kind == "hot" else delta / 2
        shifted.append((stream, min(stream.supply, stream.target) + offset,
                        max(stream.supply, stream.target) + offset, offset))
    endpoints = {t for _, lo, hi, _ in shifted for t in (lo, hi)}
    if pump and pump.capacity > 0:
        # Split intervals at pump approach limits so eligible duty is explicit.
        cuts = (pump.evaporator_c + pump.approach - delta / 2,
                pump.condenser_c - pump.approach + delta / 2)
        endpoints.update(t for t in cuts if min(endpoints) < t < max(endpoints))
    levels = sorted(endpoints, reverse=True)
    supply = []
    unmet_cold = []
    grouped = defaultdict(lambda: [0.0, 0.0, 0.0, float("inf"), 0])
    cascade = [0.0]
    intervals = []
    for hi, lo in zip(levels, levels[1:]):
        active = [(s, offset) for s, a, b, offset in shifted if a <= lo and hi <= b]
        hot_cp = sum(s.cp for s, _ in active if s.kind == "hot")
        cold_cp = sum(s.cp for s, _ in active if s.kind == "cold")
        cascade.append(cascade[-1] + (hi - lo) * (hot_cp - cold_cp))
        intervals.append((hi, lo, hot_cp, cold_cp))
        cold_segments = []
        for stream, offset in active:
            segment = Segment(stream.name, lo - offset, hi - offset, (hi - lo) * stream.cp)
            if stream.kind == "hot":
                supply.append(segment)
            else:
                cold_segments.append(segment)
        for cold in cold_segments:
            # Consume higher-temperature supply first, preserving low-grade residual heat.
            for hot in supply:
                if cold.duty <= EPS:
                    break
                duty = min(hot.duty, cold.duty)
                if duty <= EPS:
                    continue
                # Split each segment across matches, preserving its endpoint temperatures.
                terminal_1 = hot.high - cold.high
                terminal_2 = hot.low - cold.low
                if abs(terminal_1 - terminal_2) < EPS:
                    lmtd = terminal_1
                else:
                    lmtd = (terminal_1 - terminal_2) / log(terminal_1 / terminal_2)
                entropy = duty * (mean_inverse_temperature(cold) - mean_inverse_temperature(hot))
                pair = grouped[hot.name, cold.name]
                pair[0] += duty
                pair[1] += duty / (u * lmtd)
                pair[2] += entropy
                pair[3] = min(pair[3], terminal_1, terminal_2)
                pair[4] += 1
                hot.duty -= duty
                cold.duty -= duty
            if cold.duty > EPS:
                unmet_cold.append(cold)
        supply = [hot for hot in supply if hot.duty > EPS]

    heating = max(0.0, -min(cascade))
    residual = [max(0.0, value + heating) for value in cascade]
    cooling = residual[-1]
    internal_pinch = [t for t, r in zip(levels[1:-1], residual[1:-1]) if r <= EPS]
    matches = [
        {"Hot stream": hot, "Cold stream": cold, "Duty (kW)": duty,
         "Area (m²)": area, "Min. approach (K)": approach,
         "Entropy generation (kW/K)": entropy, "Exergy destroyed (kW)": entropy * (ambient + KELVIN),
         "Segment matches": count}
        for (hot, cold), (duty, area, entropy, approach, count) in grouped.items()
    ]
    return {
        "levels": levels, "cascade": residual, "intervals": intervals, "pinches": internal_pinch,
        "heating": heating, "cooling": cooling, "area": sum(v[1] for v in grouped.values()),
        "recovery": sum(v[0] for v in grouped.values()), "matches": matches,
        "hot_residual": supply, "cold_residual": unmet_cold,
    }


def mean_inverse_temperature(segment):
    span = segment.high - segment.low
    return log1p(span / (segment.low + KELVIN)) / span


def composite_curve(streams, kind, start=0.0):
    """Return cumulative duty and actual temperature from cold to hot."""
    ranges = [(min(s.supply, s.target), max(s.supply, s.target), s.cp)
              for s in streams if s.kind == kind]
    levels = sorted({t for lo, hi, _ in ranges for t in (lo, hi)})
    enthalpy = [start]
    for lo, hi in zip(levels, levels[1:]):
        cp = sum(cp for a, b, cp in ranges if a <= lo and hi <= b)
        enthalpy.append(enthalpy[-1] + cp * (hi - lo))
    return enthalpy, levels


def screen_pump(network, pump):
    if pump.capacity == 0:
        return {"status": "Disabled by zero capacity.", "cop": 0.0, "heating": 0.0,
                "recovered": 0.0, "electric": 0.0, "source": 0.0, "sink": 0.0}
    lift = pump.condenser_c - pump.evaporator_c
    if lift <= 0:
        raise ValueError("Condenser temperature must exceed evaporator temperature.")
    cop = pump.carnot_fraction * (pump.condenser_c + KELVIN) / lift
    if cop <= 1:
        raise ValueError("Estimated heating COP must exceed 1. Adjust the lift or Carnot fraction.")
    source = sum(s.duty for s in network["hot_residual"]
                 if s.low + EPS >= pump.evaporator_c + pump.approach)
    sink = sum(s.duty for s in network["cold_residual"]
               if s.high <= pump.condenser_c - pump.approach + EPS)
    heating = min(pump.capacity, sink, source / (1 - 1 / cop))
    electric = heating / cop
    return {"status": "Eligible residual duty found." if heating > EPS else "No simultaneous eligible source and sink duty.",
            "cop": cop, "heating": heating, "recovered": heating - electric,
            "electric": electric, "source": source, "sink": sink}


@dataclass(frozen=True)
class Economics:
    currency: str = "EUR"
    hours: float = 6500
    fuel_price: float = 55
    power_price: float = 100
    cooling_price: float = 4
    efficiency: float = 0.86
    fuel_factor: float = 0.202
    power_factor: float = 0.30
    cooling_factor: float = 0.012
    fixed_hen: float = 150000
    area_cost: float = 1800
    pair_cost: float = 25000
    pump_cost: float = 750
    maintenance: float = 0.025
    years: int = 15
    discount: float = 0.08


def annuity(rate, years):
    return years if rate == 0 else (1 - (1 + rate) ** -years) / rate


def compare_cases(streams, network, pump_result, pump, econ):
    hot_load = sum(s.duty for s in streams if s.kind == "hot")
    cold_load = sum(s.duty for s in streams if s.kind == "cold")
    exchanger_capex = 0.0
    if network["matches"]:
        exchanger_capex = (econ.fixed_hen + econ.area_cost * network["area"]
                           + econ.pair_cost * len(network["matches"]))
    # Cost the installed nameplate, even when residual duties limit utilisation.
    pump_capex = econ.pump_cost * pump.capacity if pump_result["heating"] > EPS else 0.0
    options = [
        ("Utility-only baseline", cold_load, hot_load, 0.0, 0.0),
        ("Direct recovery", network["heating"], network["cooling"], 0.0, exchanger_capex),
        ("Direct recovery + heat pump",
         max(0.0, network["heating"] - pump_result["heating"]),
         max(0.0, network["cooling"] - pump_result["recovered"]),
         pump_result["electric"], exchanger_capex + pump_capex),
    ]
    results = []
    for name, heating, cooling, electric, capex in options:
        scale = econ.hours / 1000
        fuel, power, rejected = heating * scale / econ.efficiency, electric * scale, cooling * scale
        utilities = fuel * econ.fuel_price + power * econ.power_price + rejected * econ.cooling_price
        opex = utilities + capex * econ.maintenance
        emissions = fuel * econ.fuel_factor + power * econ.power_factor + rejected * econ.cooling_factor
        baseline_cost = results[0]["Annual operating cost"] if results else opex
        baseline_emissions = results[0]["Emissions (tCO₂e/yr)"] if results else emissions
        savings = baseline_cost - opex
        results.append({
            "Option": name, "Heating (kW)": heating, "Cooling (kW)": cooling,
            "Heat pump power (kW)": electric, "Fuel (MWh/yr)": fuel,
            "Heat pump electricity (MWh/yr)": power, "Heat rejected (MWh/yr)": rejected,
            "Installed CAPEX": capex, "Annual operating cost": opex, "Annual savings": savings,
            "Emissions (tCO₂e/yr)": emissions, "Avoided emissions (tCO₂e/yr)": baseline_emissions - emissions,
            "NPV": savings * annuity(econ.discount, econ.years) - capex,
            "Simple payback (yr)": capex / savings if savings > EPS else None,
        })
    return results


def investment_uncertainty(cases, econ, price_spread, capex_spread, hours_spread, count=1200):
    rng = Random(420)
    baseline = cases[0]
    samples = {row["Option"]: [] for row in cases[1:]}
    multiplier = annuity(econ.discount, econ.years)
    for _ in range(count):
        fuel, power, cooling = [rng.uniform(1 - price_spread, 1 + price_spread) for _ in range(3)]
        capital = rng.uniform(1 - capex_spread, 1 + capex_spread)
        hours = min(8760 / econ.hours, rng.uniform(1 - hours_spread, 1 + hours_spread))
        for row in cases[1:]:
            utility_savings = (
                (baseline["Fuel (MWh/yr)"] - row["Fuel (MWh/yr)"]) * econ.fuel_price * fuel
                + (baseline["Heat rejected (MWh/yr)"] - row["Heat rejected (MWh/yr)"]) * econ.cooling_price * cooling
                - row["Heat pump electricity (MWh/yr)"] * econ.power_price * power
            )
            capex = row["Installed CAPEX"] * capital
            samples[row["Option"]].append((utility_savings * hours - capex * econ.maintenance) * multiplier - capex)
    summary = []
    for name, values in samples.items():
        percentiles = quantiles(values, n=100, method="inclusive")
        summary.append({"Option": name, "P10 NPV": percentiles[9], "Median NPV": percentiles[49],
                        "P90 NPV": percentiles[89],
                        "Positive NPV draws (%)": 100 * sum(value > EPS for value in values) / count})
    return samples, summary
