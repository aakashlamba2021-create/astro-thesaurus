"""
STEP 2 — REBOUND Simulation Engine (FIXED)
This is the core physics layer. It:
  - Accepts ANY scenario description as a Python dict
  - Uses REBOUND's IAS15 integrator (adaptive timestep, near machine precision)
  - Supports: solar system, custom bodies, Horizons NASA data, exoplanets
  - Returns frame-by-frame state for the frontend
  
FIX: Added proper None checks to prevent 'NoneType' object has no attribute 'particles' error
"""

import contextlib
import copy
import ctypes
import datetime
import functools
import io
import logging
import math
import threading
import time
import urllib.request

import rebound
import rebound.horizons

from errors import UserError
from orbital_physics import G_REBOUND, barycentre, find_host, relative_orbit
from time_scales import J2000_JD, datetime_to_jd, tdb_to_utc, utc_to_tdb

log = logging.getLogger(__name__)

HORIZONS_RETRY_SECONDS = 1.0
DAYS_PER_YEAR = 365.25          # REBOUND's 'yr' is the Julian year
MAX_STEP_SECONDS = 5.0          # wall-clock budget for one step() call
FIXED_STEP_INTEGRATORS = ("whfast", "leapfrog", "saba", "mercurius")
DEFAULT_DT = 0.001              # yr; the largest step used when a scenario gives none
STEPS_PER_PASSAGE = 100         # steps in the time scale of the fastest orbit
COARSE_STEPS_PER_PASSAGE = 20   # a scenario's own step gets a warning below this
_HEARTBEAT_TYPE = ctypes.CFUNCTYPE(None, ctypes.POINTER(rebound.Simulation))


class SimulationStalled(RuntimeError):
    """The integrator could not advance within its time budget."""
    user_facing = True


# Colour and size of known bodies on screen
BODY_STYLES = {
    "Sun":     {"color": "#fff200", "radius": 22, "type": "star",   "mass_hint": 1.0},
    "Mercury": {"color": "#b5b5b5", "radius": 4,  "type": "planet"},
    "Venus":   {"color": "#e8cda0", "radius": 6,  "type": "planet"},
    "Earth":   {"color": "#4fffb0", "radius": 7,  "type": "planet"},
    "Mars":    {"color": "#ff6b35", "radius": 5,  "type": "planet"},
    "Jupiter": {"color": "#c88b3a", "radius": 14, "type": "planet"},
    "Saturn":  {"color": "#e4d191", "radius": 12, "type": "planet"},
    "Uranus":  {"color": "#7de8e8", "radius": 9,  "type": "planet"},
    "Neptune": {"color": "#3f54ba", "radius": 9,  "type": "planet"},
    "Pluto":   {"color": "#c9a87c", "radius": 3,  "type": "planet"},
}


class HorizonsError(RuntimeError):
    """NASA JPL Horizons could not be reached or did not know the body."""
    user_facing = True


def julian_date(moment=None) -> float:
    """Julian date of a UTC datetime (default: now)."""
    moment = moment or datetime.datetime.now(datetime.timezone.utc)
    return datetime_to_jd(moment)


def jd_to_iso(jd: float) -> str:
    """Julian date -> 'YYYY-MM-DD HH:MM', in the same time scale."""
    epoch = datetime.datetime(2000, 1, 1, 12)
    return (epoch + datetime.timedelta(days=jd - J2000_JD)).strftime("%Y-%m-%d %H:%M")


def tdb_to_iso(jd: float) -> str:
    """TDB Julian date, as used by Horizons and the engine -> 'YYYY-MM-DD HH:MM' UTC, to the nearest minute."""
    return jd_to_iso(tdb_to_utc(jd) + 30 / 86400.0)


# Without a timeout a stalled connection to NASA would block forever
rebound.horizons.urlopen = functools.partial(urllib.request.urlopen, timeout=20)
_horizons_cache = {}
# One download at a time: redirecting stdout affects the whole process, and two
# overlapping ones can leave it redirected for good
_horizons_lock = threading.Lock()


def _download(sim, name, jd):
    with contextlib.redirect_stdout(io.StringIO()):       # REBOUND prints progress
        sim.add(name, date=f"JD{jd:.8f}")


def add_from_horizons(sim, name: str, jd: float):
    """
    Add a body at an EXPLICIT epoch. `jd` is a TDB Julian date, as Horizons expects.

    Without a date REBOUND uses the moment of the first Horizons call and caches
    it for the life of the process, so a long-running server would keep loading
    stale positions. Always passing the date avoids that.

    A body already fetched for exactly this epoch and unit system is reused.
    """
    key = (name, f"{jd:.8f}", tuple(sorted(sim.units.items())))
    known = _horizons_cache.get(key)            # needs no waiting
    if known is None:
        with _horizons_lock:
            known = _horizons_cache.get(key)    # perhaps downloaded while waiting
            if known is None:
                try:
                    try:
                        _download(sim, name, jd)
                    except Exception as exc:      # Horizons answers 503 when it is briefly busy
                        log.info("Horizons request for %r is repeated: %s", name, exc.__cause__ or exc)
                        time.sleep(HORIZONS_RETRY_SECONDS)
                        _download(sim, name, jd)
                except Exception as exc:
                    log.warning("Horizons request for %r failed: %s (%s)", name, exc, exc.__cause__)
                    raise HorizonsError(f"NASA JPL Horizons did not return a position for {name}. "
                                        "Check the internet connection, or try again in a minute.") from exc
                if len(_horizons_cache) >= 500:
                    _horizons_cache.clear()
                p = sim.particles[-1]
                _horizons_cache[key] = dict(m=p.m, x=p.x, y=p.y, z=p.z, vx=p.vx, vy=p.vy, vz=p.vz)
                return
    sim.add(**known)


def _sig(value, digits=10):
    """Round to significant digits, so tight systems keep their precision."""
    return float(f"{value:.{digits}g}")


