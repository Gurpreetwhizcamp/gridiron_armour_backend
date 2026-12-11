"""The ONE place where permissions and default role access are defined.

To add a permission:
  1. Add it to PERMISSIONS below.
  2. Run: python -m app.seed
  3. Protect a route with: Depends(require_permission("your.code"))
  4. Give it to roles using PUT /roles/{id}/permissions
"""

SUPERADMIN = "superadmin"  # always has every permission, no DB rows needed
DEFAULT_ROLE = "user"      # role given on public registration

PERMISSIONS = {
    "user.view": "View users",
    "user.create": "Create users",
    "user.update": "Update users and change their role",
    "user.delete": "Delete users",
    "role.view": "View roles and permissions",
    "role.create": "Create roles",
    "role.update": "Edit roles and their permissions",
    "role.delete": "Delete roles",
    "team.view": "View teams",
    "team.manage": "Create and edit teams",
    "roster.view": "View team roster",
    "roster.manage": "Add and remove roster members",
    "design.view": "View uniform designs",
    "design.manage": "Create and edit uniform designs",
    "order.view": "View orders",
    "order.create": "Place orders",
}

ROLE_DESCRIPTIONS = {
    SUPERADMIN: "Full access",
    "organizer": "Manages teams and users",
    "coach": "Manages roster, designs and orders",
    "roster": "Player on a team roster",
    DEFAULT_ROLE: "Normal registered user",
}

# Applied only when a role is first created, so your later changes are kept.
DEFAULT_ROLE_PERMISSIONS = {
    "organizer": [
        "user.view", "role.view", "team.view", "team.manage",
        "roster.view", "roster.manage", "design.view", "order.view",
    ],
    "coach": [
        "team.view", "roster.view", "roster.manage", "design.view",
        "design.manage", "order.view", "order.create",
    ],
    "roster": ["team.view", "roster.view", "design.view"],
    DEFAULT_ROLE: ["design.view"],
}
