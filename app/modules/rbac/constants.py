"""Canonical RBAC permission catalog and default organization role definitions."""

DEFAULT_PERMISSIONS: list[tuple[str, str, str]] = [
    # (code, description, scope)
    ("org:read", "View organization details", "organization"),
    ("org:update", "Update organization settings", "organization"),
    ("org:delete", "Delete or archive organization", "organization"),
    ("org:transfer_ownership", "Transfer organization ownership", "organization"),
    ("members:read", "List organization members", "organization"),
    ("members:invite", "Invite new members to organization", "organization"),
    ("members:remove", "Remove members from organization", "organization"),
    ("teams:read", "List and view teams", "organization"),
    ("teams:manage", "Create, update, delete teams and manage team members", "organization"),
    ("roles:read", "View roles and permissions", "organization"),
    ("roles:manage", "Create, update, delete custom roles and assign roles", "organization"),
    ("audit:read", "Read organization audit logs", "organization"),
    ("billing:read", "View plans, subscriptions, and invoices", "organization"),
    ("billing:manage", "Manage subscriptions and payments", "organization"),
    ("ledger:read", "View ledger accounts and journal entries", "organization"),
    ("ledger:write", "Post ledger journal entries", "organization"),
    ("files:read", "Download and list organization files", "organization"),
    ("files:write", "Upload and delete organization files", "organization"),
    ("api_keys:read", "List organization API keys", "organization"),
    ("api_keys:manage", "Create and revoke organization API keys", "organization"),
    ("webhooks:read", "View webhook endpoints and deliveries", "organization"),
    ("webhooks:manage", "Create, update, and delete webhook endpoints", "organization"),
    ("admin:manage", "Platform-level superadmin access", "system"),
]

DEFAULT_ROLE_PERMISSIONS: dict[str, list[str]] = {
    "owner": [
        "org:read", "org:update", "org:delete", "org:transfer_ownership",
        "members:read", "members:invite", "members:remove",
        "teams:read", "teams:manage",
        "roles:read", "roles:manage",
        "audit:read", "billing:read", "billing:manage",
        "ledger:read", "ledger:write",
        "files:read", "files:write",
        "api_keys:read", "api_keys:manage",
        "webhooks:read", "webhooks:manage",
    ],
    "admin": [
        "org:read", "org:update",
        "members:read", "members:invite", "members:remove",
        "teams:read", "teams:manage",
        "roles:read", "roles:manage",
        "audit:read", "billing:read",
        "ledger:read",
        "files:read", "files:write",
        "api_keys:read", "api_keys:manage",
        "webhooks:read", "webhooks:manage",
    ],
    "member": [
        "org:read",
        "members:read",
        "teams:read",
        "files:read", "files:write",
    ],
}