def estimate_physical_radius(mass: float, kind: str) -> float:
    """
    Rough radius in AU from mass (Msun), used only for collision detection when
    a scenario asks for collisions without giving sizes. Stars: R ~ M^0.8.
    Compact objects use their own relations; smaller bodies use Earth's density
    up to 2 Earth masses and Jupiter's radius above 100.
    """
    r_sun, r_earth, r_jup = 0.00465047, 4.26352e-5, 4.77895e-4
    if mass <= 0:
        return 0.0
    if kind == "blackhole":
        return 1.97413e-8 * mass            # Schwarzschild radius
    if kind in ("neutron", "pulsar"):
        return 8.0e-8                       # ~12 km
    if kind == "dwarf" and mass > 0.1:
        return 0.0092 * r_sun * mass ** (-1 / 3)  # white dwarf
    if mass > 0.08:
        return r_sun * mass ** 0.8
    earths = mass / 3.003e-6
    if earths <= 2:
        return r_earth * earths ** (1 / 3)
    return min(r_jup, r_earth * 2 ** (1 / 3) * (earths / 2) ** 0.55)

# ── INTEGRATORS AVAILABLE IN REBOUND ────────────────────────
# "ias15"    — Default. Adaptive timestep. Near machine precision. Best for most cases.
# "whfast"   — Fast symplectic. Best for long-term planetary systems (no close encounters).
# "mercurius" — Hybrid: WHFast for far bodies, IAS15 for close encounters.
# "leapfrog" — Simple symplectic. Fast but lower accuracy.
# "saba"     — Higher-order symplectic. Good for planetary systems.
# "bs"       — Bulirsch-Stoer. Great for high-accuracy short integrations.

INTEGRATOR_GUIDE = {
    "solar_system":      "whfast",     # fast, stable, long-term
    "close_encounter":   "mercurius",  # hybrid, handles close passes
    "three_body":        "ias15",      # chaotic — needs adaptive step
    "binary":            "ias15",      # precise
    "default":           "ias15",      # safest default
}

# ── UNIT SYSTEMS ─────────────────────────────────────────────
# REBOUND is unit-free — you pick consistent units.
# Common choices:
#   AU / yr  / Msun  → G = 4π² ≈ 39.48  (default for solar system)
#   AU / day / Msun  → G = 2.959e-4
#   m  / s   / kg    → G = 6.674e-11

