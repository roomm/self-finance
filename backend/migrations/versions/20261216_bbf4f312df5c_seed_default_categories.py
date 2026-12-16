"""seed default categories

Revision ID: bbf4f312df5c
Revises: 09b578d7109f
Create Date: 2026-12-16 13:18:10.010185

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "bbf4f312df5c"
down_revision: str | Sequence[str] | None = "09b578d7109f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Snapshot of the default tree; kept inline so the migration never changes.
DEFAULT_CATEGORIES: list[tuple[str, str, list[str]]] = [
    ("Ingresos", "income", ["Nómina", "Reembolsos", "Intereses", "Otros ingresos"]),
    (
        "Vivienda",
        "expense",
        [
            "Alquiler / Hipoteca",
            "Suministros",
            "Internet y teléfono",
            "Comunidad",
            "Seguro hogar",
            "Mantenimiento",
        ],
    ),
    ("Alimentación", "expense", ["Supermercado", "Restaurantes", "Cafeterías"]),
    (
        "Transporte",
        "expense",
        [
            "Combustible",
            "Transporte público",
            "Parking y peajes",
            "Mantenimiento vehículo",
            "Seguro vehículo",
            "Taxi / VTC",
        ],
    ),
    ("Salud", "expense", ["Farmacia", "Médico", "Seguro médico", "Deporte"]),
    (
        "Ocio",
        "expense",
        ["Suscripciones", "Viajes", "Cultura y espectáculos", "Hobbies"],
    ),
    ("Compras", "expense", ["Ropa", "Electrónica", "Hogar", "Regalos"]),
    ("Educación", "expense", ["Formación", "Libros"]),
    (
        "Finanzas",
        "expense",
        ["Comisiones bancarias", "Impuestos", "Préstamos", "Seguros"],
    ),
    (
        "Transferencias",
        "transfer",
        ["Entre cuentas propias", "Ahorro e inversión", "A terceros"],
    ),
    ("Otros", "expense", ["Efectivo", "Otros gastos"]),
]

categories = sa.table(
    "categories",
    sa.column("id", sa.Integer),
    sa.column("name", sa.String),
    sa.column("parent_id", sa.Integer),
    sa.column("kind", sa.String),
)


def upgrade() -> None:
    conn = op.get_bind()
    for name, kind, children in DEFAULT_CATEGORIES:
        parent_id = conn.execute(
            categories.insert()
            .values(name=name, kind=kind, parent_id=None)
            .returning(categories.c.id)
        ).scalar_one()
        op.bulk_insert(
            categories,
            [{"name": c, "kind": kind, "parent_id": parent_id} for c in children],
        )


def downgrade() -> None:
    # Removes only the seeded categories (children first). Categorizations,
    # rules and budgets pointing to them are removed by ON DELETE CASCADE.
    conn = op.get_bind()
    parent_names = [name for name, _, _ in DEFAULT_CATEGORIES]
    parent = categories.alias("parent")
    for name, _, children in DEFAULT_CATEGORIES:
        parent_id = sa.select(parent.c.id).where(
            parent.c.name == name, parent.c.parent_id.is_(None)
        )
        conn.execute(
            categories.delete().where(
                categories.c.parent_id == parent_id.scalar_subquery(),
                categories.c.name.in_(children),
            )
        )
    conn.execute(
        categories.delete().where(
            categories.c.parent_id.is_(None), categories.c.name.in_(parent_names)
        )
    )
