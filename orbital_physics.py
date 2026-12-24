"""
Orbital Physics Helper Functions
Ensures correct orbital velocities to prevent bodies from falling or escaping
"""

import math

# Physical constants in solar units (AU, yr, Msun)
G_SOLAR = 4 * math.pi**2  # AU^3 yr^-2 Msun^-1

# The same constant as REBOUND uses for units ('AU', 'yr', 'Msun'). It is 4e-5
# smaller than 4*pi^2 because REBOUND's year is the Julian year (365.25 days),
# while 4*pi^2 assumes the slightly longer Gaussian year. Initial conditions for
# a simulation must use this one, or "circular" orbits come out with e = 4e-5.
G_REBOUND = 1.3271244004193938e20 * 31_557_600.0**2 / 149_597_870_700.0**3

def circular_orbit_velocity(mass_central, radius):
    """
    Calculate circular orbital velocity for a body orbiting at given radius.
    
    Args:
        mass_central: Mass of central body (solar masses)
        radius: Orbital radius (AU)
    
    Returns:
        Orbital velocity (AU/yr)
    
    Formula: v = sqrt(GM/r)
    """
    return math.sqrt(G_SOLAR * mass_central / radius)


def orbital_period(mass_central, radius):
    """
    Calculate orbital period for circular orbit.
    
    Args:
        mass_central: Mass of central body (solar masses)
        radius: Orbital radius (AU)
    
    Returns:
        Period in years
    
    Formula: T = 2π * sqrt(r³/GM)
    """
    return 2 * math.pi * math.sqrt(radius**3 / (G_SOLAR * mass_central))


def velocity_from_period(radius, period_years):
    """
    Calculate velocity from known orbital period.
    
    Args:
        radius: Orbital radius (AU)
        period_years: Orbital period (years)
    
    Returns:
        Orbital velocity (AU/yr)
    """
    return 2 * math.pi * radius / period_years


def binary_velocities(mass1, mass2, separation, eccentricity=0.0):
    """
    Calculate velocities for two bodies in binary orbit.
    
    For eccentricity > 0 the returned speeds are those at PERIASTRON, so the
    bodies must be placed separation * (1 - eccentricity) apart, not
    `separation` apart. Doing the latter gives a different (possibly unbound)
    orbit.
    
    Args:
        mass1: Mass of first body (solar masses)
        mass2: Mass of second body (solar masses)
        separation: Semi-major axis of the relative orbit (AU); equals the
            distance between the bodies when the orbit is circular
        eccentricity: Orbital eccentricity (0 = circular)
    
    Returns:
        (v1, v2): Velocities for body 1 and body 2 (AU/yr)
    """
    mu = G_SOLAR * (mass1 + mass2)
    
    # For circular orbit
    if eccentricity == 0:
        r = separation
    else:
        # At periastron
        r = separation * (1 - eccentricity)
    
    # Total velocity
    v_total = math.sqrt(mu * (2/r - 1/separation))
    
    # Velocities proportional to mass ratio (momentum conservation)
    v1 =  v_total * mass2 / (mass1 + mass2)
    v2 = -v_total * mass1 / (mass1 + mass2)
    
    return v1, v2


def escape_velocity(mass_central, radius):
    """
    Calculate escape velocity at given radius.
    
    Args:
        mass_central: Mass of central body (solar masses)
        radius: Distance from central body (AU)
    
    Returns:
        Escape velocity (AU/yr)
    
    Formula: v_esc = sqrt(2GM/r)
    """
    return math.sqrt(2 * G_SOLAR * mass_central / radius)


def check_orbit_stability(mass_central, radius, velocity):
    """
    Check if an orbit is stable (circular, elliptical, parabolic, or hyperbolic).
    
    Args:
        mass_central: Mass of central body (solar masses)
        radius: Distance from central body (AU)
        velocity: Orbital velocity (AU/yr)
    
    Returns:
        dict with orbit type and parameters
    """
    v_circ = circular_orbit_velocity(mass_central, radius)
    v_esc = escape_velocity(mass_central, radius)
    
    # Specific orbital energy
    energy = 0.5 * velocity**2 - G_SOLAR * mass_central / radius
    
    if velocity < v_circ * 0.5:
        orbit_type = "WILL CRASH (too slow)"
    elif abs(velocity - v_circ) < v_circ * 0.05:
        orbit_type = "circular"
    elif velocity < v_esc:
        orbit_type = "elliptical"
    elif abs(velocity - v_esc) < v_esc * 0.01:
        orbit_type = "parabolic (barely bound)"
    else:
        orbit_type = "hyperbolic (unbound)"
    
    return {
        "type": orbit_type,
        "velocity": velocity,
        "v_circular": v_circ,
        "v_escape": v_esc,
        "ratio_to_circular": velocity / v_circ,
        "energy": energy,
        "is_stable": velocity >= v_circ * 0.5 and velocity < v_esc * 1.5
    }


