"""fix clothing store rules

Revision ID: 9a6f0f239168
Revises: dbe4551608e5
Create Date: 2026-12-17 10:59:59.655284

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9a6f0f239168"
down_revision: str | Sequence[str] | None = "dbe4551608e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Banks drop the "&" from merchant names ("H M-Barcelona", "PULL AND BEAR",
# "PullandBear.com"), so the seeded "contains" rules never matched.
# (old contains pattern, new regex); "HM" alone is left out (HM Hospitales)
FIXES: list[tuple[str, str]] = [
    ("H&M", r"\bH(?: ?& ?| )M\b"),
    ("PULL&BEAR", r"\bPULL ?(?:&|AND)? ?BEAR\b"),
]

category_rules = sa.table(
    "category_rules",
    sa.column("field", sa.String),
    sa.column("match_type", sa.String),
    sa.column("pattern", sa.String),
)


def _replace(old: tuple[str, str], new: tuple[str, str]) -> None:
    # Rules the user has edited are kept
    op.execute(
        category_rules.update()
        .where(
            category_rules.c.field == "description",
            category_rules.c.match_type == old[0],
            category_rules.c.pattern == old[1],
        )
        .values(match_type=new[0], pattern=new[1])
    )


def upgrade() -> None:
    for contains, regex in FIXES:
        _replace(("contains", contains), ("regex", regex))


def downgrade() -> None:
    for contains, regex in FIXES:
        _replace(("regex", regex), ("contains", contains))
