"""Pure normalization helpers. No I/O."""
import re
from datetime import date, datetime, timezone

# canonical first name -> nickname variants (lowercase, letters only).
_NICK_GROUPS = {
    "robert": {"bob", "rob", "bobby", "robbie"},
    "william": {"bill", "will", "billy", "liam"},
    "elizabeth": {"liz", "beth", "betty", "eliza", "lizzie"},
    "james": {"jim", "jimmy"},
    "michael": {"mike", "mick", "mikey"},
    "margaret": {"peggy", "maggie", "meg", "marge"},
    "katherine": {"kate", "katie", "kathy", "kat"},
    "richard": {"dick", "rick", "rich"},
    "thomas": {"tom", "tommy"},
    "jennifer": {"jen", "jenny"},
    "christopher": {"chris"},
    "susan": {"sue", "susie"},
    "edward": {"ed", "eddie", "ted"},
    "jonathan": {"jon", "johnny"},
    "john": {"jon", "jack", "johnny"},
    "alejandro": {"alex", "ale"},
    "alejandra": {"alex", "ale"},
    "alexander": {"alex", "xander"},
    "guadalupe": {"lupe", "lupita"},
    "francisco": {"frank", "paco", "pancho", "cisco"},
    "patricia": {"pat", "patty", "trish"},
    "dolores": {"lola"},
    "raymond": {"ray"},
    "stanley": {"stan"},
    "walter": {"walt", "wally"},
    "harold": {"harry", "hal"},
    "rosa": {"rosie"},
    "lucia": {"lucy"},
}

_FORMS: dict[str, set[str]] = {}
for canon, nicks in _NICK_GROUPS.items():
    _FORMS.setdefault(canon, {canon}).add(canon)
    for n in nicks:
        _FORMS.setdefault(n, {n}).add(canon)


def parse_ts(value):
    """Parse ISO-8601 to aware UTC. Returns (datetime|None, assumed_utc: bool).

    Offset-less values are assumed UTC and flagged via assumed_utc=True.
    Unparseable values return (None, False) so the caller can quarantine.
    """
    if value is None or str(value).strip() == "":
        return None, False
    s = str(value).strip()
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None, False
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc), True
    return dt.astimezone(timezone.utc), False


def parse_date(value):
    if value is None or str(value).strip() == "":
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def norm_name(value) -> str:
    """Lowercase, letters only (hyphens/spaces/apostrophes removed)."""
    return re.sub(r"[^a-z]", "", str(value or "").lower())


def first_name_forms(value) -> set[str]:
    n = norm_name(value)
    return _FORMS.get(n, {n}) if n else set()


def first_names_compatible(a, b) -> bool:
    fa, fb = first_name_forms(a), first_name_forms(b)
    return bool(fa and fb and fa & fb)


def norm_phone(value) -> str | None:
    """10-digit NANP or None. Placeholders like 000-000-0000 are None."""
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10 or len(set(digits)) == 1 or digits[0] in "01":
        return None
    return digits
