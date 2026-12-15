from datetime import UTC, datetime, timedelta

from vigilia.domain.alerts import Alert, Finding, Status, Typology
from vigilia.domain.investigators import InvestigatorSummary, plan_auto_assign

T0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)


def make_alert(number: int, score: int, status: Status = Status.NEW, assignee: str | None = None, offset_min: int = 0) -> Alert:
    return Alert(
        id=f"ALT-{number:06d}",
        finding=Finding(
            rule="large_cash",
            rule_name="Large cash",
            typology=Typology.LARGE_CASH,
            customer_id=number,
            score=score,
            amount_cents=1_000_000,
            transaction_ids=(number,),
            detected_at=T0 + timedelta(minutes=offset_min),
            narrative="Cash activity.",
        ),
        customer_name=f"Individual {number}",
        customer_type="Individual",
        status=status,
        assignee=assignee,
    )


def make_inv(user_id: int, username: str, open_alerts: int) -> InvestigatorSummary:
    return InvestigatorSummary(
        user_id=user_id,
        username=username,
        display_name=username.title(),
        roles=("analyst",),
        open_alerts=open_alerts,
        breached_slas=0,
        closed_alerts=0,
    )


def test_plan_assigns_highest_score_first_to_fewest_open_alerts():
    alerts = [
        make_alert(1, 60),
        make_alert(2, 95),
        make_alert(3, 80),
        make_alert(4, 99, status=Status.CLOSED),
        make_alert(5, 98, assignee="amina"),
    ]
    investigators = [make_inv(1, "amina", 2), make_inv(2, "ben", 0)]
    plan = plan_auto_assign(alerts, investigators, limit=3)
    assert [(a.id, user) for a, user in plan] == [
        ("ALT-000002", "ben"),
        ("ALT-000003", "ben"),
        ("ALT-000001", "amina"),
    ]


def test_plan_respects_limit_and_ties_on_username():
    alerts = [make_alert(1, 70, offset_min=1), make_alert(2, 70, offset_min=2), make_alert(3, 85)]
    investigators = [make_inv(1, "zoe", 1), make_inv(2, "alex", 1)]
    plan = plan_auto_assign(alerts, investigators, limit=2)
    assert [(a.id, user) for a, user in plan] == [
        ("ALT-000003", "alex"),
        ("ALT-000002", "zoe"),
    ]


def test_plan_empty_when_limit_zero_or_no_investigators():
    alerts = [make_alert(1, 90)]
    assert plan_auto_assign(alerts, [], limit=5) == []
    assert plan_auto_assign(alerts, [make_inv(1, "amina", 0)], limit=0) == []
