"""Reconcile an operator-owned OIDC connection after administrator bootstrap.

Uses the runtime database role and an explicit existing administrator to select
the bootstrap tenant. It never obtains a user session or accepts a tenant from the file.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import func, select, text

from app.api.v1.dev_auth import DEMO_TENANT_ID
from app.api.v1.endpoints.sso_connections import SsoConnectionIn
from app.auth.sso_provisioning import ASSIGNABLE_ROLES
from app.db.database import AsyncSessionLocal
from app.db.rls import set_rls_context
from app.models.tenant import User
from app.scripts.bootstrap_admin import _ensure_tenant
from app.services.audit import emit_audit

_FIELDS = (
    "provider",
    "issuer",
    "display_name",
    "enabled",
    "group_role_mapping",
    "default_role",
    "allowed_email_domains",
    "jit_provisioning",
    "group_role_mode",
    "login_label",
)


def load_config(path: Path) -> SsoConnectionIn:
    raw = json.loads(path.read_text())
    if not isinstance(raw, dict) or set(raw) - set(_FIELDS):
        raise ValueError("configuration contains unsupported fields")
    body = SsoConnectionIn.model_validate(raw)
    issuer = urlsplit(body.issuer)
    if body.provider != "oidc" or issuer.scheme != "https" or not issuer.hostname or issuer.query or issuer.fragment or issuer.username:
        raise ValueError("an HTTPS OIDC issuer is required")
    if not body.display_name or not body.display_name.strip() or not body.allowed_email_domains.strip():
        raise ValueError("a management name and explicit email domains are required")
    if {body.default_role, *body.group_role_mapping.values()} - ASSIGNABLE_ROLES:
        raise ValueError("SSO cannot grant an administrator or unknown role")
    return body


async def configure(body: SsoConnectionIn, admin_email: str) -> bool:
    desired = {key: getattr(body, key) for key in _FIELDS}
    async with AsyncSessionLocal() as db:
        tenant = await _ensure_tenant(db)
        await set_rls_context(db, tenant.id)
        admin = (
            await db.execute(select(User).where(User.tenant_id == tenant.id, func.lower(User.email) == admin_email.strip().lower()))
        ).scalar_one_or_none()
        if admin is None or not admin.is_active or admin.role not in {"admin", "platform_admin"} or admin.tenant_id == DEMO_TENANT_ID:
            raise ValueError("an active administrator in a non-demo tenant is required")
        tenant_id = admin.tenant_id
        await set_rls_context(db, tenant_id)
        existing = (
            (
                await db.execute(
                    text("""
                        SELECT id, provider, issuer, display_name, enabled,
                               group_role_mapping, default_role, allowed_email_domains,
                               jit_provisioning, group_role_mode, login_label
                        FROM aisoc_sso_connections
                        WHERE tenant_id = :t AND provider = :p AND issuer = :i
                    """),
                    {"t": tenant_id, "p": body.provider, "i": body.issuer},
                )
            )
            .mappings()
            .first()
        )
        if existing is not None and existing["display_name"] != body.display_name:
            raise ValueError("the existing connection is not owned by this configuration")
        changed = [key for key in _FIELDS if existing is None or existing[key] != desired[key]]
        if not changed:
            return False
        connection_id = existing["id"] if existing is not None else uuid.uuid4()
        params = {**desired, "id": connection_id, "t": tenant_id, "group_role_mapping": json.dumps(body.group_role_mapping)}
        if existing is None:
            statement = """
                INSERT INTO aisoc_sso_connections
                    (id, tenant_id, provider, issuer, display_name, enabled,
                     group_role_mapping, default_role, allowed_email_domains,
                     jit_provisioning, group_role_mode, login_label)
                VALUES (:id, :t, :provider, :issuer, :display_name, :enabled,
                        CAST(:group_role_mapping AS jsonb), :default_role,
                        :allowed_email_domains, :jit_provisioning,
                        :group_role_mode, :login_label)
            """
        else:
            statement = """
                UPDATE aisoc_sso_connections
                SET provider = :provider, issuer = :issuer, display_name = :display_name,
                    enabled = :enabled, group_role_mapping = CAST(:group_role_mapping AS jsonb),
                    default_role = :default_role, allowed_email_domains = :allowed_email_domains,
                    jit_provisioning = :jit_provisioning, group_role_mode = :group_role_mode,
                    login_label = :login_label, updated_at = now()
                WHERE id = :id AND tenant_id = :t
            """
        await db.execute(text(statement), params)
        await emit_audit(
            db=db,
            tenant_id=tenant_id,
            action="bootstrap.sso_connection_configured",
            resource="sso_connection",
            resource_id=str(connection_id),
            changes={"provenance": "configure_sso CLI", "provider": body.provider, "changed_fields": changed},
        )
        await db.commit()
        return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--admin-email", required=True)
    args = parser.parse_args()
    try:
        changed = asyncio.run(configure(load_config(args.config), args.admin_email))
    except Exception as exc:  # noqa: BLE001 - database errors may contain connection details
        print(
            f"SSO configuration refused ({type(exc).__name__}); check approved policy, administrator and database availability.",
            file=sys.stderr,
        )
        return 1
    print("SSO connection configured" if changed else "SSO connection already matches approved configuration")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
