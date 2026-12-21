"""add versioned carts

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_dishes_id_restaurant", "dishes", ["id", "restaurant_id"])
    op.create_table(
        "carts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.String(length=4), nullable=True),
        sa.Column("status", sa.String(length=9), server_default="ACTIVE", nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("max_total_paise", sa.BigInteger(), nullable=True),
        sa.Column(
            "diet",
            sa.Enum(
                "veg",
                "jain",
                "eggetarian",
                "nonveg",
                name="ck_carts_diet",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column(
            "allergens",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column("max_eta_minutes", sa.Integer(), nullable=True),
        sa.Column("min_spice", sa.Integer(), nullable=True),
        sa.Column("max_spice", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "allergens <@ "
            "ARRAY['dairy', 'egg', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut']::varchar[]",
            name="ck_carts_allergens",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'ORDERED', 'ABANDONED')", name="ck_carts_status"),
        sa.CheckConstraint("max_eta_minutes > 0", name="ck_carts_eta"),
        sa.CheckConstraint("max_total_paise BETWEEN 0 AND 100000000", name="ck_carts_budget"),
        sa.CheckConstraint(
            "min_spice BETWEEN 0 AND 5 AND max_spice BETWEEN 0 AND 5 AND min_spice <= max_spice",
            name="ck_carts_spice",
        ),
        sa.CheckConstraint("version > 0", name="ck_carts_version"),
        sa.ForeignKeyConstraint(["restaurant_id"], ["restaurants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "restaurant_id", name="uq_carts_id_restaurant"),
        sa.UniqueConstraint("user_id", "version", name="uq_carts_user_version"),
    )
    op.create_index(
        "uq_carts_active_user",
        "carts",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_table(
        "cart_items",
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(length=5), nullable=False),
        sa.Column("restaurant_id", sa.String(length=4), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_cart_items_quantity"),
        sa.ForeignKeyConstraint(
            ["cart_id", "restaurant_id"],
            ["carts.id", "carts.restaurant_id"],
            name="fk_cart_items_cart_restaurant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
            name="fk_cart_items_dish_restaurant",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("cart_id", "dish_id"),
    )
    op.create_index(
        "ix_cart_items_dish_restaurant", "cart_items", ["dish_id", "restaurant_id"], unique=False
    )
    op.create_table(
        "cart_quantity_targets",
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(length=5), nullable=False),
        sa.Column("restaurant_id", sa.String(length=4), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_cart_targets_quantity"),
        sa.ForeignKeyConstraint(
            ["cart_id", "restaurant_id"],
            ["carts.id", "carts.restaurant_id"],
            name="fk_cart_targets_cart_restaurant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["dish_id", "restaurant_id"],
            ["dishes.id", "dishes.restaurant_id"],
            name="fk_cart_targets_dish_restaurant",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("cart_id", "dish_id"),
    )
    op.create_index(
        "ix_cart_targets_dish_restaurant",
        "cart_quantity_targets",
        ["dish_id", "restaurant_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_cart_targets_dish_restaurant", table_name="cart_quantity_targets")
    op.drop_table("cart_quantity_targets")
    op.drop_index("ix_cart_items_dish_restaurant", table_name="cart_items")
    op.drop_table("cart_items")
    op.drop_index(
        "uq_carts_active_user", table_name="carts", postgresql_where=sa.text("status = 'ACTIVE'")
    )
    op.drop_table("carts")
    op.drop_constraint("uq_dishes_id_restaurant", "dishes", type_="unique")
