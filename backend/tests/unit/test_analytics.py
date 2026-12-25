from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.security import AuthError, AuthSettings, decode, issue
from app.repositories.analytics import EventScope
from app.schemas.analytics import PeriodQuery, fixed
from app.services.analytics import ReportScope, buckets, reporting_dates
from app.services.catalogue_access import CatalogueError


def test_default_reporting_period_and_maximum_weekly_buckets() -> None:
    today = date(2024, 1, 1)
    assert reporting_dates(PeriodQuery(), today, 92) == (date(2023, 12, 2), today)
    start, end = date(2023, 1, 1), date(2024, 1, 2)
    report = ReportScope(
        EventScope(uuid4(), uuid4(), False, "UTC", start, end, datetime(2024, 1, 1, tzinfo=UTC)),
        today,
    )
    weeks = buckets(report, "week")
    assert len(weeks) == 54
    assert weeks[0][0] == date(2022, 12, 26)
    assert weeks[0][1].start_date == start and weeks[0][1].is_partial
    assert weeks[-1][0] == today
    assert weeks[-1][1].end_date == end and weeks[-1][1].is_partial
    assert all(key.isoweekday() == 1 for key, _ in weeks)
    with pytest.raises(CatalogueError):
        reporting_dates(
            PeriodQuery.model_validate({"start_date": "2023-01-01", "end_date": "2024-01-02"}),
            today,
            92,
        )


@pytest.mark.parametrize(
    ("source", "display"),
    [
        ("0.7812499999", "0.7812"),
        ("0.7812500000", "0.7813"),
        ("-0.7812500000", "-0.7813"),
        ("99999999999999999999999999999.99995", "100000000000000000000000000000.0000"),
    ],
)
def test_fixed_precision_uses_half_up(source: str, display: str) -> None:
    assert fixed(Decimal(source), 4) == display


def test_token_reference_instant_is_optional_and_enforces_both_bounds() -> None:
    cfg = AuthSettings()
    user, session = uuid4(), uuid4()
    issued = datetime(2025, 1, 1, tzinfo=UTC)
    token, ttl = issue(cfg, user, session, issued, issued + timedelta(seconds=60))
    expires = issued + timedelta(seconds=ttl)
    assert decode(cfg, token, reference_at=issued) == (user, session)
    assert decode(cfg, token, reference_at=expires - timedelta(microseconds=1)) == (user, session)
    for instant in (issued - timedelta(seconds=1), expires):
        with pytest.raises(AuthError):
            decode(cfg, token, reference_at=instant)
    with pytest.raises(AuthError):
        decode(cfg, token)
