"""
Converts between UTC, which people use, and TDB, which ephemerides use.

NASA JPL Horizons reads the Julian date of a state vector as TDB. Since 2017 TDB
is 69.184 s ahead of UTC, in which time Mercury moves about 3,300 km.

From 1972 on the difference is the published number of leap seconds plus
32.184 s. Before that there was no such UTC, and dates are read as Universal
Time (UT1), with the difference from the polynomials of Espenak and Meeus
(https://eclipse.gsfc.nasa.gov/SEcat5/deltatpoly.html). They agree with the values
Horizons uses to 3 s from 1850, 6 s in 1700 and 14 s in 1610. Future leap seconds are
unknown, so today's value is kept. The periodic difference between TDB and TT,
under 0.002 s, is left out.
"""
import bisect
import datetime

J2000_JD = 2451545.0
_J2000 = datetime.datetime(2000, 1, 1, 12)

# First day (UTC) of each value of TAI - UTC, in seconds. Source: IERS Bulletin C
_LEAP_SECONDS = [
    ((1972, 1), 10), ((1972, 7), 11), ((1973, 1), 12), ((1974, 1), 13), ((1975, 1), 14), ((1976, 1), 15),
    ((1977, 1), 16), ((1978, 1), 17), ((1979, 1), 18), ((1980, 1), 19), ((1981, 7), 20), ((1982, 7), 21),
    ((1983, 7), 22), ((1985, 7), 23), ((1988, 1), 24), ((1990, 1), 25), ((1991, 1), 26), ((1992, 7), 27),
    ((1993, 7), 28), ((1994, 7), 29), ((1996, 1), 30), ((1997, 7), 31), ((1999, 1), 32), ((2006, 1), 33),
    ((2009, 1), 34), ((2012, 7), 35), ((2015, 7), 36), ((2017, 1), 37)]

# TT - UT1 in seconds: (from year, year where t = 0, coefficients of t^0, t^1, ...)
_DELTA_T = [
    (1600, 1600, (120, -0.9808, -0.01532, 1 / 7129)),
    (1700, 1700, (8.83, 0.1603, -0.0059285, 0.00013336, -1 / 1174000)),
    (1800, 1800, (13.72, -0.332447, 0.0068612, 0.0041116, -0.00037436, 0.0000121272,
                  -0.0000001699, 0.000000000875)),
    (1860, 1860, (7.62, 0.5737, -0.251754, 0.01680668, -0.0004473624, 1 / 233174)),
    (1900, 1900, (-2.79, 1.494119, -0.0598939, 0.0061966, -0.000197)),
    (1920, 1920, (21.20, 0.84493, -0.076100, 0.0020936)),
    (1941, 1950, (29.07, 0.407, -1 / 233, 1 / 2547)),
    (1961, 1975, (45.45, 1.067, -1 / 260, -1 / 718))]


def datetime_to_jd(moment):
    """Julian date in the time scale of `moment` itself (naive datetimes are taken as they are)."""
    if moment.tzinfo:
        moment = moment.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return J2000_JD + (moment - _J2000).total_seconds() / 86400.0


_LEAP_JD = [datetime_to_jd(datetime.datetime(y, m, 1)) for (y, m), _ in _LEAP_SECONDS]


def tdb_minus_utc(jd_utc):
    """Seconds to add to a UTC Julian date to get TDB."""
    if jd_utc >= _LEAP_JD[0]:
        return _LEAP_SECONDS[bisect.bisect_right(_LEAP_JD, jd_utc) - 1][1] + 32.184
    year = 2000 + (jd_utc - J2000_JD) / 365.2425
    _, zero, coefficients = next((row for row in reversed(_DELTA_T) if year >= row[0]), _DELTA_T[0])
    t = max(year, _DELTA_T[0][0]) - zero
    return sum(c * t ** n for n, c in enumerate(coefficients))


def utc_to_tdb(jd_utc):
    return jd_utc + tdb_minus_utc(jd_utc) / 86400.0


def tdb_to_utc(jd_tdb):
    guess = jd_tdb - tdb_minus_utc(jd_tdb) / 86400.0
    return jd_tdb - tdb_minus_utc(guess) / 86400.0
