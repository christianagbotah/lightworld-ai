"""DIRECTIVE 011 Task 1: GENUINE PostgreSQL concurrency regressions.

Every concurrency safeguard is exercised against real PostgreSQL (the
same embedded-server resolution as the other integration suites), where
row locks, unique constraints and the exclusion constraint actually
fire:

  * concurrent settlement of ONE invoice through the SAME bound intent:
    exactly one ``mark_paid`` commits, the losers are refused honestly;
  * concurrent generation of overlapping subscription-period invoices:
    exactly one invoice survives (service check or the btree_gist
    exclusion constraint refuses the rest - no double-billing);
  * the exclusion constraint itself is present in the migrated schema;
  * concurrent redemptions of the SAME invite at cap 1: exactly one
    participant (row-lock serialization on the invite);
  * concurrent redemptions of DIFFERENT invites by the SAME user: the
    unique constraint on ``beta_participations.user_id`` elects exactly
    one redemption and the loser is refused (never enrolled twice).
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

pytestmark = pytest.mark.integration

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, _REPO_ROOT)
sys.path.insert(0, os.path.join(_REPO_ROOT, "src"))


def _resolve_dsn() -> str:
    explicit = os.environ.get("LIGHTWORLD_TEST_POSTGRES_DSN")
    if explicit:
        return explicit
    try:
        import pgserver
    except ImportError:
        pytest.skip(
            "no PostgreSQL available: set LIGHTWORLD_TEST_POSTGRES_DSN "
            "or install pgserver for an embedded PostgreSQL server"
        )
    server = pgserver.get_server("/tmp/lwa_pg_d011")
    uri = server.get_uri()
    return uri.replace("postgresql://", "postgresql+psycopg://", 1)


@pytest.fixture(scope="module")
def d011_dsn() -> str:
    from alembic import command
    from alembic.config import Config

    dsn = _resolve_dsn()
    cfg = Config(os.path.join(_REPO_ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(_REPO_ROOT, "alembic"))
    os.environ["LIGHTWORLD_DATABASE_URL"] = dsn
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    return dsn


@pytest.fixture(scope="module")
async def d011_engine(d011_dsn: str):
    engine = create_async_engine(d011_dsn, pool_pre_ping=True)
    yield engine
    await engine.dispose()


@pytest.fixture
async def tenant_id(d011_engine):  # type: ignore[no-untyped-def]
    """One tenant + user per test (unique emails keep reruns clean)."""
    from lightworld_ai.models import TenantModel, UserModel

    factory = async_sessionmaker(d011_engine, expire_on_commit=False)
    tid = str(uuid.uuid4())
    async with factory() as session:
        session.add(TenantModel(id=tid, name=f"d011-tenant-{tid[:8]}"))
        session.add(
            UserModel(
                id=str(uuid.uuid4()),
                tenant_id=tid,
                email=f"d011-{uuid.uuid4().hex[:10]}@example.com",
                password_hash="not-a-real-hash",
                display_name="D011 Concurrency",
                role="member",
            )
        )
        await session.commit()
    return tid


def _period_backstop_available(dsn: str) -> bool:
    """True when btree_gist (and the exclusion constraint) is present.

    Some PostgreSQL builds (embedded pgserver wheels) ship without the
    contrib btree_gist extension; the migration then degrades EXPLICITLY
    and the SQL overlap backstop is absent (the service-layer guard and
    the exact-duplicate unique index remain). Tests that specifically
    exercise the SQL backstop skip with this reason rather than faking.
    """
    import psycopg

    raw = dsn.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(raw) as conn:
        ext = conn.execute(
            "SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'"
        ).fetchone()
        con = conn.execute(
            "SELECT 1 FROM pg_constraint "
            "WHERE conname = 'excl_invoices_tenant_live_period'"
        ).fetchone()
    return bool(ext and con)


# ---------------------------------------------- invoice settlement races
class TestConcurrentSettlement:
    async def test_one_intent_settles_one_invoice_exactly_once(
        self, d011_engine, tenant_id: str  # type: ignore[no-untyped-def]
    ) -> None:
        """N concurrent mark_paid calls: exactly one commits."""
        from lightworld_ai.billing import invoices
        from lightworld_ai.billing.invoices import InvoiceError
        from lightworld_ai.models import InvoiceModel, PaymentTransactionModel

        factory = async_sessionmaker(d011_engine, expire_on_commit=False)
        start = datetime.now(UTC).replace(microsecond=0)
        async with factory() as prep:
            invoice = await invoices.generate_invoice(
                prep,
                tenant_id=tenant_id,
                period_start=start - timedelta(hours=2),
                period_end=start + timedelta(hours=1),
                plan_code="business",
                tax_rate_bps=0,
                tax_label="",
                actor="pg-concurrency@example.com",
            )
            invoice_id = invoice.id
            issued = await invoices.transition_invoice(
                prep,
                invoice_id=invoice_id,
                to_status=invoices.STATUS_ISSUED,
                actor="pg-concurrency@example.com",
            )
            assert issued.status == invoices.STATUS_ISSUED
            txn = PaymentTransactionModel(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                plan_code=f"invoice:{invoice.invoice_number}",
                provider="offline-sandbox",
                reference=f"sbx-{uuid.uuid4().hex[:16]}",
                amount_ghs=invoice.total_ghs,
                currency=invoice.currency,
                status="confirmed",
                settlement_verified=True,
                settlement_channel="sandbox-ledger",
                settlement_evidence={"verified": True},
                status_history=[{"from": "pending", "to": "confirmed"}],
                bound_invoice_id=invoice_id,
            )
            prep.add(txn)
            await prep.commit()
            intent_id = txn.id

        async def attempt() -> str:
            factory = async_sessionmaker(d011_engine, expire_on_commit=False)
            async with factory() as session:
                paid = await invoices.mark_paid(
                    session,
                    invoice_id=invoice_id,
                    payment_transaction_id=intent_id,
                    actor="pg-concurrency@example.com",
                )
                return paid.id

        outcomes = await asyncio.gather(
            attempt(), attempt(), attempt(), return_exceptions=True
        )
        successes = [o for o in outcomes if not isinstance(o, BaseException)]
        refusals = [o for o in outcomes if isinstance(o, InvoiceError)]
        others = [
            o
            for o in outcomes
            if isinstance(o, BaseException) and not isinstance(o, InvoiceError)
        ]
        assert len(successes) == 1, f"expected one settlement, got {successes}"
        assert len(refusals) == 2, f"expected honest refusals, got {refusals}"
        assert not others, f"unexpected failure classes: {others}"

        async with factory() as verify:
            row = await verify.get(InvoiceModel, invoice_id)
            assert row.status == "paid"
            assert row.payment_transaction_id == intent_id


# ----------------------------------------- duplicate subscription periods
class TestConcurrentInvoiceGeneration:
    async def test_overlapping_period_generation_elects_one_invoice(
        self, d011_engine, d011_dsn: str, tenant_id: str  # type: ignore[no-untyped-def]
    ) -> None:
        """N concurrent generates of OVERLAPPING periods: exactly one wins.

        The periods overlap WITHOUT being identical, so the btree_gist
        EXCLUSION constraint (not the exact-duplicate unique index) is
        the SQL backstop that elects the single invoice. On PostgreSQL
        builds without contrib/btree_gist this specific backstop cannot
        exist; the test then skips HONESTLY (the service-layer guard is
        exercised by the unit suite, not silently assumed here).
        """
        if not _period_backstop_available(d011_dsn):
            pytest.skip(
                "btree_gist unavailable on this PostgreSQL build: the "
                "non-identical-overlap SQL backstop is disabled (see "
                "migration 0020's explicit NOTICE)"
            )
        from lightworld_ai.billing import invoices
        from lightworld_ai.billing.invoices import InvoiceError

        start = datetime.now(UTC).replace(microsecond=0)

        async def generate(offset_hours: int) -> object:
            factory = async_sessionmaker(d011_engine, expire_on_commit=False)
            async with factory() as session:
                return await invoices.generate_invoice(
                    session,
                    tenant_id=tenant_id,
                    period_start=start + timedelta(hours=offset_hours),
                    period_end=start + timedelta(hours=offset_hours + 3),
                    plan_code="business",
                    tax_rate_bps=0,
                    tax_label="",
                    actor="pg-periods@example.com",
                )

        outcomes = await asyncio.gather(
            generate(0), generate(1), generate(2), return_exceptions=True
        )
        successes = [o for o in outcomes if not isinstance(o, BaseException)]
        refusals = [o for o in outcomes if isinstance(o, InvoiceError)]
        others = [
            o
            for o in outcomes
            if isinstance(o, BaseException) and not isinstance(o, InvoiceError)
        ]
        assert len(successes) == 1, f"exactly one invoice must survive: {successes}"
        assert len(refusals) == 2, f"the losers must be refused honestly: {refusals}"
        assert not others, f"unexpected failure classes: {others}"

    async def test_exclusion_constraint_is_present_in_the_schema(
        self, d011_dsn: str  # type: ignore[no-untyped-def]
    ) -> None:
        """The migrated PostgreSQL schema carries the period guard."""
        import psycopg

        if not _period_backstop_available(d011_dsn):
            pytest.skip(
                "btree_gist unavailable on this PostgreSQL build: the "
                "exclusion constraint is explicitly degraded (migration "
                "0020 NOTICE); provision contrib/btree_gist and re-run"
            )
        raw = d011_dsn.replace("postgresql+psycopg://", "postgresql://", 1)
        with psycopg.connect(raw) as conn:
            row = conn.execute(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'excl_invoices_tenant_live_period'"
            ).fetchone()
        assert row is not None, "the duplicate-period exclusion constraint is missing"
        assert "&&" in str(row[0])


# ---------------------------------------------------- beta redemption races
class TestConcurrentBetaRedemptions:
    async def test_same_code_at_cap_one_elects_one_participant(
        self, d011_engine, tenant_id: str  # type: ignore[no-untyped-def]
    ) -> None:
        """N concurrent redemptions of one cap-1 invite: exactly one wins."""
        from lightworld_ai.billing import beta_program
        from lightworld_ai.models import (
            TenantModel,
            UserModel,
        )

        factory = async_sessionmaker(d011_engine, expire_on_commit=False)
        async with factory() as prep:
            invite = await beta_program.create_invite(
                prep,
                cohort="pg-d011-cap",
                max_redemptions=1,
                created_by="pg-admin@example.com",
            )
            invite_code = invite.code
            # one extra user per contender (each needs a tenant too)
            user_ids: list[tuple[str, str]] = []
            for index in range(3):
                uid = str(uuid.uuid4())
                tid = str(uuid.uuid4())
                prep.add(TenantModel(id=tid, name=f"d011-race-{index}"))
                prep.add(
                    UserModel(
                        id=uid,
                        tenant_id=tid,
                        email=f"d011-redemption-{uuid.uuid4().hex[:10]}@example.com",
                        password_hash="not-a-real-hash",
                        display_name=f"Contender {index}",
                        role="member",
                    )
                )
                user_ids.append((uid, tid))
            await prep.commit()

        async def redeem(user: tuple[str, str]) -> object:
            factory = async_sessionmaker(d011_engine, expire_on_commit=False)
            async with factory() as session:
                return await beta_program.redeem_invite(
                    session,
                    user_id=user[0],
                    tenant_id=user[1],
                    actor_email="contender@example.com",
                    code=invite_code,
                    accept_terms_version=beta_program.BETA_TERMS_VERSION,
                )

        outcomes = await asyncio.gather(
            redeem(user_ids[0]),
            redeem(user_ids[1]),
            redeem(user_ids[2]),
            return_exceptions=True,
        )
        successes = [o for o in outcomes if not isinstance(o, BaseException)]
        refusals = [
            o
            for o in outcomes
            if isinstance(o, beta_program.BetaProgramError)
        ]
        others = [
            o
            for o in outcomes
            if isinstance(o, BaseException)
            and not isinstance(o, beta_program.BetaProgramError)
        ]
        assert len(successes) == 1, f"cap 1 elects exactly one: {successes}"
        assert len(refusals) == 2, f"honest refusals expected: {refusals}"
        assert not others, f"unexpected failure classes: {others}"

    async def test_multiple_invitations_same_user_elects_one_redemption(
        self, d011_engine, tenant_id: str  # type: ignore[no-untyped-def]
    ) -> None:
        """Two invites, one user, concurrently: exactly one participation."""
        from lightworld_ai.billing import beta_program
        from lightworld_ai.models import (
            BetaParticipationModel,
            TenantModel,
            UserModel,
        )

        factory = async_sessionmaker(d011_engine, expire_on_commit=False)
        async with factory() as prep:
            invite_a = await beta_program.create_invite(
                prep,
                cohort="pg-d011-multi-a",
                max_redemptions=5,
                created_by="pg-admin@example.com",
            )
            invite_b = await beta_program.create_invite(
                prep,
                cohort="pg-d011-multi-b",
                max_redemptions=5,
                created_by="pg-admin@example.com",
            )
            uid = str(uuid.uuid4())
            tid = str(uuid.uuid4())
            prep.add(TenantModel(id=tid, name="d011-one-user"))
            prep.add(
                UserModel(
                    id=uid,
                    tenant_id=tid,
                    email=f"d011-solo-{uuid.uuid4().hex[:10]}@example.com",
                    password_hash="not-a-real-hash",
                    display_name="One User Two Codes",
                    role="member",
                )
            )
            await prep.commit()

        async def redeem(code: str) -> object:
            factory = async_sessionmaker(d011_engine, expire_on_commit=False)
            async with factory() as session:
                return await beta_program.redeem_invite(
                    session,
                    user_id=uid,
                    tenant_id=tid,
                    actor_email="solo@example.com",
                    code=code,
                    accept_terms_version=beta_program.BETA_TERMS_VERSION,
                )

        outcomes = await asyncio.gather(
            redeem(invite_a.code), redeem(invite_b.code), return_exceptions=True
        )
        successes = [o for o in outcomes if not isinstance(o, BaseException)]
        refusals = [
            o for o in outcomes if isinstance(o, beta_program.BetaProgramError)
        ]
        others = [
            o
            for o in outcomes
            if isinstance(o, BaseException)
            and not isinstance(o, beta_program.BetaProgramError)
        ]
        assert len(successes) == 1, f"one user, one participation: {successes}"
        assert len(refusals) == 1, f"the loser is refused honestly: {refusals}"
        assert not others, f"unexpected failure classes: {others}"

        async with factory() as verify:
            count = len(
                (
                    await verify.execute(
                        select(BetaParticipationModel).where(
                            BetaParticipationModel.user_id == uid
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert count == 1