class ReboundEngine:
    """
    Universal N-body simulation engine wrapping REBOUND.
    
    Usage:
        engine = ReboundEngine()
        engine.load_scenario(scenario_dict)
        
        for _ in range(1000):
            frame = engine.step()
            # frame contains x,y positions of all bodies for rendering
    """

    def __init__(self):
        self.sim = None
        self.meta = {}        # scenario metadata
        self.bodies = []
        self.initial_scenario = None
        self.body_info = []   # colors, radii, types for rendering
        self.t_per_frame = 0.01   # simulation time per frame
        self.scale = 1.0      # AU → canvas pixels
        self._E0 = 0.0        # Initial energy
        self._initial_elements = []  # Orbital elements at t=0 for drift tracking
        self._horizons_bodies = None  # body names if loaded from Horizons
        self._start_date = None       # ISO date string at load time
        self._epoch_jd = None         # TDB Julian date of t = 0 (Horizons sims only)
        self.warnings = []            # things the user should know about this simulation
        self._initial_state = None    # exact copy of the t=0 simulation
        self._info_by_name = {}       # particle name -> display info
        self._pending_burns = []      # impulsive manoeuvres still to be applied
        self._events = []             # things to report with the next frame
        self._L0 = (0.0, 0.0, 0.0)    # total angular momentum at t = 0, plus that of burns
        self.collisions = 0
    
    def snapshot(self):
        """Independent copy of the current state, for use in another thread."""
        other = copy.copy(self)
        other._pending_burns = list(self._pending_burns)
        other._events = list(self._events)
        if self.sim is not None:
            other.sim = self._copy_sim(self.sim)
        return other

    def _copy_sim(self, sim):
        """
        A copy that treats collisions like the original.

        sim.copy() loses function pointers and warns about it. The collision
        resolver is the only one in use between steps, so it is taken out for
        the copy and installed again in both.
        """
        sim.collision_resolve = 0
        try:
            other = sim.copy()
        finally:
            self._configure_collisions(sim)
        self._configure_collisions(other)
        for ours, theirs in zip(sim.particles, other.particles):
            theirs.name = ours.name
        return other

    def reset(self):
        """
        Return to the exact initial state.

        Restores a copy of the t=0 simulation rather than rebuilding it, so it
        works for Horizons scenarios too and needs no network. The playback
        speed (t_per_frame) is left as the user set it.
        """
        if self._initial_state is None:
            self.sim = None
            self.bodies = []
            self.body_info = []
            self._E0 = 0.0
            return
        self.sim = self._copy_sim(self._initial_state)
        self.body_info = [self._info_by_name[p.name] for p in self.sim.particles]
        self._pending_burns = list(self.initial_scenario.get("maneuvers", []))
        self._events = []
        self.collisions = 0
        self._record_reference()

    # ── INTERNAL HELPERS ─────────────────────────────────────

    def _configure_collisions(self, sim):
        if self._collisions_enabled:
            sim.collision         = "direct"
            sim.collision_resolve = "merge"
            # Merging is inelastic: count the lost energy so that energy_drift
            # keeps measuring the integrator, not the physics of the merger.
            sim.track_energy_offset = 1

    def _finish_loading(self, scenario, info):
        """Name particles, snapshot t=0 and record reference quantities."""
        self.body_info = info
        self._info_by_name = {}
        for i, (particle, body) in enumerate(zip(self.sim.particles, info)):
            particle.name = f"p{i}"       # REBOUND reorders particles on a merge
            self._info_by_name[f"p{i}"] = body
        self.sim.move_to_com()
        self.initial_scenario = scenario
        self._initial_state = self._copy_sim(self.sim)
        self._pending_burns = list(scenario.get("maneuvers", []))
        self._events = []
        self.collisions = 0
        self._record_reference()

    def _record_reference(self):
        self._E0 = self.sim.energy()
        self._L0 = tuple(self.sim.angular_momentum())
        self._specific0 = self._specific_invariants()
        self._prev_N = self.sim.N
        self._initial_elements = self.get_orbital_elements()

    def _angular_momentum(self):
        return math.sqrt(sum(c * c for c in self.sim.angular_momentum()))

    def _kinetic_energy(self):
        return sum(0.5 * p.m * (p.vx**2 + p.vy**2 + p.vz**2) for p in self.sim.particles)

    def _specific_invariants(self):
        """
        {particle: (energy, angular momentum) per unit mass} when a single body
        provides all the gravity, else None.

        Massless bodies contribute nothing to the total energy, so it cannot
        reveal errors in their orbits. Around a lone attractor, each one's own
        two-body energy and angular momentum are conserved and can.
        """
        sim = self.sim
        attractors = [p for p in sim.particles if p.m > 0]
        if len(attractors) != 1 or sim.N < 2:
            return None
        c, out = attractors[0], {}
        for p in sim.particles:
            if p.m > 0:
                continue
            r = (p.x - c.x, p.y - c.y, p.z - c.z)
            v = (p.vx - c.vx, p.vy - c.vy, p.vz - c.vz)
            dist = math.sqrt(sum(q * q for q in r))
            if dist == 0:
                return None
            v2 = sum(q * q for q in v)
            h = math.sqrt(max(dist**2 * v2 - sum(a * b for a, b in zip(r, v))**2, 0.0))
            out[p.name] = (v2 / 2 - sim.G * c.m / dist, h, v2 / 2)
        return out

    def _specific_drift(self, which):
        now = self._specific_invariants()
        if not now or not self._specific0:
            return None
        worst = 0.0
        for name, start in self._specific0.items():
            if name in now:
                scale = max(abs(start[which]), 1e-3 * start[2] if which == 0 else 0.0)
                if scale > 0:
                    worst = max(worst, abs(now[name][which] - start[which]) / scale)
        return worst

    def energy_drift(self):
        """
        |E - E0| / |E0|, or None when total energy is not a meaningful yardstick.

        Near a parabolic orbit E0 is the tiny difference of two large terms;
        dividing by it would report a huge "drift" for a perfect integration,
        so the kinetic energy is used as the scale there.
        """
        if self.sim is None or self.sim.N == 0:
            return None
        if self._specific0:
            return self._specific_drift(0)
        kinetic = self._kinetic_energy()
        scale = abs(self._E0) if abs(self._E0) > 1e-3 * kinetic else kinetic
        if scale <= 0 or not math.isfinite(self._E0):
            return None
        return abs(self.sim.energy() - self._E0) / scale

    def angular_momentum_drift(self):
        """|L - L0| / |L0|, or None if the system has no net angular momentum."""
        start = math.sqrt(sum(c * c for c in self._L0))
        if self.sim is None or not math.isfinite(start):
            return None
        if self._specific0:
            return self._specific_drift(1)
        reach = max((math.sqrt(p.x**2 + p.y**2 + p.z**2) *
                     math.sqrt(p.vx**2 + p.vy**2 + p.vz**2) * p.m
                     for p in self.sim.particles), default=0.0)
        if start <= 1e-9 * reach or start == 0:
            return None
        return abs(self._angular_momentum() - start) / start

    def _integrate_to(self, target, budget=MAX_STEP_SECONDS):
        """Integrate with a wall-clock limit (IAS15 can grind to a halt)."""
        deadline = time.monotonic() + budget

        def watchdog(pointer):
            if time.monotonic() > deadline:
                pointer.contents.stop()

        # The public `sim.heartbeat = f` setter is broken in REBOUND 5.1.1 (it
        # stores to an attribute missing from __slots__), so set the C field and
        # keep our own reference to the callback.
        self._watchdog = _HEARTBEAT_TYPE(watchdog)
        self.sim._heartbeat = self._watchdog
        try:
            self.sim.integrate(target)
        finally:
            self.sim._heartbeat = _HEARTBEAT_TYPE()
        if self.sim.t < target - 1e-9 * max(1.0, abs(target)):
            raise SimulationStalled(
                f"The integrator stalled at t = {self.sim.t:.6g}: two bodies are so close that "
                "the timestep collapsed. Give them more room, or enable collisions.")
        if not all(math.isfinite(c) for p in self.sim.particles for c in (p.x, p.y, p.z)):
            raise SimulationStalled("The calculation broke down (a position became infinite), so it was stopped. "
                                    "Two bodies probably came too close.")

    def _apply_burn(self, burn):
        """Impulsive manoeuvre: match velocity with a target's circular orbit."""
        names = [info["name"] for info in self.body_info]
        if burn["body"] not in names or burn["match"] not in names:
            return
        craft = self.sim.particles[names.index(burn["body"])]
        target = self.sim.particles[names.index(burn["match"])]
        before, momentum = self.sim.energy(), self.sim.angular_momentum()
        specific = self._specific_invariants()
        dv = math.sqrt((target.vx - craft.vx)**2 + (target.vy - craft.vy)**2 +
                       (target.vz - craft.vz)**2)
        miss = math.sqrt((target.x - craft.x)**2 + (target.y - craft.y)**2 +
                         (target.z - craft.z)**2)
        craft.vx, craft.vy, craft.vz = target.vx, target.vy, target.vz
        # A burn changes energy and momentum on purpose. Shift the references by
        # exactly that change, so drift from before the burn is still reported
        self._E0 += self.sim.energy() - before
        self._L0 = tuple(ref + new - old for ref, new, old in
                         zip(self._L0, self.sim.angular_momentum(), momentum))
        after = self._specific_invariants()
        if self._specific0 and specific and after:
            self._specific0 = {
                name: (ref[0] + after[name][0] - specific[name][0],
                       ref[1] + after[name][1] - specific[name][1], after[name][2])
                if name in after and name in specific and after[name] != specific[name] else ref
                for name, ref in self._specific0.items()}
        self._events.append({
            "type": "burn", "body": burn["body"], "t": round(self.sim.t, 6),
            "delta_v": round(dv, 6), "miss_distance": miss,
            "message": (f"{burn['body']}: arrival burn, Δv = {dv:.4f} AU/yr "
                        f"({dv * 4.740470:.2f} km/s), {miss:.1e} AU from {burn['match']}"),
        })

    # ── LOAD SCENARIO ────────────────────────────────────────

    def load_scenario(self, scenario: dict) -> dict:
        """
        Load a scenario from a dict. Scenario format:
        {
          "name": "Solar System",
          "description": "...",
          "units": "solar",          # "solar" | "normalized" | "custom"
          "integrator": "whfast",
          "t_per_frame": 0.01,       # simulation time per rendered frame
          "scale": 200,              # AU to canvas pixels (for solar system)
          "bodies": [
            {
              "name": "Sun",
              "mass": 1.0,           # in chosen units
              "x": 0.0, "y": 0.0,   # AU
              "vx": 0.0, "vy": 0.0, # AU/yr
              "z": 0.0, "vz": 0.0,  # optional, default 0 (coplanar)
              "gravity": True,      # optional; False = feels gravity, exerts none
              "physical_radius": 0, # optional, AU; used only for collisions
              "color": "#fff200",
              "radius": 20,          # pixels for display
              "type": "star"
            },
            ...
          ],
          "maneuvers": [            # optional impulsive burns
            {"t": 0.7, "body": "Spacecraft", "match": "Mars"}
          ]
        }

        Collisions: bodies are point masses unless they have a size. Sizes come
        from "physical_radius", or are estimated from mass when the scenario
        explicitly sets "collisions": true.

        Returns: metadata dict with initial state
        """
        self.sim = rebound.Simulation()
        self._horizons_bodies = None
        self._start_date = None
        self._epoch_jd = None

        units = scenario.get("units", "solar")
        if units == "solar":
            self.sim.units = ('AU', 'yr', 'Msun')

        integrator = scenario.get("integrator", "ias15")
        self.sim.integrator = integrator

        # Softening for close encounters (optional)
        softening = scenario.get("softening", 0.0)
        if softening > 0:
            self.sim.softening = softening

        # Collision detection — merge bodies on contact
        self._collisions_enabled = bool(scenario.get("collisions", True))
        estimate_sizes = scenario.get("collisions") is True and units == "solar"
        self._configure_collisions(self.sim)

        self.t_per_frame = scenario.get("t_per_frame", 0.01)
        self.scale       = scenario.get("scale", 200.0)
        self.meta        = {
            "name":        scenario.get("name", "Simulation"),
            "description": scenario.get("description", ""),
            "integrator":  integrator,
            "units":       units,
            "N":           len(scenario["bodies"]),
        }
        info = []

        # Add bodies to REBOUND. Bodies that exert no gravity go last and are
        # excluded through N_active, so two of them may even share a position
        # (a spacecraft leaving its planet) without a 0/0 force between them.
        def attracts_others(b):
            return b.get("mass", 1.0) > 0 and b.get("gravity", True)
        ordered = sorted(scenario["bodies"], key=lambda b: not attracts_others(b))
        for b in ordered:
            mass = b.get("mass", 1.0)
            kind = b.get("type", "planet")
            attracts = attracts_others(b)
            size = b.get("physical_radius")
            if size is None:
                size = estimate_physical_radius(mass, kind) if estimate_sizes else 0.0
            self.sim.add(
                m   = mass if attracts else 0.0,
                x   = b.get("x",  0.0),
                y   = b.get("y",  0.0),
                z   = b.get("z",  0.0),
                vx  = b.get("vx", 0.0),
                vy  = b.get("vy", 0.0),
                vz  = b.get("vz", 0.0),
                r   = size,
            )
            entry = {
                "name":   b.get("name", f"Body-{len(info)}"),
                "color":  b.get("color",  "#ffffff"),
                "radius": b.get("radius", 5),
                "type":   kind,
            }
            if not attracts:
                entry["nominal_mass"] = mass   # shown to the user, not simulated
            info.append(entry)

        n_active = sum(attracts_others(b) for b in ordered)
        if 0 < n_active < len(ordered):
            self.sim.N_active = n_active
        # REBOUND treats two zero-size bodies at one point as a collision, so
        # look for collisions only when something actually has a size.
        if not any(p.r > 0 for p in self.sim.particles):
            self._collisions_enabled = False
            self.sim.collision = "none"

        self.warnings = []
        if integrator in FIXED_STEP_INTEGRATORS:
            self._set_time_step(scenario.get("dt"))
        self._finish_loading(scenario, info)
        return self.get_frame()

    def _fastest_passage(self):
        """
        Shortest time scale of any orbit, or None: the time a circular orbit
        would take at periapsis distance with periapsis speed. For a circular
        orbit this is the period.
        """
        bodies, shortest = self._body_dicts(), None
        for i, body in enumerate(bodies):
            hosts = find_host(bodies, i)
            host = barycentre(bodies, hosts) if hosts else None
            orbit = relative_orbit(host, body, self.sim.G) if host else None
            if not orbit or orbit["periapsis"] <= 0:
                continue
            q, e = orbit["periapsis"], orbit["e"]
            passage = 2 * math.pi * math.sqrt(q ** 3 / (orbit["mu"] * (1 + e)))
            # Near-radial orbits would need an endless number of steps
            passage = max(passage, orbit["period"] / 200 if orbit["period"] else 0.1 * DEFAULT_DT)
            shortest = min(passage, shortest or passage)
        return shortest

    def _set_time_step(self, requested):
        """
        Step for the integrators that do not choose their own.

        A step given by the scenario is used as it is, with a warning if it is
        too coarse for the fastest orbit. Otherwise the step follows that orbit:
        a fixed 0.001 yr is a quarter of a 1.5-day orbit and gave errors of
        several percent.
        """
        passage = self._fastest_passage()
        if requested is None:
            self.sim.dt = min(DEFAULT_DT, passage / STEPS_PER_PASSAGE) if passage else DEFAULT_DT
            return
        self.sim.dt = requested
        if passage and requested > passage / COARSE_STEPS_PER_PASSAGE:
            self.warnings.append(
                f"The time step of this scenario ({requested:g}) is coarse for its fastest orbit "
                f"(about {passage / requested:.1f} steps where that orbit is fastest), so positions may be inaccurate. "
                f"{passage / STEPS_PER_PASSAGE:.1g} or less is recommended.")

    def load_from_horizons(self, body_names: list, integrator="ias15", epoch_jd=None) -> dict:
        """
        Load real solar system bodies from NASA JPL Horizons via REBOUND's built-in fetcher.
        This gets ACTUAL current positions and velocities!

        epoch_jd: TDB Julian date to load (default: now). Raises HorizonsError
        when the service cannot be reached.

        Note: Horizons returns the planetary SYSTEM barycentre for most names,
        e.g. "Earth" is the Earth-Moon barycentre with the combined mass.

        Example: load_from_horizons(["Sun", "Mercury", "Venus", "Earth", "Mars"])
        """
        epoch_jd = round(epoch_jd if epoch_jd is not None else utc_to_tdb(julian_date()), 6)
        self._collisions_enabled = False
        self.warnings = []
        self.sim = rebound.Simulation()
        self.sim.units = ('AU', 'yr', 'Msun')
        self.sim.integrator = integrator
        if integrator == "whfast":
            self.sim.dt = DEFAULT_DT     # 1/1000 yr ≈ 0.365 days, 1/240 of Mercury's orbit

        info = []
        for name in body_names:
            add_from_horizons(self.sim, name, epoch_jd)
            style = BODY_STYLES.get(name, {"color": "#aaaaaa", "radius": 5, "type": "planet"})
            info.append({"name": name, **style})

        self.t_per_frame = 0.005
        self.scale = 200.0
        self.meta = {
            "name": " + ".join(body_names),
            "description": "Real NASA Horizons data",
            "integrator": integrator,
            "units": "solar",
            "N": len(body_names),
        }

        self._horizons_bodies = list(body_names)
        self._epoch_jd = epoch_jd
        self._start_date = tdb_to_iso(epoch_jd)[:10]

        self._finish_loading({"use_horizons": body_names, "integrator": integrator}, info)
        return self.get_frame()

    # ── STEP & GET FRAME ─────────────────────────────────────

    def step(self, n_frames=1) -> dict:
        """Advance simulation by n_frames and return current state."""
        if self.sim is None:
            raise RuntimeError("No simulation loaded. Call load_scenario() or load_from_horizons() first.")
        
        target = self.sim.t + self.t_per_frame * n_frames
        while self._pending_burns and self._pending_burns[0]["t"] <= target:
            burn = self._pending_burns.pop(0)
            self._integrate_to(burn["t"])
            self._apply_burn(burn)
        self._integrate_to(target)
        return self.get_frame()

    def get_frame(self) -> dict:
        """
        Returns current state as a dict ready for JSON serialization.
        Positions are in simulation units (AU for solar system).
        Frontend scales them to canvas pixels using self.scale.
        """
        if self.sim is None:
            return {
                "t": 0.0,
                "N": 0,
                "bodies": [],
                "energy_drift": 0.0,
            }

        # Did a body disappear since last frame? Then re-align names with particles.
        collision_occurred = self.sim.N < self._prev_N
        if collision_occurred:
            self.collisions += self._prev_N - self.sim.N
            self.body_info = [self._info_by_name[p.name] for p in self.sim.particles]
        self._prev_N = self.sim.N
        
        bodies = []
        for i, p in enumerate(self.sim.particles):
            info = self.body_info[i] if i < len(self.body_info) else {}
            speed = math.sqrt(p.vx**2 + p.vy**2 + p.vz**2)
            bodies.append({
                "name":   info.get("name",   f"Body-{i}"),
                "x":      _sig(p.x),
                "y":      _sig(p.y),
                "z":      _sig(p.z),
                "vx":     _sig(p.vx),
                "vy":     _sig(p.vy),
                "vz":     _sig(p.vz),
                "speed":  _sig(speed),
                "mass":   _sig(info.get("nominal_mass", p.m), 6),
                "color":  info.get("color",  "#ffffff"),
                "radius": info.get("radius", 5),
                "type":   info.get("type",   "planet"),
            })

        # Energy conservation check (None: not a meaningful measure here)
        drift = self.energy_drift()

        frame = {
            "t":                 _sig(self.sim.t),
            "N":                 self.sim.N,
            "bodies":            bodies,
            "energy_drift":      None if drift is None else _sig(drift, 4),
            "collision":         collision_occurred,
        }
        if self._events:
            frame["events"], self._events = self._events, []
        return frame

    def get_sample(self) -> dict:
        """What the charts and the data export need besides the frame itself."""
        drift = self.angular_momentum_drift()
        return {"momentum_drift": None if drift is None else _sig(drift, 4),
                "elements": self.get_orbital_elements()}

    def _body_dicts(self):
        return [{"mass": p.m, "x": p.x, "y": p.y, "z": p.z,
                 "vx": p.vx, "vy": p.vy, "vz": p.vz} for p in self.sim.particles]

    def get_orbital_elements(self) -> list:
        """
        Osculating (instantaneous two-body) elements of every orbiting body.

        Each body is measured against what it actually orbits: its star, the
        planet whose Hill sphere it is in, or the barycentre of an inner binary.
        That host is reported as "primary".

        Returns list of dicts with: a, e, inc, Omega, omega, f, P, n, primary.
        For unbound orbits a < 0 and P is None (there is no period).
        """
        if self.sim is None or self.sim.N < 2:
            return []

        elements = []
        dicts = self._body_dicts()
        names = [info["name"] for info in self.body_info]

        for i, p in enumerate(self.sim.particles):
            hosts = find_host(dicts, i)
            if not hosts:
                continue        # the central body itself
            name = names[i] if i < len(names) else f"Body-{i}"
            primary_name = " + ".join(names[j] for j in hosts)
            try:
                if len(hosts) == 1:
                    primary = self.sim.particles[hosts[0]]
                else:
                    c = barycentre(dicts, hosts)
                    primary = rebound.Particle(m=c["mass"], x=c["x"], y=c["y"], z=c["z"],
                                               vx=c["vx"], vy=c["vy"], vz=c["vz"])
                orb = p.orbit(primary=primary, G=self.sim.G)
                values = {
                    "a":     _sig(orb.a),                             # semi-major axis
                    "e":     round(orb.e, 9),                         # eccentricity
                    "inc":   round(math.degrees(orb.inc), 4),         # inclination
                    "Omega": round(math.degrees(orb.Omega), 4),       # ascending node
                    "omega": round(math.degrees(orb.omega), 4),       # arg. of periapsis
                    "f":     round(math.degrees(orb.f), 4),           # true anomaly
                    "P":     _sig(orb.P) if orb.a > 0 else None,      # orbital period
                    "n":     _sig(orb.n),                             # mean motion
                }
                if not all(math.isfinite(v) for v in values.values() if v is not None):
                    raise ValueError("orbit is undefined")
                elements.append({"name": name, **values, "primary": primary_name})
            except Exception:
                elements.append({"name": name, "primary": primary_name,
                                 "error": "No orbit can be calculated for this body right now"})

        return elements

    def get_trajectories(self, duration, n_points=200):
        """
        Compute future trajectories for all bodies without modifying current simulation.
        Returns list of trajectory arrays (one per body). The array of a body
        that merges into another one ends there.
        """
        if self.sim is None:
            return []
        
        # Save current state
        sim_copy = self._copy_sim(self.sim)
        
        dt = duration / n_points
        trajectories = {p.name: [] for p in self.sim.particles}
        
        t_copy = sim_copy.t
        for step in range(n_points):
            sim_copy.integrate(t_copy + step * dt)
            for p in sim_copy.particles:      # a merger reorders them
                trajectories[p.name].append((round(p.x, 4), round(p.y, 4)))
        
        return list(trajectories.values())


