"""All role settings are in this one file."""

SUPERADMIN = "superadmin"  # always has every permission
ORGANIZER = "organizer"
SEE_ALL_TEAMS = {SUPERADMIN, ORGANIZER}  # every other role sees only the teams it created

# user_type number -> role name
USER_TYPES = {1: SUPERADMIN, 2: "coach", 3: "roster", 4: "user", 5: "organizer"}
# People can choose only 2, 3 or 4 at registration. 5 is set by superadmin.
# 1 (superadmin) is never accepted by any API.

PERMISSIONS = [
    "user.view",
    "team.view", "team.manage",
    "roster.view", "roster.manage",
    "design.view", "design.manage",
    "order.view", "order.create",
    "catalog.manage",
    "team.join",
]

# Starting values. After seeding, change them with PUT /roles/{role}
DEFAULTS = {
    "organizer": ["user.view", "team.view", "team.manage", "roster.view",
                  "roster.manage", "design.view", "order.view"],
    "coach": ["team.view", "team.manage", "roster.view", "roster.manage", "design.view",
              "design.manage", "order.view", "order.create"],
    "roster": ["team.view", "roster.view", "design.view", "team.join"],
    "user": ["design.view"],
}


def type_of(role: str) -> int | None:
    """A role you created yourself has no number."""
    return next((number for number, name in USER_TYPES.items() if name == role), None)
