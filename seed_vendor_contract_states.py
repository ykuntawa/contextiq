"""Seed the Vendor Contract state flow as data (StateDefinition + TransitionRule)."""
import asyncio

from sqlalchemy import select

from app.db import async_session_factory
from app.models import Application, StateDefinition, TransitionRule

STATES = [
    ("Draft", False),
    ("Legal Review", False),
    ("CFO Approval", False),
    ("Active", False),
    ("Expiring", False),
    ("Terminated", True),
]

TRANSITIONS = [
    # (from_state, to_state, condition_expr, requires_approval, approver_role)
    ("Draft", "Legal Review", None, False, None),
    ("Legal Review", "CFO Approval", "contract_value > 50000", True, "Legal"),
    ("Legal Review", "Active", "contract_value <= 50000", True, "Legal"),
    ("CFO Approval", "Active", None, True, "CFO"),
    ("Active", "Expiring", None, False, None),
    ("Expiring", "Terminated", None, False, None),
]


async def seed_vendor_contract_states():
    """Populate StateDefinition/TransitionRule for every 'Vendor Contract' Application."""

    async with async_session_factory() as session:
        applications = (
            await session.execute(select(Application).where(Application.name == "Vendor Contract"))
        ).scalars().all()

        if not applications:
            print("No 'Vendor Contract' Application found — nothing to seed.")
            return

        for application in applications:
            existing_states = (
                await session.execute(
                    select(StateDefinition).where(StateDefinition.application_id == application.id)
                )
            ).scalars().all()

            if existing_states:
                print(
                    f"✅ States already seeded for Application {application.id} "
                    f"(tenant_id={application.tenant_id}). Found {len(existing_states)}."
                )
                continue

            session.add_all(
                [
                    StateDefinition(
                        tenant_id=application.tenant_id,
                        application_id=application.id,
                        name=name,
                        is_terminal=is_terminal,
                    )
                    for name, is_terminal in STATES
                ]
            )
            session.add_all(
                [
                    TransitionRule(
                        tenant_id=application.tenant_id,
                        application_id=application.id,
                        from_state=from_state,
                        to_state=to_state,
                        condition_expr=condition_expr,
                        requires_approval=requires_approval,
                        approver_role=approver_role,
                    )
                    for from_state, to_state, condition_expr, requires_approval, approver_role in TRANSITIONS
                ]
            )
            await session.commit()

            print(
                f"✅ Seeded {len(STATES)} states and {len(TRANSITIONS)} transitions for "
                f"Application {application.id} (tenant_id={application.tenant_id})"
            )


if __name__ == "__main__":
    asyncio.run(seed_vendor_contract_states())
