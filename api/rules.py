"""The same rule as the app (logic.js), so the API suggests the same level as the phone.

A test in tests/test_api.py reads logic.js and fails if the two CDC tables drift apart.
"""

AGE_BANDS = ("60-64", "65-69", "70-74", "75-79", "80-84", "85-89", "90-94")

# CDC STEADI 30-second chair stand: a count below this is "below average" for the age band and sex.
CHAIR_STAND_BELOW_AVERAGE = {
    "60-64": {"M": 14, "F": 12},
    "65-69": {"M": 12, "F": 11},
    "70-74": {"M": 12, "F": 10},
    "75-79": {"M": 11, "F": 10},
    "80-84": {"M": 10, "F": 9},
    "85-89": {"M": 8, "F": 8},
    "90-94": {"M": 7, "F": 4},
}

# Otago sit-to-stand levels A to D, worded as the app shows them.
LEVELS = {
    1: "Stand up using both hands, 5 times in a row",
    2: "Stand up using one hand, 5 times in a row",
    3: "Stand up without your hands, 10 times in a row",
    4: "Stand up without your hands, 2 sets of 10",
}

# LOINC codes for exports (FHIR Observation.code).
LOINC_SIT_TO_STAND_30S = ("66247-8", "Sit to stand frequency in 30 seconds")
LOINC_SIT_TO_STAND_30S_ARMS = ("93125-3", "Modified 30 seconds Sit to stand --with use of upper extremities")


def reference(age_band: str, sex: str) -> int | None:
    row = CHAIR_STAND_BELOW_AVERAGE.get(age_band)
    return row.get(sex) if row else None


def suggested_level(stands: int, reliable: bool, age_band: str, sex: str, arms_used: bool = False) -> int | None:
    """None when tracking was poor. A confirmed use of the arms scores 0, as on the CDC form."""
    if not reliable:
        return None
    score = 0 if arms_used else stands
    if score == 0:
        return 1
    ref = reference(age_band, sex)
    if ref is not None and score < ref:
        return 2
    return 3