# ── WHICH BODY DOES THIS ONE ORBIT? ───────────────────────────
#
# Orbital elements and orbit classification only mean something relative to the
# right centre: the Moon orbits Earth, not the Sun, and a circumbinary planet
# orbits the barycentre of both stars. Bodies here are plain dicts with
# mass/x/y/z/vx/vy/vz (missing components default to 0).

COMPARABLE_MASS_RATIO = 0.1   # companions above this fraction form a "multiple"


def _vec(body, keys):
    return tuple(float(body.get(k, 0.0) or 0.0) for k in keys)


def _pos(body):
    return _vec(body, ("x", "y", "z"))


def _vel(body):
    return _vec(body, ("vx", "vy", "vz"))


def _dist(a, b):
    return math.sqrt(sum((p - q) ** 2 for p, q in zip(_pos(a), _pos(b))))


def barycentre(bodies, indices):
    """Total mass, position and velocity of a group of bodies, as a body dict."""
    total = sum(float(bodies[i].get("mass", 0.0) or 0.0) for i in indices)
    if total <= 0:
        return None
    out = {"mass": total}
    for k in ("x", "y", "z", "vx", "vy", "vz"):
        out[k] = sum(float(bodies[i].get("mass", 0.0) or 0.0) *
                     float(bodies[i].get(k, 0.0) or 0.0) for i in indices) / total
    return out


def find_host(bodies, index):
    """
    Return the list of indices that body `index` orbits, or [] for the root.

    One index   -> an ordinary host (star, or the planet a moon belongs to).
    Two or more -> the body orbits the barycentre of that group (circumbinary).

    Method: a body belongs to a lighter-than-the-star host when it lies inside
    that host's Hill sphere, r_H = d (m / 3M)^(1/3); the nearest such host wins.
    Otherwise it orbits the dominant mass, or the barycentre of a compact
    group of comparable masses it is well outside of.
    """
    masses = [float(b.get("mass", 0.0) or 0.0) for b in bodies]
    if len(bodies) < 2 or max(masses) <= 0:
        return []
    root = max(range(len(bodies)), key=lambda i: (masses[i], -i))
    if index == root:
        return []

    # Hosts must be heavier (list order breaks exact ties, e.g. equal stars)
    heavier = [j for j in range(len(bodies)) if j != index and masses[j] > 0 and
               (masses[j] > masses[index] or (masses[j] == masses[index] and j < index))]
    if not heavier:
        return [root]

    # Moons: inside the Hill sphere of a non-root body
    in_hill = []
    for j in heavier:
        if j == root:
            continue
        r_hill = _dist(bodies[j], bodies[root]) * (masses[j] / (3 * masses[root])) ** (1 / 3)
        d = _dist(bodies[index], bodies[j])
        if 0 < d < r_hill:
            in_hill.append((d, j))
    if in_hill:
        return [min(in_hill)[1]]

    # Multiple stars: outside the whole group -> barycentre
    group = [j for j in heavier if masses[j] >= COMPARABLE_MASS_RATIO * masses[root]]
    if len(group) > 1:
        centre = barycentre(bodies, group)
        extent = max(_dist(bodies[j], centre) for j in group)
        if _dist(bodies[index], centre) > 2 * extent:
            return sorted(group)
        return [max(group, key=lambda j: masses[j] /
                    max(_dist(bodies[index], bodies[j]), 1e-30) ** 2)]
    return [root]


