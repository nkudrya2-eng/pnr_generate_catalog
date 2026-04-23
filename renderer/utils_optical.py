# renderer/utils_optical.py

OPTICAL_KEYWORDS = [
    "оптик",
    "дот",
    "дтп",
    "окс",
    "окц",
    "ок-г",
    "g.65",
    "sm",
    "single",
    "fiber",
    "ftth",
]

def is_optical(row: dict) -> bool:
    ct = (row.get("cable_type") or "").lower()
    cm = (row.get("cable_mark") or "").lower()
    rat = (row.get("rationale") or "").lower()

    text = " ".join([ct, cm, rat]).lower()

    OPTICAL_KEYWORDS = [
        "оптик", "оптичес", "оптовол", "волокон",
        "дот", "дотс", "окн", "оксн", "ок-с", "ок-",
        "g.65", "g.652", "g.657","дтп",
        "fiber", "см", "ftth"
    ]

    return any(kw in text for kw in OPTICAL_KEYWORDS)
