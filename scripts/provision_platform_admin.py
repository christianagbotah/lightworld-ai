"""Explicit platform-administrator provisioning (P0-A correction).

This is the ONLY bootstrap path for the very first platform administrator.
It performs direct database access and is meant to be run by authorized
Lightworld personnel with database credentials - never by the public API.

Usage:
    python scripts/provision_platform_admin.py --email ops@lightworld.local \
        [--grant | --revoke] [--database-url URL]

Behaviour:
  * --grant (default): if the user exists, their role is set to
    'platform_admin' and an audit event is recorded. If the user does not
    exist, a platform user record is created inside the dedicated internal
    platform tenant (first provisioning bootstraps that tenant).
  * --revoke: the target role returns to 'member'.
  * Every action appends an immutable audit event (action
    platform_admin.provisioned) with actor, target and grant/revoke detail.

Public registration can NEVER produce a platform admin; the API provisioning
endpoint additionally requires an existing platform admin, so this script is
the audited bootstrap root of trust.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import uuid
from datetime import UTC, datetime

sys.path.insert(0, "src")

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lightworld_ai.models import AuditEventModel, TenantModel, UserModel
from lightworld_ai.roles import ROLE_MEMBER, ROLE_PLATFORM_ADMIN
from lightworld_ai.security import hash_password

PLATFORM_TENANT_NAME = "Lightworld Platform Operations"


async def provision(email: str, database_url: str, grant: bool) -> None:
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:  # type: AsyncSession
        result = await session.execute(select(UserModel).where(UserModel.email == email))
        user = result.scalar_one_or_none()

        if user is None:
            if not grant:
                print(f"nothing to revoke: no user with email {email}")
                await engine.dispose()
                return
            # Bootstrap: create the internal platform tenant and the platform user.
            tenant = TenantModel(
                id=str(uuid.uuid4()), name=PLATFORM_TENANT_NAME
            )
            session.add(tenant)
            await session.flush()
            print("Enter a password for the new platform administrator:")
            password = getpass.getpass() or "ChangeMe-Immediately-123"
            user = UserModel(
                id=str(uuid.uuid4()),
                tenant_id=tenant.id,
                email=email,
                password_hash=hash_password(password),
                display_name="Lightworld Platform Administrator",
                role=ROLE_PLATFORM_ADMIN,
            )
            session.add(user)
        else:
            user.role = ROLE_PLATFORM_ADMIN if grant else ROLE_MEMBER
            session.add(user)

        session.add(
            AuditEventModel(
                tenant_id=user.tenant_id,
                actor="scripts/provision_platform_admin.py",
                action="platform_admin.provisioned",
                detail={
                    "target_user": user.email,
                    "target_user_id": user.id,
                    "granted": bool(grant),
                    "new_role": user.role,
                    "provisioned_at": datetime.now(UTC).isoformat(),
                },
            )
        )
        await session.commit()
        print(f"OK: {email} role set to {user.role} (audit event recorded).")
    await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision a platform administrator.")
    parser.add_argument("--email", required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--grant", action="store_true", default=True)
    group.add_argument("--revoke", action="store_false", dest="grant")
    parser.add_argument(
        "--database-url",
        default=None,
        help="Async SQLAlchemy URL; defaults to LIGHTWORLD_DATABASE_URL then a local dev file.",
    )
    args = parser.parse_args()

    database_url = args.database_url
    if database_url is None:
        import os

        database_url = os.environ.get(
            "LIGHTWORLD_DATABASE_URL", "sqlite+aiosqlite:///./lightworld_dev.db"
        )
    asyncio.run(provision(args.email, database_url, args.grant))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