def relative_orbit(host, body, G=G_SOLAR):
    """
    Two-body orbit of `body` relative to `host` (both body dicts).

    Returns None when undefined (zero separation or no mass). Uses the total
    mass, so it is exact for comparable masses. `a` is negative for hyperbolic
    orbits, following the usual convention, and inf for a parabola.
    """
    mu = G * (float(host.get("mass", 0.0) or 0.0) + float(body.get("mass", 0.0) or 0.0))
    r_vec = [p - q for p, q in zip(_pos(body), _pos(host))]
    v_vec = [p - q for p, q in zip(_vel(body), _vel(host))]
    r = math.sqrt(sum(c * c for c in r_vec))
    if r <= 0 or mu <= 0:
        return None
    v2 = sum(c * c for c in v_vec)
    rv = sum(p * q for p, q in zip(r_vec, v_vec))
    e_vec = [((v2 - mu / r) * p - rv * q) / mu for p, q in zip(r_vec, v_vec)]
    e = math.sqrt(sum(c * c for c in e_vec))
    energy = v2 / 2 - mu / r
    a = math.inf if energy == 0 else -mu / (2 * energy)
    h2 = max(r * r * v2 - rv * rv, 0.0)
    return {
        "a": a, "e": e, "r": r, "speed": math.sqrt(v2), "mu": mu,
        "energy": energy, "periapsis": h2 / (mu * (1 + e)),
        "v_circular": math.sqrt(mu / r), "v_escape": math.sqrt(2 * mu / r),
        "period": 2 * math.pi * math.sqrt(a ** 3 / mu) if 0 < a < math.inf else None,
    }


def classify_eccentricity(e):
    """Name the conic section for an eccentricity."""
    # e is recomputed from positions and velocities, so an orbit requested with
    # exactly 0.05 can come back as 0.04999999999999993, depending on the platform.
    rounding = 1e-9
    if e < 0.05 - rounding:
        return "circular"
    if e < 0.6 - rounding:
        return "elliptical"
    if e < 1 - 1e-6:                 # long-period comets reach 0.9999 and are bound
        return "highly_eccentric"
    if e <= 1 + 1e-6:
        return "parabolic"
    return "hyperbolic"


# ── COMMON SYSTEMS ────────────────────────────────────────────

def earth_moon_system():
    """
    Returns correct Earth-Moon orbital parameters.
    
    Real values:
    - Moon orbital radius: 384,400 km = 0.00257 AU
    - Moon orbital period: 27.32 days = 0.0748 years
    - Moon mass: 7.342e22 kg = 3.694e-8 Msun
    - Earth mass: 5.972e24 kg = 3.003e-6 Msun
    """
    M_earth = 3.003e-6  # Msun
    M_moon = 3.694e-8   # Msun
    r_moon = 0.00257    # AU
    
    # Calculate correct velocity
    v_moon = circular_orbit_velocity(M_earth, r_moon)
    period_days = orbital_period(M_earth, r_moon) * 365.25
    
    return {
        "name": "Earth-Moon System",
        "description": f"Earth and Moon (T={period_days:.1f} days)",
        "units": "solar",
        "integrator": "ias15",
        "t_per_frame": 0.0001,  # ~0.037 days per frame
        "scale": 3000,
        "bodies": [
            {
                "name": "Earth",
                "mass": M_earth,
                "x": 0,
                "y": 0,
                "vx": 0,
                "vy": 0,
                "color": "#4fffb0",
                "radius": 14,
                "type": "planet"
            },
            {
                "name": "Moon",
                "mass": M_moon,
                "x": r_moon,
                "y": 0,
                "vx": 0,
                "vy": v_moon,
                "color": "#cccccc",
                "radius": 7,
                "type": "moon"
            }
        ],
        "_physics_notes": {
            "moon_velocity": f"{v_moon:.4f} AU/yr",
            "orbital_period": f"{period_days:.2f} days",
            "distance_km": 384400,
        }
    }


def sun_earth_moon_system():
    """
    Sun-Earth-Moon system with correct three-body dynamics.
    Note: This is actually quite complex due to Sun's influence on Moon!
    """
    M_sun = 1.0
    M_earth = 3.003e-6
    M_moon = 3.694e-8
    
    r_earth = 1.0  # AU (Earth's orbit)
    r_moon = 0.00257  # AU relative to Earth
    
    # Earth's velocity around Sun
    v_earth = circular_orbit_velocity(M_sun, r_earth)
    
    # Moon's velocity relative to Earth
    v_moon_rel = circular_orbit_velocity(M_earth, r_moon)
    
    # Moon's total velocity = Earth's velocity + Moon's velocity relative to Earth
    v_moon_total = v_earth + v_moon_rel
    
    return {
        "name": "Sun-Earth-Moon",
        "description": "Three-body system with actual Moon orbit",
        "units": "solar",
        "integrator": "ias15",
        "t_per_frame": 0.002,
        "scale": 300,
        "bodies": [
            {
                "name": "Sun",
                "mass": M_sun,
                "x": 0,
                "y": 0,
                "vx": 0,
                "vy": 0,
                "color": "#fff200",
                "radius": 20,
                "type": "star"
            },
            {
                "name": "Earth",
                "mass": M_earth,
                "x": r_earth,
                "y": 0,
                "vx": 0,
                "vy": v_earth,
                "color": "#4fffb0",
                "radius": 8,
                "type": "planet"
            },
            {
                "name": "Moon",
                "mass": M_moon,
                "x": r_earth + r_moon,  # Position Moon relative to Earth
                "y": 0,
                "vx": 0,
                "vy": v_moon_total,  # Total velocity in Sun's frame
                "color": "#cccccc",
                "radius": 4,
                "type": "moon"
            }
        ]
    }


