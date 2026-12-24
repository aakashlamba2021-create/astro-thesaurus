"""UTC (people) and TDB (NASA Horizons). No network needed, except where marked."""
import datetime
import math

import pytest

import rebound_engine
import simulation_service
from time_scales import datetime_to_jd, tdb_minus_utc, tdb_to_utc, utc_to_tdb

UTC = datetime.timezone.utc


@pytest.mark.parametrize("date, seconds", [
    ((2026, 12, 24), 69.184), ((2016, 12, 31), 68.184), ((2017, 1, 1), 69.184),      # a leap second between them
    ((1999, 1, 1), 64.184), ((1972, 1, 1), 42.184), ((2400, 1, 1), 69.184)])
def test_leap_seconds(date, seconds):
    assert tdb_minus_utc(datetime_to_jd(datetime.datetime(*date))) == pytest.approx(seconds, abs=1e-6)


# del_T printed by JPL Horizons for 1 June of each year (vector table, TIME_TYPE=UT), 2026-12-24
@pytest.mark.parametrize("year, horizons, tolerance", [
    (1610, 94.476, 15), (1700, 14.690, 6), (1750, 17.412, 5), (1850, 9.592, 3), (1880, -3.307, 3),
    (1910, 11.692, 1), (1935, 24.134, 1), (1955, 30.529, 1), (1969, 39.630, 0.1), (2026, 69.185, 0.01)])
def test_difference_agrees_with_horizons(year, horizons, tolerance):
    jd = datetime_to_jd(datetime.datetime(year, 6, 1))
    assert tdb_minus_utc(jd) == pytest.approx(horizons, abs=tolerance)


@pytest.mark.parametrize("year", [1610, 1799, 1850, 1969, 1972, 2017, 2026, 2400])
def test_conversion_there_and_back(year):
    jd = datetime_to_jd(datetime.datetime(year, 1, 1))
    assert (tdb_to_utc(utc_to_tdb(jd)) - jd) * 86400 == pytest.approx(0, abs=1e-3)


def test_now_is_requested_from_horizons_in_tdb(monkeypatch):
    """P5-15: the UTC date was passed on as if it were TDB, 69 s too early."""
    asked = []

    def horizons(sim, name, jd):
        asked.append(jd)
        sim.add(m=1.0 if name == "Sun" else 1e-6, x=0.0 if name == "Sun" else 1.0)
    monkeypatch.setattr(rebound_engine, "add_from_horizons", horizons)
    monkeypatch.setattr(simulation_service, "_epoch", {"jd": None, "at": 0.0})
    now = rebound_engine.julian_date()

    engine = simulation_service.load_horizons(["Sun", "Earth"])
    rebound_engine.ReboundEngine().load_from_horizons(["Sun", "Earth"])
    assert len(asked) == 4
    assert all((jd - now) * 86400 == pytest.approx(69.184, abs=5) for jd in asked)
    assert rebound_engine.tdb_to_iso(engine._epoch_jd)[:10] == engine._start_date


def test_displayed_time_is_utc():
    jd = utc_to_tdb(datetime_to_jd(datetime.datetime(2020, 12, 21, 18, 20)))
    assert rebound_engine.tdb_to_iso(jd) == "2020-12-21 18:20"


@pytest.mark.network
def test_horizons_agrees_that_utc_noon_is_this_tdb_date():
    """Mercury at a UTC time, asked for as UT and as our TDB date, is within 100 m."""
    import urllib.parse
    import urllib.request

    def mercury(jd, scale):
        query = urllib.parse.urlencode({
            "format": "text", "COMMAND": "'199'", "OBJ_DATA": "'NO'", "EPHEM_TYPE": "'VECTORS'", "CENTER": "'500@10'",
            "TLIST": f"'{jd:.9f}'", "VEC_TABLE": "'1'", "VEC_LABELS": "'NO'", "TIME_TYPE": f"'{scale}'"})
        with urllib.request.urlopen("https://ssd.jpl.nasa.gov/api/horizons.api?" + query, timeout=30) as reply:
            return [float(v) for v in reply.read().decode().split("$$SOE")[1].split("\n")[2].split()]
    jd = datetime_to_jd(datetime.datetime(2026, 6, 1, 12))
    right = mercury(jd, "UT")
    assert math.dist(right, mercury(utc_to_tdb(jd), "TDB")) < 0.1
    assert math.dist(right, mercury(jd, "TDB")) > 1000         # km; what v2.1 used


@pytest.mark.network
def test_great_conjunction_of_2020():
    """Jupiter and Saturn were 6.1 arcminutes apart in the sky at 18:20 UTC (geometric positions)."""
    result = simulation_service.prepare("solar system", None, "2020-12-21T18:20")
    assert result["data_source"]["kind"] == "horizons", result
    at = {b["name"]: [b[k] for k in "xyz"] for b in result["frame"]["bodies"]}
    jupiter, saturn = ([p - q for p, q in zip(at[n], at["Earth"])] for n in ("Jupiter", "Saturn"))
    cosine = sum(p * q for p, q in zip(jupiter, saturn)) / math.hypot(*jupiter) / math.hypot(*saturn)
    assert math.degrees(math.acos(cosine)) * 60 == pytest.approx(6.1, abs=0.2)
