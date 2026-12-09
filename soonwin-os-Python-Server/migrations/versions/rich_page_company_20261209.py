"""Add company-wide rich document page settings."""
from alembic import op
import sqlalchemy as sa
revision = 'rich_page_company_20261209'
down_revision = 'rich_page_settings_20261209'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('rich_page_company', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('settings', sa.Text(), nullable=False))

def downgrade():
    op.drop_table('rich_page_company')