# ── SCENARIO TEMPLATES ───────────────────────────────────────
# These are the "starter" scenarios. The AI can generate ANY variation.

def solar_system_real():
    """Real solar system from NASA Horizons data."""
    engine = ReboundEngine()
    engine.load_from_horizons(
        ["Sun", "Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn"],
        integrator="ias15"
    )
    engine.scale = 180.0
    engine.t_per_frame = 0.004  # ~1.5 days per frame
    return engine

FIGURE8_PERIOD = 6.32591398     # in G = M = 1 units

def three_body_figure8(units="normalized"):
    """
    Chenciner & Montgomery (2000) figure-8 choreography.
    Three equal masses chasing each other in a figure-8.

    units="normalized": G = 1, as published.
    units="solar":      the same orbit for three 1 Msun stars about 1 AU apart.
                        Speeds scale with sqrt(G), i.e. by 2*pi.
    """
    k = math.sqrt(G_REBOUND) if units == "solar" else 1.0
    # Simo's initial conditions, as quoted by Chenciner & Montgomery (2000)
    x, y = 0.97000436, -0.24308753
    vx, vy = -0.93240737 * k, -0.86473146 * k
    style = {"mass": 1.0, "radius": 9, "type": "star"}
    engine = ReboundEngine()
    engine.load_scenario({
        "name": "Figure-8 Choreography",
        "description": "Three equal masses on one figure-8 path (Chenciner & Montgomery 2000)",
        "units": units,
        "integrator": "ias15",
        "t_per_frame": 0.012 / k,
        "scale": 220.0,
        "bodies": [
            {"name": "Body A", "x":  x,  "y":  y,  "vx": -vx / 2, "vy": -vy / 2,
             "color": "#ff6b35", **style},
            {"name": "Body B", "x": -x,  "y": -y,  "vx": -vx / 2, "vy": -vy / 2,
             "color": "#4fffb0", **style},
            {"name": "Body C", "x": 0.0, "y": 0.0, "vx": vx, "vy": vy,
             "color": "#bf7fff", **style},
        ]
    })
    return engine

