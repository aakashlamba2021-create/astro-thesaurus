# Validation & Accuracy

This document summarizes how Astro Thesaurus's physics is validated, and how
to reproduce every number and figure below. It exists to support a paper
write-up: the "Methods" subsections map directly onto files in this repo, and
the "Results" subsections are generated artifacts, not hand-typed numbers.

## 1. Validation layers

| Layer | What it checks | Code | Tests |
|---|---|---|---|
| Unit / analytic | Closed-form results (Kepler's 3rd law, vis-viva, Hohmann Δv) against textbook values | [`orbital_physics.py`](orbital_physics.py), [`physics_engine.py`](physics_engine.py) | [`tests/test_orbital_physics.py`](tests/test_orbital_physics.py), [`tests/test_physics_engine.py`](tests/test_physics_engine.py) |
| N-body integration | Energy/momentum conservation of the REBOUND wrapper across integrators | [`rebound_engine.py`](rebound_engine.py) | [`tests/test_rebound_engine.py`](tests/test_rebound_engine.py) |
| Scenario correctness | Built-in scenarios behave as described: figure-8 closes on itself, eccentric binaries keep their eccentricity, Lagrange points, Hohmann arrival, reset | [`rebound_engine.py`](rebound_engine.py), [`scenario_validator.py`](scenario_validator.py), [`ai_scenario_generator.py`](ai_scenario_generator.py) | [`tests/test_scenario_correctness.py`](tests/test_scenario_correctness.py), [`tests/test_scenario_validator.py`](tests/test_scenario_validator.py), [`tests/test_ai_scenarios.py`](tests/test_ai_scenarios.py) |
| Application | REST, WebSocket lifecycle, retrieval, citations, static server, page scripts; model replies are simulated | servers, `chat_service.py`, pages | [`tests/test_servers.py`](tests/test_servers.py), [`tests/test_rag_and_chat.py`](tests/test_rag_and_chat.py), [`tests/test_frontend.py`](tests/test_frontend.py) |
| Time scales | UTC to TDB: known leap seconds, no gap at the start of the table, round trips; Mercury from Horizons at the two readings of one date | [`time_scales.py`](time_scales.py) | [`tests/test_time_scales.py`](tests/test_time_scales.py) |
| Dates and custom orbits | Allowed range, sources by date, orbits built from all six elements and measured again | [`simulation_service.py`](simulation_service.py), [`ai_scenario_generator.py`](ai_scenario_generator.py) | [`tests/test_dates_and_custom_orbits.py`](tests/test_dates_and_custom_orbits.py) |
| Ground-truth ephemeris | Simulated positions vs live NASA JPL Horizons data | [`orbital_accuracy.py`](orbital_accuracy.py) | [`tests/test_orbital_accuracy.py`](tests/test_orbital_accuracy.py) |

Run everything offline (no network, about half a minute):
```bash
pytest -m "not network"
```
Run the Horizons-dependent ground-truth tests (needs internet, about a minute):
```bash
pytest -m network
```
CI (`.github/workflows/ci.yml`) runs the offline suite as a required gate on
every push to `main` or a `release/` branch, and the network suite as best-effort (Horizons access from CI
runners can be rate-limited). CI is configured for Linux (Python 3.11, 3.13) and
Windows (3.13). Two frontend and server test groups need Node.js and are reported
as skipped without it.

## 2. Methodology

**Unit tests** check closed-form invariants that must hold regardless of
implementation: Earth's period is 1 year by construction of AU/yr/M☉ units,
escape velocity is exactly `√2 × v_circular`, binary orbital velocities
conserve momentum exactly, and the Hohmann Earth→Mars transfer matches the
textbook figures (Curtis, *Orbital Mechanics for Engineering Students*): a
~259-day transfer time and ~5.6 km/s combined heliocentric Δv.

**N-body tests** build a Sun+planet two-body scenario analytically (vis-viva
circular velocity) and assert REBOUND recovers the same semi-major axis,
eccentricity, and period the scenario was constructed from — then integrate
forward and check energy drift stays nearly at machine precision for `ias15`
and `whfast`. A dedicated regression test also confirms the accuracy
checker actually discriminates: a poorly-suited integrator (`leapfrog`) on a
highly eccentric orbit scores measurably worse than `ias15` on the identical
orbit — i.e. `orbital_accuracy.py` doesn't just always report "OK".

**Ground-truth tests** load real solar-system bodies from NASA JPL Horizons
via REBOUND's built-in fetcher and compare integrated positions against a
second, independent Horizons query at the simulated epoch (`predictive_accuracy()`
in `orbital_accuracy.py`). This is the strongest validation available without
a dedicated ephemeris library: it catches integration bugs that a two-body
closed-form check cannot, such as wrong body ordering, unit mismatches, or
incorrect center-of-mass handling.

The simulation clock matters here: positions are requested for one explicit
Julian date, which is also the scenario's t = 0. Before v2.1 the two could
differ by up to a day, which alone produced errors of millions of kilometres
in a comparison that was meant to test the physics.

Until v2.2 that date was calculated in UTC, but Horizons reads it as TDB. Positions were therefore those of 69 s
earlier than stated, up to about 4,000 km for Mercury. The comparison below did not show it, because both of its
dates were shifted alike.

**Time step.** `whfast` and `leapfrog` use a fixed step. Until v2.2 it was 0.001 yr for every scenario, which is
about a quarter of a 1.5-day orbit. The step is now 1/100 of the fastest passage at closest approach, at
most 0.001 yr. In the regression test the position error on such an orbit fell from over 1% of the orbit's size to below
0.01%. `ias15`, which all built-in scenarios use, chooses its own step and was not affected.

### Reading the accuracy report

`compute_accuracy()` returns separate `metrics`, each with a unit and a
sentence on what it measures:

| Metric | Answers | Does not answer |
|---|---|---|
| `energy`, `angular_momentum` | Were the equations solved precisely? | Does the model describe the real system? |
| `element_stability` | Did the orbits change since the start? | Whether a change is an error; real orbits change too |
| `reference_elements` | How close are a, e, P to J2000 mean values? | Where the planets are |
| `ephemeris_position` | How far are bodies from NASA JPL positions on that date? | Which part of the difference is numerical |

The older `overall` and `grade` fields are kept for compatibility and are not
shown in the interface: one percentage cannot represent these four questions.

## 3. Results

### Position against NASA JPL Horizons

One run on 2026-12-24: nine bodies loaded from Horizons, integrated for 3 years
with `ias15`, compared with a new Horizons query for the final date. Repeated with v2.2 the same day, every
value stayed within 2 km.

| Body | Error (km) | | Body | Error (km) |
|---|---|---|---|---|
| Mercury | 531 | | Jupiter | 1.9 |
| Venus | 287 | | Saturn | 2.1 |
| Earth-Moon barycentre | 122 | | Uranus | 1.4 |
| Mars | 85 | | Neptune | 1.9 |

The pattern, largest close to the Sun, is what leaving out general relativity
would produce; that cause was not tested separately. The numbers depend on the
date. `pytest -m network` requires every planet to stay within 20,000 km in its
own, shorter run.

### Integrator energy conservation

Generated by [`benchmarks/integrator_comparison.py`](benchmarks/integrator_comparison.py),
fully offline and deterministic: a 9-body Sun + 8-planets system built from
the analytic elements in `physics_engine.SOLAR_SYSTEM` (each planet placed at
perihelion with its vis-viva perihelion speed), integrated for 50 years under
three REBOUND integrators.

```bash
python benchmarks/integrator_comparison.py
```

![Energy drift comparison](benchmarks/results/energy_drift_comparison.png)

| Integrator | Final \|ΔE/E\| | Max \|ΔE/E\| | Wall time (s) |
|---|---|---|---|
| `ias15` | 5.9 × 10⁻¹⁶ | 2.4 × 10⁻¹⁵ | 0.17 |
| `whfast` | 2.9 × 10⁻¹⁰ | 3.6 × 10⁻¹⁰ | 0.02 |
| `leapfrog` | 1.8 × 10⁻⁷ | 3.6 × 10⁻⁶ | <0.01 |

(Regenerate with the command above — `benchmarks/results/energy_drift_data.csv`
holds the full sampled series and `benchmarks/results/summary.md` the same
table in Markdown.)

**Reading the figure:** `ias15` (15th-order Gauss-Radau with adaptive steps) holds energy at
essentially double-precision floating-point noise (~10⁻¹⁶) for the full 50
years. `whfast` (symplectic, fixed-step) settles to a small, *bounded* drift
(~10⁻¹⁰) rather than growing — the expected symplectic signature: no secular
energy drift, only bounded oscillation. `leapfrog` shows the same
bounded-oscillation character but is several hundred to ten thousand times
worse. Both are second-order; `whfast` is better because it solves each planet's
motion around the Sun exactly and approximates only the pull between the planets
(Rein & Tamayo 2015; for `ias15` see Rein & Spiegel 2015).

New scenarios use `ias15`. The program does not switch integrators by itself:
another one is used only if a scenario names it.

## 4. What this does *not* validate

- **Relativistic effects** (e.g. Mercury's perihelion precession) are absent
  from the Newtonian REBOUND integration — expected and out of scope.
- **Two-body approximations** (a scenario with only Sun+Earth, say) will
  measurably diverge from real Horizons ephemeris over time because they
  omit third-body perturbations (Jupiter, Venus, the Moon). This is
  demonstrated, not hidden, by
  `test_predictive_accuracy_reflects_two_body_approximation_error` in
  `tests/test_orbital_accuracy.py`.
- **AI-generated scenarios** (`ai_scenario_generator.py`) are checked for valid
  input and classified by `scenario_validator.py`, not compared with ground
  truth. Their velocities are computed from the stated a and e, but the masses
  and distances are the model's guesses — there is no "correct answer" for an arbitrary hot-Jupiter prompt.
- **Written chat answers** are restricted to retrieved and calculated data by
  the prompt. The program removes citations of sources that do not exist and
  flags numbers that the sources do not contain with that unit. It cannot detect
  a wrong statement that contains no wrong number, or a right number attached to
  the wrong object.
- **"Earth" from Horizons** is the Earth-Moon barycentre with the combined
  mass, because the query uses planetary-system barycentres.
- **Collisions** merge bodies on contact using estimated radii where none are
  given; fragmentation is not modelled.
- **Approximate planet positions** (used when Horizons is unreachable) agreed
  with Horizons to within 1% of each planet's distance in a network test for the
  current date.
