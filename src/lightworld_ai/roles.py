"""Role hierarchy and authorization boundaries (P0-A security corrections).

Three strictly separated privilege tiers:

  * ``member``         - an ordinary user of one tenant. No administration of
                          anything; can use chat and read the source registry.
  * ``owner`` / ``admin``
                       - tenant-scope administrators. They administer their OWN
                          tenant's records (its users, its audit trail) and can
                          never reach global records: knowledge-source approval,
                          research management and the global audit trail are not
                          visible to them.
  * ``platform_admin`` - Lightworld platform personnel. The only role with
                          authority over global records. It can NEVER be
                          obtained through public registration or the public
                          API; it is provisioned exclusively through the
                          explicit provisioning path (scripts/provision_platform_admin.py
                          or an existing platform admin via the provisioning
                          endpoint) and every grant is audit-logged.

The constants here are the single source of truth; routes import the
dependency guards from ``lightworld_ai.api.deps`` which use these sets.
"""

# Ordinary users.
ROLE_MEMBER = "member"

# Tenant-scope administrators: full authority over their own tenant records
# only. Registration creates exactly one tenant owner per tenant.
ROLE_OWNER = "owner"
ROLE_TENANT_ADMIN = "admin"

# Platform personnel: authority over global records.
ROLE_PLATFORM_ADMIN = "platform_admin"

TENANT_ADMIN_ROLES = frozenset({ROLE_OWNER, ROLE_TENANT_ADMIN})
PLATFORM_ROLES = frozenset({ROLE_PLATFORM_ADMIN})

ALL_ROLES = TENANT_ADMIN_ROLES | PLATFORM_ROLES | {ROLE_MEMBER}


def is_platform_admin(role: str) -> bool:
    """True only for the platform_admin role."""
    return role in PLATFORM_ROLES


def is_tenant_admin(role: str) -> bool:
    """True for tenant-scope administrators (owner/admin of a tenant)."""
    return role in TENANT_ADMIN_ROLES


def assert_assignable_role(role: str) -> None:
    """Fail-closed validation for any role assignment made by the system.

    ``platform_admin`` is intentionally NOT assignable through any public
    request path; only the provisioning script/endpoint may set it, so this
    raises for it. Every other role must match the known constants.
    """
    if role == ROLE_PLATFORM_ADMIN:
        raise ValueError(
            "platform_admin cannot be assigned through request paths; use the "
            "explicit provisioning path (scripts/provision_platform_admin.py or "
            "an authenticated platform-admin provisioning request)"
        )
    if role not in ALL_ROLES:
        raise ValueError(f"unknown role: {role}")