def binary_star_system(mass1=1.0, mass2=1.0, separation=2.0, eccentricity=0.0):
    """
    Configurable binary star system.

    separation is the semi-major axis of the relative orbit. The stars start at
    periastron, separation * (1 - eccentricity) apart, where they move fastest.
    """
    if not 0 <= eccentricity < 1:
        raise UserError("eccentricity must be in [0, 1) for a bound binary")
    G = G_REBOUND  # AU^3/yr^2/Msun
    total = mass1 + mass2
    r = separation * (1 - eccentricity)
    v_total = math.sqrt(G * total * (2/r - 1/separation))   # vis-viva
    
    engine = ReboundEngine()
    engine.load_scenario({
        "name": f"Binary e={eccentricity}",
        "description": (f"Binary stars M1={mass1} M2={mass2} Msun, "
                        f"a={separation} AU, e={eccentricity}"),
        "units": "solar",
        "integrator": "ias15",
        "t_per_frame": 0.002,
        "scale": 120.0,
        "bodies": [
            {"name": "Star A", "mass": mass1,
             "x":  r * mass2 / total, "y": 0, "vx": 0, "vy":  v_total * mass2 / total,
             "color": "#fff200", "radius": 14, "type": "star"},
            {"name": "Star B", "mass": mass2,
             "x": -r * mass1 / total, "y": 0, "vx": 0, "vy": -v_total * mass1 / total,
             "color": "#44aaff", "radius": 14, "type": "star"},
        ]
    })
    return engine

