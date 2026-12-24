"""
Curated reference notes: the single source for the chatbot's concept documents.

rebuild_balanced.py and add_concept.py load these into ChromaDB. They are also
searched directly when the database has not been built, so basic questions work
right after installation.
"""
import re

CURATED_SOURCE = "Astro Thesaurus curated notes"

# Checked on 2026-12-24 against:
#   NASA NSSDC planetary fact sheets (nssdc.gsfc.nasa.gov/planetary/factsheet): perihelia, aphelia,
#     inclinations, Saturn's speed, periods of the Moon, Phobos and Deimos, escape velocity of the Sun
#   science.nasa.gov: numbers of moons (they grow, hence the dates) and the extent of Saturn's rings
# (id, text, type)
CONCEPTS = [
    ("concept_mars", (
        'SOLAR SYSTEM PLANET: Mars\n'
        'Semi-major axis: 1.524 AU\n'
        'Eccentricity: 0.0934\n'
        'Orbital period: 686.97 days\n'
        'Orbital period in years: 1.881\n'
        'Inclination: 1.85 degrees\n'
        'Perihelion: 1.381 AU\n'
        'Aphelion: 1.666 AU\n'
        'Speed: 24.07 km/s\n'
        'Hohmann transfer from Earth: 259 days\n'
        'Moons: Phobos (orbits in 7.65 hours), Deimos (orbits in 30.3 hours)\n'
        'DOMAIN: orbital_dynamics'
    ), "planet"),
    ("concept_earth", (
        'SOLAR SYSTEM PLANET: Earth\n'
        'Semi-major axis: 1.000 AU\n'
        'Eccentricity: 0.0167\n'
        'Orbital period: 365.25 days\n'
        'Speed: 29.78 km/s\n'
        'Moon distance: 384400 km\n'
        'Moon orbital period: 27.32 days\n'
        'Perihelion: 0.983 AU in early January\n'
        'Aphelion: 1.017 AU in early July\n'
        'Inclination: 0 degrees, because the ecliptic is the plane of its orbit\n'
        'DOMAIN: orbital_dynamics'
    ), "planet"),
    ("concept_venus", (
        'SOLAR SYSTEM PLANET: Venus\n'
        'Semi-major axis: 0.723 AU\n'
        'Eccentricity: 0.0067\n'
        'Orbital period: 224.70 days\n'
        'Speed: 35.02 km/s\n'
        'DOMAIN: orbital_dynamics'
    ), "planet"),
    ("concept_mercury", (
        'SOLAR SYSTEM PLANET: Mercury\n'
        'Semi-major axis: 0.387 AU\n'
        'Eccentricity: 0.2056\n'
        'Orbital period: 87.97 days\n'
        'Speed: 47.36 km/s\n'
        'Perihelion precession: 43 arcsec/century explained by GR\n'
        'DOMAIN: orbital_dynamics'
    ), "planet"),
    ("concept_jupiter", (
        'SOLAR SYSTEM PLANET: Jupiter\n'
        'Semi-major axis: 5.203 AU\n'
        'Eccentricity: 0.0489\n'
        'Orbital period: 4332.59 days\n'
        'Orbital period in years: 11.86\n'
        'Inclination: 1.304 degrees\n'
        'Speed: 13.07 km/s\n'
        'Trojan asteroids at L4 L5\n'
        'Estimated Trojans larger than 1 km: about 1 million\n'
        'Moons: 115 officially recognized as of 2026, the largest are Io Europa Ganymede Callisto (Galilean moons)\n'
        'Io Europa Ganymede in 4:2:1 resonance\n'
        'DOMAIN: orbital_dynamics'
    ), "planet"),
    ("concept_saturn", (
        'SOLAR SYSTEM PLANET: Saturn\n'
        'Semi-major axis: 9.537 AU\n'
        'Eccentricity: 0.0565\n'
        'Orbital period: 10759 days\n'
        'Orbital period in years: 29.46\n'
        'Speed: 9.67 km/s\n'
        'Inclination: 2.486 degrees\n'
        'Moons: 293 confirmed as of August 2026\n'
        'Rings within Roche limit\n'
        'Ring system extends up to 282000 km from the planet\n'
        'Cassini Division from 2:1 resonance with Mimas\n'
        'DOMAIN: orbital_dynamics'
    ), "planet"),
    ("concept_uranus", (
        'SOLAR SYSTEM PLANET: Uranus\n'
        'Semi-major axis: 19.19 AU\n'
        'Eccentricity: 0.0457\n'
        'Orbital period: 30688 days\n'
        'Axial tilt: 97.77 degrees\n'
        'DOMAIN: orbital_dynamics'
    ), "planet"),
    ("concept_neptune", (
        'SOLAR SYSTEM PLANET: Neptune\n'
        'Semi-major axis: 30.07 AU\n'
        'Eccentricity: 0.0113\n'
        'Orbital period: 60182 days\n'
        'Pluto in 3:2 resonance with Neptune\n'
        'DOMAIN: orbital_dynamics'
    ), "planet"),
    ("concept_hohmann", (
        'CONCEPT: Hohmann Transfer Orbit\n'
        'DEFINITION: Most fuel-efficient two-burn transfer between two circular coplanar orbits (for radius ratios above about 11.9 a three-burn bi-elliptic transfer can cost less)\n'
        'FORMULA: delta_v1 = sqrt(GM/r1)*(sqrt(2*r2/(r1+r2))-1)\n'
        'FORMULA: delta_v2 = sqrt(GM/r2)*(1-sqrt(2*r1/(r1+r2)))\n'
        'TRANSFER TIME: pi*sqrt((r1+r2)^3/(8*GM))\n'
        'EXAMPLE: Earth to Mars takes about 259 days with 5.6 km/s total heliocentric delta-v, excluding escape from Earth and capture at Mars\n'
        'RELATED: delta-v orbital transfer spacecraft\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_kepler1", (
        'CONCEPT: Kepler First Law\n'
        'Every planet orbits the Sun in an ellipse with Sun at one focus\n'
        'FORMULA: r = a(1-e^2)/(1+e*cos(theta))\n'
        'Perihelion: closest point, fastest speed\n'
        'Aphelion: farthest point, slowest speed\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_kepler2", (
        'CONCEPT: Kepler Second Law Equal Areas\n'
        'A line joining planet to Sun sweeps equal areas in equal times\n'
        'Conservation of angular momentum\n'
        'Planets move faster at perihelion slower at aphelion\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_kepler3", (
        'CONCEPT: Kepler Third Law Harmonic\n'
        'T^2 proportional to a^3\n'
        'FORMULA: T^2 = (4*pi^2/GM)*a^3\n'
        'EXAMPLE: Mars a=1.524 AU T=1.881 years check: 1.524^3=3.54 1.881^2=3.54\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_visviva", (
        'CONCEPT: Vis-Viva Equation\n'
        'FORMULA: v^2 = GM*(2/r - 1/a)\n'
        'v=orbital speed r=current distance a=semi-major axis\n'
        'Circular orbit: v=sqrt(GM/r)\n'
        'Escape velocity: v=sqrt(2GM/r)\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_lagrange", (
        'CONCEPT: Lagrange Points L1 L2 L3 L4 L5\n'
        'Five positions where a small body can keep a fixed arrangement with two large bodies in circular orbit. Three are unstable, two can be stable\n'
        'L1: between the bodies, unstable, SOHO spacecraft is near Sun-Earth L1\n'
        'L2: beyond the smaller body, unstable, James Webb Space Telescope orbits Sun-Earth L2\n'
        'L3: opposite side unstable\n'
        'L4: 60 degrees ahead stable Jupiter Trojans\n'
        'L5: 60 degrees behind stable Jupiter Trojans\n'
        'L4 and L5 are stable when the larger body is more than about 25 times as massive as the smaller\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_roche", (
        'CONCEPT: Roche Limit\n'
        'Distance inside which tidal forces overcome the self-gravity of a body held together only by gravity\n'
        'FORMULA (rigid body): d = 1.26*R_M*(rho_M/rho_m)^(1/3)\n'
        'FORMULA (fluid body): d = 2.44*R_M*(rho_M/rho_m)^(1/3)\n'
        "Saturn's main rings lie within its Roche limit\n"
        'Large moons cannot assemble inside the Roche limit\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_resonance", (
        'CONCEPT: Orbital Resonance Mean Motion\n'
        'Two bodies exert regular gravitational influence when periods are integer ratios\n'
        'EXAMPLES: Pluto Neptune 3:2, Io Europa Ganymede 4:2:1, TRAPPIST-1 chain. Jupiter and Saturn are only near 5:2\n'
        'Can stabilize or destabilize orbits\n'
        'Kirkwood gaps in asteroid belt from Jupiter resonances\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_threebody", (
        'CONCEPT: Three Body Problem N-body\n'
        'No general closed-form solution for three mutually gravitating bodies\n'
        'Special solutions: Lagrange points figure-8 choreography (Chenciner and Montgomery 2000)\n'
        'Chaotic sensitive to initial conditions\n'
        'Restricted three body: spacecraft in Earth-Moon system\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_eccentricity", (
        'CONCEPT: Orbital Eccentricity\n'
        'e=0 circle, 0<e<1 ellipse, e=1 parabola, e>1 hyperbola\n'
        'EXAMPLES: Earth 0.017 Mars 0.093 Pluto 0.248 Halley comet 0.967\n'
        'FORMULA: e=sqrt(1-(b/a)^2)\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_escape", (
        'CONCEPT: Escape Velocity\n'
        "Minimum speed to leave a body's gravity without further thrust\n"
        'FORMULA: v=sqrt(2GM/r)\n'
        'Earth: 11.2 km/s Moon: 2.38 km/s Mars: 5.03 km/s Jupiter: 59.5 km/s Sun: 617.6 km/s\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_gravity_assist", (
        'CONCEPT: Gravity Assist Gravitational Slingshot\n'
        'Spacecraft uses planet orbital motion to gain speed\n'
        'FORMULA: delta_v = 2*v_infinity*sin(turning_angle/2), where v_infinity is the speed relative to the planet\n'
        'Voyager used Jupiter Saturn assist\n'
        'Cassini used Venus Venus Earth Jupiter before Saturn\n'
        'New Horizons used Jupiter to reach Pluto sooner\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_tidal", (
        'CONCEPT: Tidal Locking Synchronous Rotation\n'
        'Rotation period equals orbital period same face always toward primary\n'
        'Cause: tides dissipate rotational energy until the rotation is synchronous\n'
        'Moon tidally locked to Earth\n'
        'Mercury in 3:2 spin-orbit resonance\n'
        'Most large moons tidally locked\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_perturbation", (
        'CONCEPT: Orbital Perturbation\n'
        'Deviation from Keplerian orbit due to additional gravity\n'
        'Sources: other planets non-spherical bodies atmospheric drag radiation\n'
        'Effects: precession of the perihelion, regression of the nodes, orbital decay\n'
        'Mercury perihelion precession 43 arcsec/century from General Relativity\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_binary", (
        'CONCEPT: Binary Star System\n'
        'Two stars orbiting common center of mass barycenter\n'
        'CLASSES: visual spectroscopic eclipsing contact\n'
        'Orbital period from hours to thousands of years\n'
        'Mass ratio determines barycenter position\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_inclination", (
        'CONCEPT: Orbital Inclination\n'
        'Angle between orbital plane and reference plane\n'
        'Prograde: inclination less than 90 degrees\n'
        'Retrograde: inclination greater than 90 degrees\n'
        'Earth equatorial plane reference for satellites\n'
        'Ecliptic plane reference for solar system\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_semimajor", (
        'CONCEPT: Semi-Major Axis\n'
        'Half the longest diameter of elliptical orbit\n'
        'Determines orbital period via Kepler third law\n'
        'Average of perihelion and aphelion distances\n'
        'a = (perihelion + aphelion) / 2\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_halley", (
        'COMET: Halley Comet\n'
        'Orbital period: 75-76 years\n'
        'Semi-major axis: 17.8 AU\n'
        'Eccentricity: 0.967\n'
        'Perihelion: 0.586 AU inside Venus orbit\n'
        'Aphelion: 35 AU beyond Neptune\n'
        'Last perihelion: 1986 Next: 2061\n'
        'DOMAIN: orbital_dynamics'
    ), "comet"),
    ("concept_barycenter", (
        'CONCEPT: Barycenter Centre of Mass\n'
        'The common point that two or more bodies orbit\n'
        'FORMULA: distance of body 1 from barycenter r1 = a*m2/(m1+m2)\n'
        'EXAMPLES: The Earth-Moon barycenter is inside Earth, about 4670 km from its centre. The Pluto-Charon barycenter lies outside Pluto\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_hill", (
        'CONCEPT: Hill Sphere Sphere of Influence\n'
        "Region where a body's gravity dominates over that of the larger body it orbits, so it can keep moons\n"
        'FORMULA: r_H = a*(1-e)*(m/(3*M))^(1/3)\n'
        "EXAMPLE: Earth's Hill sphere is about 1.5 million km (0.01 AU); the Moon at 384400 km is well inside\n"
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_deltav", (
        'CONCEPT: Delta-v Budget\n'
        'Total change of velocity a spacecraft can or must produce, a measure of mission cost\n'
        'FORMULA (Tsiolkovsky rocket equation): delta_v = v_exhaust*ln(m_initial/m_final)\n'
        'RELATED: Hohmann transfer, gravity assist\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_synodic", (
        'CONCEPT: Synodic Period and Launch Windows\n'
        'Time for two orbiting bodies to return to the same relative alignment\n'
        'FORMULA: 1/S = |1/T1 - 1/T2|\n'
        'EXAMPLE: Earth and Mars 780 days, about 26 months, so Mars launch windows open that often\n'
        'For an Earth to Mars Hohmann transfer Mars must be about 44 degrees ahead of Earth at launch\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_geostationary", (
        'CONCEPT: Geostationary and Geosynchronous Orbit\n'
        'Orbit with a period of one sidereal day, 23 h 56 min\n'
        "Radius 42164 km from Earth's centre, altitude 35786 km, speed 3.07 km/s\n"
        'Geostationary additionally needs zero inclination and zero eccentricity\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_precession", (
        'CONCEPT: Apsidal Precession\n'
        "Slow rotation of an orbit's ellipse within its plane\n"
        "Mercury's perihelion advances about 575 arcsec per century, of which about 43 come from General Relativity and nearly all the rest from the other planets\n"
        'A purely Newtonian simulation does not reproduce the 43 arcsec\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_kozai", (
        'CONCEPT: Kozai-Lidov Mechanism\n'
        'A distant inclined companion makes an orbit trade eccentricity for inclination in slow cycles\n'
        'CONSERVED: sqrt(1-e^2)*cos(i)\n'
        'Starts for mutual inclinations between about 39.2 and 140.8 degrees\n'
        'One route to hot Jupiters. It needs a three-dimensional simulation\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_circular_velocity", (
        'CONCEPT: Circular Orbital Velocity\n'
        'FORMULA: v = sqrt(GM/r)\n'
        'EXAMPLES: Earth around the Sun 29.78 km/s, low Earth orbit about 7.8 km/s, Moon around Earth 1.02 km/s\n'
        'In units of AU, years and solar masses v = 2*pi*sqrt(M/r)\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_hot_jupiter", (
        'CONCEPT: Hot Jupiter\n'
        'Gas giant exoplanet orbiting very close to its star, typically with a period under 10 days\n'
        'EXAMPLE: 51 Pegasi b, found in 1995, period 4.23 days\n'
        'Thought to form farther out and move inward by disk migration or high-eccentricity migration\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
    ("concept_nbody_integrators", (
        'CONCEPT: N-body Integrators\n'
        'N-body simulations advance many mutually attracting bodies in small time steps\n'
        'IAS15: 15th-order adaptive step, near machine precision, good for close encounters\n'
        'WHFast: symplectic, fast, bounded energy error, for planetary systems without close encounters\n'
        'MERCURIUS: hybrid of the two\n'
        'Good energy conservation shows accurate integration, not that the model matches reality\n'
        'DOMAIN: orbital_dynamics'
    ), "concept"),
]

BY_ID = {cid: {"id": cid, "text": text, "type": kind} for cid, text, kind in CONCEPTS}

PLANETS = ("mercury", "venus", "earth", "mars", "jupiter", "saturn", "uranus", "neptune")

_STOPWORDS = frozenset(
    "a an and are about at between by can concept definition describe did do does domain example "
    "examples explain find for formula from give has have how i in is it its long me many much of "
    "on or orbital orbit orbits show simulate tell that the their there they to two us was what "
    "when where which who why will with work works would you dynamics body bodies".split())


def title(text):
    """'CONCEPT: Vis-Viva Equation' -> 'Vis-Viva Equation'."""
    return text.split("\n", 1)[0].split(":", 1)[-1].strip()


def words(text):
    """Content words, lightly stemmed, for keyword search."""
    text = re.sub(r"'s\b", "", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w
            for w in re.findall(r"[a-z0-9]+", text) if w not in _STOPWORDS and len(w) > 1}


def keyword_search(question, n=3):
    """Curated notes ranked by shared words; words in the title count triple."""
    query = words(question)
    scored = []
    for doc in BY_ID.values():
        score = 3 * len(query & words(title(doc["text"]))) + len(query & words(doc["text"]))
        if score >= 3:
            scored.append((score, doc))
    scored.sort(key=lambda pair: -pair[0])
    return [doc for _, doc in scored[:n]]
