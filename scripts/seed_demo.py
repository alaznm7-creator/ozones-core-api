"""Safe demo data seed script for local development and evaluation ONLY.

NEVER run this script in production. Set ENVIRONMENT=development before executing.
Usage:
    python -m scripts.seed_demo
"""

import asyncio
from decimal import Decimal

from sqlalchemy import select

from app.config.settings import get_settings
from app.database.session import AsyncSessionLocal
from app.modules.billing.models import Plan
from app.modules.organizations.schemas import OrganizationCreateRequest
from app.modules.organizations.service import OrganizationService
from app.modules.users.models import User
from app.security.crypto import hash_password


async def seed() -> None:
    settings = get_settings()
    if settings.ENVIRONMENT == "production":
        raise RuntimeError("Refusing to seed demo data when ENVIRONMENT=production.")

    async with AsyncSessionLocal() as session:
        # 1. Seed default commercial plans
        default_plans = [
            ("free", "Starter Free", Decimal("0.000000"), "monthly", 0),
            ("pro_monthly", "Pro Monthly", Decimal("49.000000"), "monthly", 14),
            ("pro_yearly", "Pro Yearly", Decimal("470.000000"), "yearly", 14),
        ]
        for code, name, price, interval, trial in default_plans:
            exists = (await session.execute(select(Plan).where(Plan.code == code))).scalar_one_or_none()
            if exists is None:
                session.add(
                    Plan(
                        code=code,
                        name=name,
                        currency="USD",
                        price_amount=price,
                        billing_interval=interval,
                        trial_days=trial,
                        is_active=True,
                    )
                )
        await session.commit()

        # 2. Seed demo owner user & organization (clearly non-production credentials)
        demo_email = "demo-owner@example.invalid"
        user = (await session.execute(select(User).where(User.email == demo_email))).scalar_one_or_none()
        if user is None:
            user = User(
                email=demo_email,
                password_hash=hash_password("DemoOnly_ChangeMe_12345!"),
                full_name="Demo Owner",
                status="active",
                is_email_verified=True,
                is_superadmin=False,
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)

            await OrganizationService(session).create_organization(
                user,
                OrganizationCreateRequest(name="Demo Workspace", slug="demo-workspace", default_currency="USD"),
            )
            print(f"Seeded demo user ({demo_email}) and organization (demo-workspace).")
        else:
            print("Demo seed data already present.")


if __name__ == "__main__":
    asyncio.run(seed())