def _collinear_lagrange_x(mu, point):
    """
    x of L1/L2/L3 in the rotating frame (separation 1, barycentre at 0, primary
    at -mu, secondary at 1 - mu). Bisection on the force balance.
    """
    def force(x):
        r1, r2 = x + mu, x - 1 + mu
        return x - (1 - mu) * r1 / abs(r1)**3 - mu * r2 / abs(r2)**3
    lo, hi = {"L1": (-mu + 1e-9, 1 - mu - 1e-9),
              "L2": (1 - mu + 1e-9, 2.0),
              "L3": (-2.0, -mu - 1e-9)}[point]
    for _ in range(200):
        mid = (lo + hi) / 2
        if (force(lo) < 0) == (force(mid) < 0):
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2

def lagrange_point_scenario(point="L4", secondary="Jupiter"):
    """
    Primary + secondary + a negligible-mass body at a Lagrange point, on
    circular orbits (the circular restricted three-body problem).

    L4 and L5 (60 deg ahead of / behind the secondary) are stable when the mass
    ratio is small enough; they trap real populations like the Jupiter Trojans
    (see datasets/trojan.json). L1, L2 and L3 are equilibria too, but unstable:
    the test body stays only for a while, as rounding errors grow.
    """
    SECONDARIES = {
        "Jupiter": {"mass": 9.545e-4, "a": 5.203, "color": "#c88b3a"},
        "Earth":   {"mass": 3.003e-6, "a": 1.000, "color": "#4fffb0"},
        "Neptune": {"mass": 5.15e-5,  "a": 30.07, "color": "#3f54ba"},
        "Moon":    {"mass": 3.694e-8, "a": 0.00256956, "color": "#cccccc",
                    "primary": ("Earth", 3.003e-6, "#4fffb0", "planet")},
    }
    sec = SECONDARIES.get(secondary, SECONDARIES["Jupiter"])
    secondary = secondary if secondary in SECONDARIES else "Jupiter"
    p_name, p_mass, p_color, p_type = sec.get("primary", ("Sun", 1.0, "#fff200", "star"))
    a, m = sec["a"], sec["mass"]
    mu = m / (p_mass + m)
    omega = math.sqrt(G_REBOUND * (p_mass + m) / a**3)   # common angular speed

    if point in ("L4", "L5"):
        x, y = 0.5 - mu, math.copysign(math.sqrt(3) / 2, 1 if point == "L4" else -1)
        nature = "stable, 60° " + ("ahead of" if point == "L4" else "behind")
        label, body_type = f"{point} Trojan", "asteroid"
        title = f"{secondary} {point} Trojan Point"
    else:
        x, y = _collinear_lagrange_x(mu, point), 0.0
        nature = "unstable, on the line through"
        label, body_type = f"{point} probe", "spacecraft"
        title = f"{secondary} {point} Lagrange Point"

    def corotating(px, py):
        """Everything turns about the barycentre at the same rate."""
        return {"x": px * a, "y": py * a, "vx": -omega * py * a, "vy": omega * px * a}

    period = 2 * math.pi / omega
    engine = ReboundEngine()
    engine.load_scenario({
        "name": title,
        "description": f"Test body at the {p_name}-{secondary} {point} point ({nature} {secondary})",
        "units": "solar",
        "integrator": "ias15",
        "t_per_frame": period / 2500,
        "scale": max(20.0, 320.0 / a),
        "bodies": [
            {"name": p_name, "mass": p_mass, **corotating(-mu, 0.0),
             "color": p_color, "radius": 18, "type": p_type},
            {"name": secondary, "mass": m, **corotating(1 - mu, 0.0),
             "color": sec["color"], "radius": 10, "type": "moon" if p_type == "planet" else "planet"},
            {"name": label, "mass": 0.0, **corotating(x, y),
             "color": "#bf7fff", "radius": 4, "type": body_type},
        ]
    })
    return engine

