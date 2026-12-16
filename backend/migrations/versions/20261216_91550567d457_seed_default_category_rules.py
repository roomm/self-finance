"""seed default category rules

Revision ID: 91550567d457
Revises: d6ddd088d4bc
Create Date: 2026-12-16 15:15:51.579982

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "91550567d457"
down_revision: str | Sequence[str] | None = "d6ddd088d4bc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

C, R = "contains", "regex"

# Snapshot of the default rules for common Spanish bank descriptions; kept
# inline so the migration never changes. Lower priority = evaluated first and,
# with the same priority, rules are evaluated in this order. Short or ambiguous
# names use a word-boundary regex (e.g. ZARA must not match ZARAGOZA).
# (parent, category, priority, match type, patterns); all match the description
DEFAULT_RULES: list[tuple[str, str, int, str, list[str]]] = [
    ("Vivienda", "Suministros", 50, C, ["ELECTRICIDAD"]),
    ("Vivienda", "Suministros", 50, R, [r"^GAS\b", r"^AGUA\b"]),
    ("Vivienda", "Suministros", 50, C, ["IBERDROLA", "ENDESA", "NATURGY"]),
    ("Ingresos", "Nómina", 50, R, [r"^NOMINA\b"]),
    # Refunds and cancelled card purchases, before the merchant rules
    ("Ingresos", "Reembolsos", 60, R, [r"^(DEVOLUCION|ANUL COMPRA|BONIFIC)"]),
    # Food delivery, before the taxi rule for UBER
    ("Alimentación", "Restaurantes", 90, C, ["UBER EATS", "GLOVO", "JUST EAT"]),
    (
        "Alimentación",
        "Supermercado",
        100,
        C,
        [
            "MERCADONA",
            "CARREFOUR",
            "LIDL",
            "EROSKI",
            "ALCAMPO",
            "CAPRABO",
            "HIPERCOR",
            "BON PREU",
            "BONPREU",
            "BONAREA",
            "AHORRAMAS",
            "SUPERCOR",
            "CONDIS",
            "SUPERMERCADO",
            "SUPERMERCAT",
        ],
    ),
    ("Alimentación", "Supermercado", 100, R, [r"\bALDI\b", r"\bCONSUM\b", r"\bDIA\b"]),
    (
        "Alimentación",
        "Restaurantes",
        100,
        C,
        ["RESTAURANT", "BURGER KING", "MCDONALD", "TELEPIZZA", "FOSTER", "GOIKO"],
    ),
    ("Alimentación", "Restaurantes", 100, R, [r"\bPIZZ", r"\bTGB\b"]),
    ("Alimentación", "Cafeterías", 100, C, ["CAFETERIA", "STARBUCKS", "PANADERIA"]),
    ("Alimentación", "Cafeterías", 100, R, [r"\bFORNS?\b", r"\bBAR\b"]),
    (
        "Transporte",
        "Combustible",
        100,
        C,
        ["REPSOL", "CEPSA", "PETRONOR", "BALLENOIL", "PLENOIL", "ESTACION DE SERVICIO"],
    ),
    ("Transporte", "Combustible", 100, R, [r"\bGALP\b", r"\bSHELL\b"]),
    (
        "Vivienda",
        "Internet y teléfono",
        100,
        C,
        [
            "INTERNET Y",
            "MOVISTAR",
            "VODAFONE",
            "ORANGE",
            "JAZZTEL",
            "YOIGO",
            "MASMOVIL",
            "LOWI",
        ],
    ),
    ("Vivienda", "Internet y teléfono", 100, R, [r"\bDIGI\b", r"^TELEFONOS\b"]),
    ("Otros", "Efectivo", 100, C, ["REINTEGRO"]),
    ("Finanzas", "Comisiones bancarias", 100, C, ["COMISION"]),
    ("Ingresos", "Intereses", 100, R, [r"^INTERESES\b"]),
    ("Finanzas", "Préstamos", 100, R, [r"^PRESTAMO"]),
    ("Finanzas", "Impuestos", 100, C, ["A.E.A.T", "AEAT", "TRIBUTARIA"]),
    ("Finanzas", "Impuestos", 100, R, [r"^IMPUESTOS\b"]),
    ("Salud", "Seguro médico", 100, C, ["ADESLAS", "SANITAS", "ASISA"]),
    ("Salud", "Seguro médico", 100, R, [r"\bDKV\b"]),
    ("Salud", "Farmacia", 100, C, ["FARMACIA"]),
    ("Transporte", "Transporte público", 100, C, ["RENFE"]),
    (
        "Transporte",
        "Transporte público",
        100,
        R,
        [r"\bALSA\b", r"\bMETRO\b", r"\bTMB\b", r"\bFGC\b"],
    ),
    ("Transporte", "Taxi / VTC", 100, C, ["CABIFY", "TAXI", "FREENOW"]),
    ("Transporte", "Taxi / VTC", 100, R, [r"\bUBER\b", r"\bBOLT\b"]),
    (
        "Transporte",
        "Parking y peajes",
        100,
        C,
        ["PARKING", "APARCAMIENTO", "AUTOPISTA", "PEAJE", "EMPARK"],
    ),
    (
        "Ocio",
        "Suscripciones",
        100,
        C,
        ["NETFLIX", "SPOTIFY", "DISNEY", "PRIME VIDEO", "DAZN"],
    ),
    ("Ocio", "Suscripciones", 100, R, [r"\bHBO\b"]),
    (
        "Compras",
        "Ropa",
        100,
        C,
        ["PRIMARK", "H&M", "PULL&BEAR", "BERSHKA", "STRADIVARIUS", "LEFTIES"],
    ),
    ("Compras", "Ropa", 100, R, [r"\bZARA\b", r"\bMANGO\b"]),
    (
        "Compras",
        "Electrónica",
        100,
        C,
        ["MEDIA MARKT", "MEDIAMARKT", "PCCOMPONENTES", "FNAC"],
    ),
    ("Compras", "Hogar", 100, C, ["IKEA", "LEROY MERLIN", "BAUHAUS"]),
    ("Compras", "Hogar", 100, R, [r"\bBRICO"]),
    ("Salud", "Deporte", 100, C, ["DECATHLON", "GIMNASIO", "BASIC FIT", "BASIC-FIT"]),
    ("Transferencias", "Entre cuentas propias", 100, C, ["TRASPASO"]),
    ("Educación", "Formación", 100, C, ["ESTUDIOS REGLADOS"]),
    # Generic insurance, after the specific health insurers
    ("Finanzas", "Seguros", 150, C, ["SEGUROS"]),
]

categories = sa.table(
    "categories",
    sa.column("id", sa.Integer),
    sa.column("name", sa.String),
    sa.column("parent_id", sa.Integer),
)
category_rules = sa.table(
    "category_rules",
    sa.column("id", sa.Integer),
    sa.column("category_id", sa.Integer),
    sa.column("field", sa.String),
    sa.column("match_type", sa.String),
    sa.column("pattern", sa.String),
    sa.column("priority", sa.Integer),
)


def _category_ids(conn: sa.Connection) -> dict[tuple[str, str], int]:
    parent = categories.alias("parent")
    rows = conn.execute(
        sa.select(parent.c.name, categories.c.name, categories.c.id).join(
            parent, categories.c.parent_id == parent.c.id
        )
    )
    return {(row[0], row[1]): row[2] for row in rows}


def _seeded_rows(conn: sa.Connection) -> list[dict[str, object]]:
    # Categories renamed or removed by the user are skipped
    ids = _category_ids(conn)
    return [
        {
            "category_id": ids[(parent, name)],
            "field": "description",
            "match_type": match_type,
            "pattern": pattern,
            "priority": priority,
        }
        for parent, name, priority, match_type, patterns in DEFAULT_RULES
        if (parent, name) in ids
        for pattern in patterns
    ]


def upgrade() -> None:
    rows = _seeded_rows(op.get_bind())
    if rows:
        op.bulk_insert(category_rules, rows)


def downgrade() -> None:
    conn = op.get_bind()
    for row in _seeded_rows(conn):
        conn.execute(
            category_rules.delete().where(
                *(category_rules.c[key] == value for key, value in row.items())
            )
        )
