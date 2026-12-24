"""
Compares the numbers in an answer with the data the model was given.

"687" is only supported if the data has that number, and "687 kg" only if it is
a mass there too. A correct conversion ("1.88 years" for 686.97 days) counts.
"""
import re

_NUMBER = (r"(?<![\w.])(?P<number>\d[\d,]*(?:\.\d+)?(?:e[+-]?\d+)?)"
           r"(?:\s*[×x*]\s*10\s*(?:\^|\*\*)?\s*(?P<power>[+\-−]?\d+|[⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+))?")
_SUPERSCRIPTS = str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹−", "+-0123456789-")
_SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}

_AU_KM, _DAY_S = 149597870.7, 86400.0
# pattern: (what it measures, size in the base unit). (?-i:...) is case-sensitive.
_UNITS = {
    r"km\s?/\s?s|km s\^?(?:-1|⁻¹)|kilomet(?:er|re)s? per second": ("speed", 1.0),
    r"m\s?/\s?s|met(?:er|re)s? per second": ("speed", 1e-3),
    r"km\s?/\s?h|kph|kilomet(?:er|re)s? per hour": ("speed", 1 / 3600),
    r"au\s?/\s?(?:yr|year)|au per year": ("speed", _AU_KM / (365.25 * _DAY_S)),
    r"au\s?/\s?day|au per day": ("speed", _AU_KM / _DAY_S),
    r"g\s?/\s?cm(?:\^?3|³)": ("density", 1.0), r"kg\s?/\s?m(?:\^?3|³)": ("density", 1e-3),
    r"m\s?/\s?s(?:\^?2|²)": ("acceleration", 1.0),
    r"arc-?sec(?:ond)?s?(?:\s?/\s?| per )(?:century|cy)": ("precession", 1.0),
    r"days?|(?-i:d)": ("time", 1.0), r"hours?|hrs?|(?-i:h)": ("time", 1 / 24),
    r"minutes?|mins?": ("time", 1 / 1440), r"seconds?|secs?|(?-i:s)": ("time", 1 / _DAY_S),
    r"weeks?": ("time", 7.0), r"months?": ("time", 30.4375), r"years?|yrs?": ("time", 365.25),
    r"km|kilomet(?:er|re)s?": ("length", 1.0), r"(?-i:m)|met(?:er|re)s?": ("length", 1e-3),
    r"miles?": ("length", 1.609344), r"au|astronomical units?": ("length", _AU_KM),
    r"light[- ]years?|(?-i:ly)": ("length", 9.4607e12), r"parsecs?|(?-i:pc)": ("length", 3.0857e13),
    r"earth radii": ("length", 6371.0), r"jupiter radii": ("length", 69911.0), r"solar radii": ("length", 695700.0),
    r"kg|kilograms?": ("mass", 1.0), r"tonnes?|tons?": ("mass", 1e3),
    r"solar mass(?:es)?|(?-i:M☉|Msun)": ("mass", 1.98841e30), r"earth mass(?:es)?": ("mass", 5.9722e24),
    r"jupiter mass(?:es)?": ("mass", 1.89813e27),
    r"degrees?|deg|°(?!\s?[CF])": ("angle", 1.0), r"arc-?min(?:ute)?s?": ("angle", 1 / 60),
    r"arc-?sec(?:ond)?s?": ("angle", 1 / 3600), r"radians?|rad": ("angle", 57.29577951),
    r"%|percent|per cent": ("percent", 1.0), r"(?-i:K)|kelvins?": ("temperature", 1.0),
}
_unit_list = list(_UNITS.values())
_UNIT = ("(?:" + "|".join(f"(?P<u{i}>{pattern})" for i, pattern in enumerate(_UNITS)) + r")(?![\w/^²³])")
_QUANTITY = re.compile(
    _NUMBER + rf"(?:\s*(?P<scale>{'|'.join(_SCALES)})\b)?(?:(?:\s*|-)(?:{_UNIT}))?", re.I)
_RANGE = re.compile(r"\s*(?:to|–|-)\s*", re.I)


def quantities(text):
    """[(token as written, value, unit kind or None, size of the unit)]"""
    found, ends = [], []
    for m in _QUANTITY.finditer(text):
        try:
            value = float(m["number"].replace(",", ""))
            if m["power"]:
                value *= 10.0 ** int(m["power"].translate(_SUPERSCRIPTS))
        except (ValueError, OverflowError):
            continue
        value *= _SCALES[m["scale"].lower()] if m["scale"] else 1.0
        kind, size = next((_unit_list[int(k[1:])] for k, v in m.groupdict().items()
                           if v and re.fullmatch(r"u\d+", k)), (None, 1.0))
        # "from 21.97 to 26.5 km/s": the first number has the unit of the second
        if kind and found and found[-1][2] is None and _RANGE.fullmatch(text[ends[-1]:m.start()]):
            found[-1] = (*found[-1][:2], kind, size)
        found.append((m["number"], value, kind, size))
        ends.append(m.end())
    return found


def _close(value, known, tolerance):
    return abs(value - known) <= tolerance * abs(known)


def _supported(quantity, known):
    _, value, kind, size = quantity
    small = value.is_integer() and value <= 10
    if kind is None:
        # "2 burns" and list numbering need no source
        return small or any(_close(value, k[1], 0.01) for k in known)
    tolerance = 0.1 if small else 0.01                    # "about 2 years" for 1.88
    return any(_close(value * size, k[1] * k[3], tolerance) if k[2] == kind
               else k[2] is None and _close(value, k[1], 0.01) for k in known)


def unsupported(answer, context):
    """Numbers of the answer, as written, that the context does not support."""
    known = quantities(context)
    return list(dict.fromkeys(q[0] for q in quantities(answer) if not _supported(q, known)))