def orbital_resonance_scenario(resonance="2:1", primary_mass=1.0, a1=1.0):
    """
    Two planets around a central star with orbital periods in an exact
    integer ratio (mean-motion resonance) — e.g. the Galilean moons' Io:Europa
    is 2:1, Neptune:Pluto is 3:2. a2 is derived from Kepler's 3rd law: a ∝ T^(2/3).

    This sets the period RATIO. Whether the pair is dynamically locked depends
    on the resonant angle librating, which is not enforced here.
    """
    try:
        p, q = (float(v) for v in resonance.split(":"))  # period2 : period1 = p : q
    except Exception:
        p, q = 2.0, 1.0
    if p <= 0 or q <= 0 or p == q:
        raise UserError(f"{resonance} is not a usable resonance; try 2:1 or 3:2")
    if p < q:
        p, q = q, p      # the outer planet always has the longer period

    G = G_REBOUND
    m = 1e-5             # each planet, ~3 Earth masses
    mu = G * (primary_mass + m)
    v1 = math.sqrt(mu / a1)
    a2 = a1 * (p / q) ** (2.0 / 3.0)
    v2 = math.sqrt(mu / a2)

    engine = ReboundEngine()
    engine.load_scenario({
        "name": f"{int(p)}:{int(q)} Orbital Resonance",
        "description": f"Two planets with periods in a {int(p)}:{int(q)} ratio (a2/a1 = {(p/q)**(2/3):.3f})",
        "units": "solar",
        "integrator": "whfast",
        "dt": min(0.001, a1 * 0.0008),
        "t_per_frame": 0.004,
        "scale": max(20.0, 320.0 / a2),
        "bodies": [
            {"name": "Star", "mass": primary_mass, "x": 0, "y": 0, "vx": 0, "vy": 0,
             "color": "#fff200", "radius": 18, "type": "star"},
            {"name": "Inner Planet", "mass": 1e-5, "x": a1, "y": 0, "vx": 0, "vy": v1,
             "color": "#4fffb0", "radius": 7, "type": "planet"},
            {"name": "Outer Planet", "mass": 1e-5, "x": -a2, "y": 0, "vx": 0, "vy": -v2,
             "color": "#ff6b35", "radius": 8, "type": "planet"},
        ]
    })
    return engine

HOHMANN_PLANETS = {
    # semi-major axis (AU), mass (Msun, display only), colour
    "Mercury": {"a": 0.387,  "mass": 1.660e-7, "color": "#b5b5b5"},
    "Venus":   {"a": 0.723,  "mass": 2.448e-6, "color": "#e8cda0"},
    "Earth":   {"a": 1.000,  "mass": 3.003e-6, "color": "#4fffb0"},
    "Mars":    {"a": 1.524,  "mass": 3.227e-7, "color": "#ff6b35"},
    "Jupiter": {"a": 5.203,  "mass": 9.545e-4, "color": "#c88b3a"},
    "Saturn":  {"a": 9.537,  "mass": 2.858e-4, "color": "#e4d191"},
    "Uranus":  {"a": 19.19,  "mass": 4.366e-5, "color": "#7de8e8"},
    "Neptune": {"a": 30.07,  "mass": 5.151e-5, "color": "#3f54ba"},
}

