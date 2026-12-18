from app.domain.normalize import first_names_compatible, norm_phone, parse_ts


def test_mixed_offsets_normalize_to_same_instant():
    a, _ = parse_ts("2026-12-01T10:00:00Z")
    b, _ = parse_ts("2026-12-01T05:00:00-05:00")
    c, _ = parse_ts("2026-12-01T04:00:00-06:00")
    assert a == b == c


def test_offsetless_flagged_and_garbage_rejected():
    dt, assumed = parse_ts("2026-12-01T10:00:00")
    assert assumed and dt.utcoffset().total_seconds() == 0
    assert parse_ts("not-a-date") == (None, False)


def test_nicknames_seen_in_data():
    for a, b in [("Jon", "Jonathan"), ("Alex", "Alejandro"), ("Lupe", "Guadalupe"), ("Bob", "Robert")]:
        assert first_names_compatible(a, b)
    assert not first_names_compatible("Nadine", "Alex")


def test_junk_phones_rejected():
    for p in ["", "N/A", "000-000-0000", "(303) 555-01", "5550100"]:
        assert norm_phone(p) is None
    assert norm_phone("(303) 555-0133") == "3035550133"
