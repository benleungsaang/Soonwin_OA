"""Add independent rich document page settings and personal defaults."""
from alembic import op
import sqlalchemy as sa

revision = 'rich_page_settings_20261209'
down_revision = 'rich_document_shared_20261120'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('rich_document', sa.Column('page_settings', sa.Text(), nullable=False, server_default='{}'))
    op.create_table('rich_page_defaults', sa.Column('owner', sa.String(20), primary_key=True), sa.Column('settings', sa.Text(), nullable=False))

def downgrade():
    op.drop_table('rich_page_defaults')
    with op.batch_alter_table('rich_document') as batch:
        batch.drop_column('page_settings')
