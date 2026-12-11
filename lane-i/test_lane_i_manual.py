from check_manual import check


def test_landing_manual_integrity():
    assert check() == []
