from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from vigilia.domain.governance import (
    InvalidReport,
    ReportPatch,
    ReportStatus,
    SarReport,
    draft_evidence,
    update_report,
)
from vigilia.domain.governance import report_id as make_report_id

NOW = datetime(2026, 12, 31, 23, tzinfo=UTC)
A, B, C = "ALT-000001", "ALT-000002", "ALT-000003"
EVIDENCE = {A: (7, "First"), B: (7, "Second"), C: (8, "Separate customer")}


def test_draft_evidence_preserves_order_and_deduplicates():
    assert draft_evidence([B, A, B], EVIDENCE) == ((B, A), 7, f"{B}: Second\n\n{A}: First")


@pytest.mark.parametrize("ids, message", [
    ([], "existing alert IDs"), ([A, "ALT-000666"], "existing alert IDs"), ([A, C], "same customer"),
])
def test_draft_evidence_requires_existing_alerts_for_one_customer(ids, message):
    with pytest.raises(InvalidReport, match=message):
        draft_evidence(ids, EVIDENCE)


def test_report_id_uses_utc_year_and_grows_past_four_digits():
    local_time = NOW.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert make_report_id(local_time, 7) == "SAR-2026-0007"
    assert make_report_id(local_time, 10023) == "SAR-2026-10023"


def test_report_edit_and_filing_timestamp():
    original = SarReport("SAR-2026-0001", "Original", ReportStatus.DRAFT, (A,), 7, "Evidence", "alice", NOW)
    review = update_report(original, ReportPatch(ReportStatus.IN_REVIEW, "Updated", ""), NOW)
    assert review == replace(original, status=ReportStatus.IN_REVIEW, title="Updated", narrative="")
    filed = update_report(review, ReportPatch(status=ReportStatus.FILED), NOW)
    assert filed == replace(review, status=ReportStatus.FILED, filed_at=NOW)
    assert update_report(filed, ReportPatch(title="Correction"), NOW + timedelta(hours=1)).filed_at == NOW
    assert update_report(filed, ReportPatch(status=ReportStatus.DRAFT), NOW).filed_at is None
