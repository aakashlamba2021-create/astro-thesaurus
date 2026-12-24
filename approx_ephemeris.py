"""
Approximate planet positions, used only when NASA JPL Horizons is unreachable.

Keplerian elements and rates from E. M. Standish, "Approximate Positions of the
Planets" (JPL Solar System Dynamics, https://ssd.jpl.nasa.gov/planets/approx_pos.html),
Table 1, valid 1800-2050, J2000 ecliptic. Good to arcminutes for the planets,
i.e. fine for display and teaching, not for ephemeris work.
"""
import math

from orbital_physics import G_REBOUND

# a (AU), e, I (deg), L (deg), long. of perihelion (deg), long. of node (deg);
# then the same six per Julian century
_ELEMENTS = {
    "Mercury": ((0.38709927, 0.20563593, 7.00497902, 252.25032350, 77.45779628, 48.33076593),
                (0.00000037, 0.00001906, -0.00594749, 149472.67411175, 0.16047689, -0.12534081)),
    "Venus":   ((0.72333566, 0.00677672, 3.39467605, 181.97909950, 131.60246718, 76.67984255),
                (0.00000390, -0.00004107, -0.00078890, 58517.81538729, 0.00268329, -0.27769418)),
    "Earth":   ((1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0.0),
                (0.00000562, -0.00004392, -0.01294668, 35999.37244981, 0.32327364, 0.0)),
    "Mars":    ((1.52371034, 0.09339410, 1.84969142, -4.55343205, -23.94362959, 49.55953891),
                (0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343)),
    "Jupiter": ((5.20288700, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909),
                (-0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106)),
    "Saturn":  ((9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448),
                (-0.00125060, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794)),
    "Uranus":  ((19.18916464, 0.04725744, 0.77263783, 313.23810451, 170.95427630, 74.01692503),
                (-0.00196176, -0.00004397, -0.00242939, 428.48202785, 0.40805281, 0.04240589)),
    "Neptune": ((30.06992276, 0.00859048, 1.77004347, -55.12002969, 44.96476227, 131.78422574),
                (0.00026291, 0.00005105, 0.00035372, 218.45945325, -0.32241464, -0.00508664)),
}

# Planetary system masses (planet + moons) in solar masses, IAU/JPL values
_MASS = {"Mercury": 1.6601e-7, "Venus": 2.4478e-6, "Earth": 3.0404e-6, "Mars": 3.2272e-7,
         "Jupiter": 9.5479e-4, "Saturn": 2.8589e-4, "Uranus": 4.3662e-5, "Neptune": 5.1514e-5}

FIRST_YEAR, LAST_YEAR = 1800, 2050
SUPPORTED = ("Sun",) + tuple(_ELEMENTS)


def covers(jd):
    """True if the elements are valid at this Julian date."""
    return FIRST_YEAR <= 2000 + (jd - 2451545.0) / 365.2425 <= LAST_YEAR + 1


def heliocentric_state(name, jd):
    """Position (AU) and velocity (AU/yr) relative to the Sun, J2000 ecliptic."""
    base, rate = _ELEMENTS[name]
    T = (jd - 2451545.0) / 36525.0
    a, e, inc, L, peri, node = (b + r * T for b, r in zip(base, rate))
    omega = math.radians(peri - node)
    M = math.radians((L - peri + 180) % 360 - 180)
    E = M + e * math.sin(M)
    for _ in range(50):
        step = (E - e * math.sin(E) - M) / (1 - e * math.cos(E))
        E -= step
        if abs(step) < 1e-14:
            break
    mu = G_REBOUND * (1 + _MASS[name])
    n = math.sqrt(mu / a ** 3)
    b = math.sqrt(1 - e * e)
    rate_E = n / (1 - e * math.cos(E))
    plane = ((a * (math.cos(E) - e), a * b * math.sin(E)),
             (-a * math.sin(E) * rate_E, a * b * math.cos(E) * rate_E))
    cw, sw = math.cos(omega), math.sin(omega)
    cn, sn = math.cos(math.radians(node)), math.sin(math.radians(node))
    ci, si = math.cos(math.radians(inc)), math.sin(math.radians(inc))

    def rotate(px, py):
        return ((cw * cn - sw * sn * ci) * px + (-sw * cn - cw * sn * ci) * py,
                (cw * sn + sw * cn * ci) * px + (-sw * sn + cw * cn * ci) * py,
                (sw * si) * px + (cw * si) * py)
    return rotate(*plane[0]), rotate(*plane[1])


def approximate_bodies(names, jd):
    """Body dicts (mass, x..vz) for the named bodies, for ReboundEngine.load_scenario."""
    out = []
    for name in names:
        if name == "Sun":
            out.append({"name": name, "mass": 1.0})
            continue
        (x, y, z), (vx, vy, vz) = heliocentric_state(name, jd)
        out.append({"name": name, "mass": _MASS[name], "x": x, "y": y, "z": z,
                    "vx": vx, "vy": vy, "vz": vz})
    return out