def hohmann_transfer(from_body="Earth", to_body="Mars"):
    """
    Hohmann transfer between two planets, with both burns.

    This is the textbook heliocentric leg: circular coplanar orbits, and the
    planets' own gravity is neglected ("gravity": False), exactly as the
    quoted Δv formula assumes. Escape from and capture by the planets are not
    included. The target planet starts at the phase angle for which it meets
    the spacecraft after half a transfer orbit.
    """
    if from_body not in HOHMANN_PLANETS or to_body not in HOHMANN_PLANETS:
        raise UserError(f"Unknown planet in transfer {from_body} -> {to_body}")
    if from_body == to_body:
        raise UserError("A transfer needs two different planets")
    p1, p2 = HOHMANN_PLANETS[from_body], HOHMANN_PLANETS[to_body]
    r1, r2 = p1["a"], p2["a"]

    G_sun = G_REBOUND  # AU^3 yr^-2 Msun^-1

    # Circular orbital velocities
    v1_circ = math.sqrt(G_sun / r1)
    v2_circ = math.sqrt(G_sun / r2)

    # Transfer ellipse: semi-major axis and speeds at each end (vis-viva)
    a_t = (r1 + r2) / 2.0
    v_t1 = math.sqrt(G_sun * (2/r1 - 1/a_t))
    v_t2 = math.sqrt(G_sun * (2/r2 - 1/a_t))
    dv1 = v_t1 - v1_circ
    dv2 = v2_circ - v_t2

    # Transfer time: half the period of the transfer ellipse
    T_transfer = math.pi * math.sqrt(a_t**3 / G_sun)

    # Launch window: the target must reach angle pi exactly at arrival
    phase = math.pi - (v2_circ / r2) * T_transfer
    phase_deg = (math.degrees(phase) + 180) % 360 - 180

    engine = ReboundEngine()
    engine.load_scenario({
        "name": f"Hohmann: {from_body} → {to_body}",
        "description": (f"Δv₁={abs(dv1):.4f} AU/yr  Δv₂={abs(dv2):.4f} AU/yr  "
                        f"T={T_transfer:.3f} yr  launch phase {phase_deg:.1f}°"),
        "collisions": False,
        "assumptions": ["Circular, coplanar planet orbits at each planet's mean distance",
                        "Planet gravity is neglected, so the Δv values exclude escape and capture"],
        "units": "solar",
        "integrator": "ias15",
        "t_per_frame": T_transfer / 300,
        "scale": 150.0 if r2 < 3 else 80.0,
        "maneuvers": [{"t": T_transfer, "body": "Spacecraft", "match": to_body}],
        "bodies": [
            # Sun
            {"name": "Sun", "mass": 1.0,
             "x": 0, "y": 0, "vx": 0, "vy": 0,
             "color": "#fff200", "radius": 20, "type": "star"},
            # Departure planet
            {"name": from_body, "mass": p1["mass"], "gravity": False,
             "x": r1, "y": 0, "vx": 0, "vy": v1_circ,
             "color": p1["color"], "radius": 7, "type": "planet"},
            # Arrival planet, at the launch-window phase angle
            {"name": to_body, "mass": p2["mass"], "gravity": False,
             "x": r2 * math.cos(phase), "y": r2 * math.sin(phase),
             "vx": -v2_circ * math.sin(phase), "vy": v2_circ * math.cos(phase),
             "color": p2["color"], "radius": 5, "type": "planet"},
            # Spacecraft — just after the departure burn
            {"name": "Spacecraft", "mass": 1e-27, "gravity": False,   # ~2 tonnes
             "x": r1, "y": 0, "vx": 0, "vy": v_t1,
             "color": "#ffffff", "radius": 3, "type": "spacecraft"},
        ]
    })

    return engine


# ── TEST ─────────────────────────────────────────────────────
if __name__ == "__main__":
    print("Testing ReboundEngine...")

    # Test 1: Solar system from Horizons
    print("\n[1] Real solar system (NASA Horizons)...")
    try:
        eng = solar_system_real()
        frame = eng.get_frame()
        print(f"    Bodies: {frame['N']}")
        for b in frame['bodies']:
            print(f"    {b['name']:10s} x={b['x']:8.4f} AU  y={b['y']:8.4f} AU  v={b['speed']:.4f} AU/yr")
        frame2 = eng.step(100)
        print(f"    After 100 frames: t={frame2['t']:.4f} yr  ΔE/E={frame2['energy_drift']:.2e}")
        print("    ✓ Solar system OK")
    except Exception as e:
        print(f"    ✗ Error: {e}")

    # Test 2: Figure-8
    print("\n[2] Figure-8 choreography...")
    try:
        eng8 = three_body_figure8()
        f = eng8.step(200)
        print(f"    t={f['t']:.4f}  ΔE/E={f['energy_drift']:.2e}")
        print("    ✓ Figure-8 OK")
    except Exception as e:
        print(f"    ✗ Error: {e}")

    # Test 3: Hohmann transfer
    print("\n[3] Hohmann transfer Earth → Mars...")
    try:
        eng_h = hohmann_transfer("Earth", "Mars")
        f = eng_h.step(50)
        print(f"    t={f['t']:.4f} yr  {f['N']} bodies")
        print("    ✓ Hohmann OK")
    except Exception as e:
        print(f"    ✗ Error: {e}")

    # Test 4: Binary star
    print("\n[4] Binary star system e=0.5...")
    try:
        eng_b = binary_star_system(mass1=1.0, mass2=0.8, separation=3.0, eccentricity=0.5)
        f = eng_b.step(100)
        print(f"    t={f['t']:.4f} yr  ΔE/E={f['energy_drift']:.2e}")
        print("    ✓ Binary OK")
    except Exception as e:
        print(f"    ✗ Error: {e}")
    
    # Test 5: Error handling
    print("\n[5] Testing error handling...")
    try:
        eng_empty = ReboundEngine()
        frame = eng_empty.get_frame()
        print(f"    Empty engine returns: {frame['N']} bodies")
        print("    ✓ Error handling OK")
    except Exception as e:
        print(f"    ✗ Error: {e}")

    print("\n" + "=" * 50)
    print("All tests complete!")
