"""Exoplanet masses that are not plain measured values are named as such."""
import pytest

import ai_scenario_generator
import catalog
from datasets.download_mass_types import mass_type


@pytest.mark.parametrize("archive, expected", [
    ({"pl_bmassj": "1.0", "pl_bmassprov": "Mass", "pl_bmassjlim": "0"}, "mass"),
    ({"pl_bmassj": "1.0", "pl_bmassprov": "Msini", "pl_bmassjlim": "0"}, "minimum"),
    ({"pl_bmassj": "1.0", "pl_bmassprov": "Msin(i)/sin(i)", "pl_bmassjlim": "0"}, "mass"),
    ({"pl_bmassj": "1.0", "pl_bmassprov": "Mass", "pl_bmassjlim": "1"}, "upper limit"),
    ({"pl_bmassj": "1.0", "pl_bmassprov": "Mass", "pl_bmassjlim": "-1"}, "minimum"),
    ({"pl_bmassj": "1.0", "pl_bmassprov": "M-R relationship", "pl_bmassjlim": "0"}, "from radius"),
    ({"pl_bmassj": "1.3", "pl_bmassprov": "Mass", "pl_bmassjlim": "0"}, "unknown"),      # another mass than ours
    ({"pl_bmassj": "", "pl_bmassprov": "", "pl_bmassjlim": ""}, "unknown"),
    (None, "unknown"),
], ids=["mass", "msini", "deprojected", "upper", "lower", "radius", "changed", "no-mass", "gone"])
def test_the_type_follows_the_archive(archive, expected):
    assert mass_type(1.0, archive) == expected


def test_every_listed_mass_has_a_type():
    listed = {row["pl_name"] for row in catalog.exoplanets() if catalog.number(row, "pl_bmassj")}
    types = catalog._mass_types()
    assert set(types) == listed and set(types.values()) == {"mass", *catalog.MASS_NOTES}
    assert set(ai_scenario_generator._MASS_NOTICES) == set(catalog.MASS_NOTES)


def test_a_system_names_its_minimum_masses_and_keeps_the_values():
    found = ai_scenario_generator.get_scenario("tau Cet")
    note = next(n for n in found["notices"] if n.startswith("Minimum masses"))
    assert "tau Cet f" in note and "tau Cet e" not in note
    row = catalog.find_exoplanet("tau Cet f")
    body = next(b for b in found["scenario"]["bodies"] if b["name"] == "tau Cet f")
    assert body["mass"] == pytest.approx(float(row["pl_bmassj"]) * 9.5458e-4)


def test_measured_masses_get_no_warning():
    assert not any("mass" in n.lower() for n in ai_scenario_generator.get_scenario("TRAPPIST-1")["notices"])


def test_chat_data_says_that_a_mass_is_a_minimum():
    assert "Jupiter masses (minimum value" in catalog.describe_exoplanet(catalog.find_exoplanet("tau Cet f"))


def test_without_the_type_file_the_warning_is_general(monkeypatch):
    monkeypatch.setattr(catalog, "_mass_types", lambda: {})
    assert "not known whether" in catalog.describe_exoplanet(catalog.find_exoplanet("tau Cet f"))
