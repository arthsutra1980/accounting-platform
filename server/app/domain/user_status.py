"""The user statuses that block a person (plan 0023 AC1/AC2)."""
SUSPENDED = "suspended"
# ``disabled`` is older and is treated exactly like ``suspended``
BLOCKED = (SUSPENDED, "disabled")
