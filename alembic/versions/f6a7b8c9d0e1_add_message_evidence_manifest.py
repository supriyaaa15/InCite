"""Add nullable prompt evidence provenance to messages."""

from alembic import op
import sqlalchemy as sa


revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("messages", sa.Column("evidence_manifest", sa.JSON(none_as_null=True), nullable=True))


def downgrade():
    op.drop_column("messages", "evidence_manifest")