# ── TESTING ───────────────────────────────────────────────────

if __name__ == "__main__":
    print("=" * 60)
    print("ORBITAL PHYSICS HELPER - TESTS")
    print("=" * 60)
    
    # Test 1: Earth orbit around Sun
    print("\n[Test 1] Earth's orbit around Sun")
    M_sun = 1.0
    r_earth = 1.0
    v_earth = circular_orbit_velocity(M_sun, r_earth)
    T_earth = orbital_period(M_sun, r_earth)
    print(f"  Radius:   {r_earth} AU")
    print(f"  Velocity: {v_earth:.4f} AU/yr")
    print(f"  Period:   {T_earth:.4f} years = {T_earth*365.25:.1f} days")
    print(f"  Expected: ~365 days ✓" if abs(T_earth - 1.0) < 0.01 else "  ERROR!")
    
    # Test 2: Moon's orbit around Earth
    print("\n[Test 2] Moon's orbit around Earth")
    M_earth = 3.003e-6
    r_moon = 0.00257
    v_moon = circular_orbit_velocity(M_earth, r_moon)
    T_moon = orbital_period(M_earth, r_moon)
    T_moon_days = T_moon * 365.25
    print(f"  Radius:   {r_moon} AU ({r_moon*149597871:.0f} km)")
    print(f"  Velocity: {v_moon:.4f} AU/yr")
    print(f"  Period:   {T_moon_days:.2f} days")
    print(f"  Expected: ~27.3 days ✓" if abs(T_moon_days - 27.3) < 1 else "  ERROR!")
    
    # Test 3: Check the WRONG velocity from the file
    print("\n[Test 3] Check original (WRONG) Moon velocity")
    v_wrong = 6.396
    check = check_orbit_stability(M_earth, r_moon, v_wrong)
    print(f"  Original velocity: {v_wrong} AU/yr")
    print(f"  Orbit type:        {check['type']}")
    print(f"  Ratio to circular: {check['ratio_to_circular']:.1f}x")
    print(f"  Escape velocity:   {check['v_escape']:.4f} AU/yr")
    print(f"  Is stable:         {check['is_stable']}")
    
    # Test 4: Check the CORRECT velocity
    print("\n[Test 4] Check correct Moon velocity")
    check = check_orbit_stability(M_earth, r_moon, v_moon)
    print(f"  Correct velocity:  {v_moon:.4f} AU/yr")
    print(f"  Orbit type:        {check['type']}")
    print(f"  Ratio to circular: {check['ratio_to_circular']:.2f}x")
    print(f"  Is stable:         {check['is_stable']}")
    
    # Test 5: Binary star system
    print("\n[Test 5] Binary star system (1 + 0.8 Msun, 3 AU apart)")
    v1, v2 = binary_velocities(1.0, 0.8, 3.0, eccentricity=0.0)
    print(f"  Star 1 velocity: {v1:.4f} AU/yr")
    print(f"  Star 2 velocity: {v2:.4f} AU/yr")
    print(f"  Momentum check:  {abs(1.0*v1 + 0.8*v2) < 0.0001} (should be ~0)")
    
    # Test 6: Generate Earth-Moon system
    print("\n[Test 6] Generate Earth-Moon system")
    em_system = earth_moon_system()
    moon = em_system["bodies"][1]
    print(f"  Moon velocity in scenario: {moon['vy']:.4f} AU/yr")
    print(f"  Period: {em_system['_physics_notes']['orbital_period']}")
    print(f"  ✓ Correct!" if abs(moon['vy'] - v_moon) < 0.001 else "  ERROR!")
    
    print("\n" + "=" * 60)
    print("All tests complete!")
    print("=" * 60)
