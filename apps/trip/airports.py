"""An airport's time zone, by its IATA code: what a flight's wall-clock departure means.

A confirmation email's `departs` is the clock at the departure airport ("19:00" at JFK), which is not the
trip's clock when the trip is somewhere else (a Lisbon trip's flight out of New York). Read on the trip's
clock it is the wrong instant, and flight status asks about the flight at the wrong hours (flights.py) and
the stop lands at the wrong time (bookings.py). The markup's `departs_utc`, when it has one, needs none of
this.

The airports here are the world's busiest and the ones a trip from New York is likeliest to use; an
airport not listed answers None and the caller keeps the trip's zone, as before. Zones are IANA names
(the tz database the server's zoneinfo reads).
"""

from __future__ import annotations

from datetime import tzinfo
from typing import Optional

ZONES = {
    # New York and the US Northeast
    "JFK": "America/New_York", "LGA": "America/New_York", "EWR": "America/New_York", "HPN": "America/New_York",
    "ISP": "America/New_York", "SWF": "America/New_York", "BOS": "America/New_York", "PHL": "America/New_York",
    "BWI": "America/New_York", "DCA": "America/New_York", "IAD": "America/New_York", "PVD": "America/New_York",
    "BDL": "America/New_York", "ALB": "America/New_York", "BUF": "America/New_York", "PIT": "America/New_York",
    "BTV": "America/New_York", "PWM": "America/New_York",
    # The rest of the US
    "ATL": "America/New_York", "CLT": "America/New_York", "MIA": "America/New_York", "FLL": "America/New_York",
    "MCO": "America/New_York", "TPA": "America/New_York", "PBI": "America/New_York", "RSW": "America/New_York",
    "JAX": "America/New_York", "RDU": "America/New_York", "CHS": "America/New_York", "SAV": "America/New_York",
    "DTW": "America/Detroit", "CLE": "America/New_York", "CMH": "America/New_York", "CVG": "America/New_York",
    "IND": "America/Indiana/Indianapolis", "BNA": "America/Chicago", "MSY": "America/Chicago",
    "ORD": "America/Chicago", "MDW": "America/Chicago", "DFW": "America/Chicago", "DAL": "America/Chicago",
    "IAH": "America/Chicago", "HOU": "America/Chicago", "AUS": "America/Chicago", "SAT": "America/Chicago",
    "MSP": "America/Chicago", "STL": "America/Chicago", "MCI": "America/Chicago", "MKE": "America/Chicago",
    "DEN": "America/Denver", "SLC": "America/Denver", "ABQ": "America/Denver", "PHX": "America/Phoenix",
    "LAS": "America/Los_Angeles", "LAX": "America/Los_Angeles", "SFO": "America/Los_Angeles",
    "OAK": "America/Los_Angeles", "SJC": "America/Los_Angeles", "SAN": "America/Los_Angeles",
    "SEA": "America/Los_Angeles", "PDX": "America/Los_Angeles", "BUR": "America/Los_Angeles",
    "SNA": "America/Los_Angeles", "ANC": "America/Anchorage", "HNL": "Pacific/Honolulu",
    "OGG": "Pacific/Honolulu", "SJU": "America/Puerto_Rico",
    # Canada
    "YYZ": "America/Toronto", "YUL": "America/Toronto", "YOW": "America/Toronto", "YVR": "America/Vancouver",
    "YYC": "America/Edmonton", "YHZ": "America/Halifax",
    # Mexico, the Caribbean, Central and South America
    "MEX": "America/Mexico_City", "NLU": "America/Mexico_City", "GDL": "America/Mexico_City",
    "MTY": "America/Monterrey", "OAX": "America/Mexico_City", "CUN": "America/Cancun", "PVR": "America/Mexico_City",
    "SJD": "America/Mazatlan", "NAS": "America/Nassau", "MBJ": "America/Jamaica", "PUJ": "America/Santo_Domingo",
    "SDQ": "America/Santo_Domingo", "AUA": "America/Aruba", "SXM": "America/Lower_Princes",
    "STT": "America/St_Thomas", "BGI": "America/Barbados", "SJO": "America/Costa_Rica", "LIR": "America/Costa_Rica",
    "PTY": "America/Panama", "BOG": "America/Bogota", "MDE": "America/Bogota", "CTG": "America/Bogota",
    "LIM": "America/Lima", "CUZ": "America/Lima", "SCL": "America/Santiago", "EZE": "America/Argentina/Buenos_Aires",
    "AEP": "America/Argentina/Buenos_Aires", "GRU": "America/Sao_Paulo", "GIG": "America/Sao_Paulo",
    "UIO": "America/Guayaquil", "MVD": "America/Montevideo",
    # The UK and Ireland
    "LHR": "Europe/London", "LGW": "Europe/London", "STN": "Europe/London", "LTN": "Europe/London",
    "LCY": "Europe/London", "MAN": "Europe/London", "EDI": "Europe/London", "GLA": "Europe/London",
    "DUB": "Europe/Dublin", "SNN": "Europe/Dublin",
    # Western Europe
    "LIS": "Europe/Lisbon", "OPO": "Europe/Lisbon", "FAO": "Europe/Lisbon", "FNC": "Atlantic/Madeira",
    "PDL": "Atlantic/Azores", "MAD": "Europe/Madrid", "BCN": "Europe/Madrid", "AGP": "Europe/Madrid",
    "SVQ": "Europe/Madrid", "VLC": "Europe/Madrid", "PMI": "Europe/Madrid", "IBZ": "Europe/Madrid",
    "CDG": "Europe/Paris", "ORY": "Europe/Paris", "NCE": "Europe/Paris", "LYS": "Europe/Paris", "MRS": "Europe/Paris",
    "BRU": "Europe/Brussels", "AMS": "Europe/Amsterdam", "LUX": "Europe/Luxembourg",
    "FRA": "Europe/Berlin", "MUC": "Europe/Berlin", "BER": "Europe/Berlin", "HAM": "Europe/Berlin",
    "DUS": "Europe/Berlin", "ZRH": "Europe/Zurich", "GVA": "Europe/Zurich", "BSL": "Europe/Zurich",
    "VIE": "Europe/Vienna", "PRG": "Europe/Prague", "BUD": "Europe/Budapest", "WAW": "Europe/Warsaw",
    "KRK": "Europe/Warsaw", "CPH": "Europe/Copenhagen", "ARN": "Europe/Stockholm", "OSL": "Europe/Oslo",
    "HEL": "Europe/Helsinki", "KEF": "Atlantic/Reykjavik",
    # Italy, Greece and the Mediterranean
    "FCO": "Europe/Rome", "CIA": "Europe/Rome", "MXP": "Europe/Rome", "LIN": "Europe/Rome", "VCE": "Europe/Rome",
    "FLR": "Europe/Rome", "PSA": "Europe/Rome", "NAP": "Europe/Rome", "BLQ": "Europe/Rome", "CTA": "Europe/Rome",
    "PMO": "Europe/Rome", "ATH": "Europe/Athens", "JTR": "Europe/Athens", "JMK": "Europe/Athens",
    "HER": "Europe/Athens", "MLA": "Europe/Malta", "DBV": "Europe/Zagreb", "SPU": "Europe/Zagreb",
    "IST": "Europe/Istanbul", "SAW": "Europe/Istanbul",
    # The Middle East and Africa
    "TLV": "Asia/Jerusalem", "DXB": "Asia/Dubai", "AUH": "Asia/Dubai", "DOH": "Asia/Qatar",
    "CAI": "Africa/Cairo", "RAK": "Africa/Casablanca", "CMN": "Africa/Casablanca", "JNB": "Africa/Johannesburg",
    "CPT": "Africa/Johannesburg", "NBO": "Africa/Nairobi",
    # Asia and the Pacific
    "HND": "Asia/Tokyo", "NRT": "Asia/Tokyo", "KIX": "Asia/Tokyo", "ITM": "Asia/Tokyo", "NGO": "Asia/Tokyo",
    "FUK": "Asia/Tokyo", "CTS": "Asia/Tokyo", "OKA": "Asia/Tokyo", "ICN": "Asia/Seoul", "GMP": "Asia/Seoul",
    "PEK": "Asia/Shanghai", "PKX": "Asia/Shanghai", "PVG": "Asia/Shanghai", "SHA": "Asia/Shanghai",
    "CAN": "Asia/Shanghai", "HKG": "Asia/Hong_Kong", "TPE": "Asia/Taipei", "MNL": "Asia/Manila",
    "SIN": "Asia/Singapore", "KUL": "Asia/Kuala_Lumpur", "BKK": "Asia/Bangkok", "DMK": "Asia/Bangkok",
    "HKT": "Asia/Bangkok", "CNX": "Asia/Bangkok", "SGN": "Asia/Ho_Chi_Minh", "HAN": "Asia/Ho_Chi_Minh",
    "DPS": "Asia/Makassar", "CGK": "Asia/Jakarta", "DEL": "Asia/Kolkata", "BOM": "Asia/Kolkata",
    "SYD": "Australia/Sydney", "MEL": "Australia/Melbourne", "BNE": "Australia/Brisbane", "PER": "Australia/Perth",
    "AKL": "Pacific/Auckland", "PPT": "Pacific/Tahiti", "NAN": "Pacific/Fiji",
}


# The owner's home airports: every trip's flights leave from and return to one, so one of these at a
# flight's end says nothing about which trip it is for (bookings._place_agrees).
HOME = frozenset({"JFK", "LGA", "EWR", "HPN", "ISP", "SWF"})


def is_home(code: Optional[str]) -> bool:
    return (code or "").strip().upper() in HOME


def zone_name(code: Optional[str]) -> Optional[str]:
    """The IANA zone of an airport ("JFK" → "America/New_York"); None for one not listed."""
    return ZONES.get((code or "").strip().upper()) or None


def zone(code: Optional[str]) -> Optional[tzinfo]:
    """The airport's zone as a tzinfo; None when it is not listed or the tz database lacks it."""
    name = zone_name(code)
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:                                 # noqa: BLE001 — no tz database: the caller's fallback
        return None
