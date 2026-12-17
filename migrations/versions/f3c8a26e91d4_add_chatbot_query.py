"""add chatbot query

Revision ID: f3c8a26e91d4
Revises: e5b1c43d7f82
Create Date: 2026-12-17

El registro de lo que se le pregunta al asistente y de como le fue.

El asistente fallaba a menudo con preguntas que si sabia responder, y no habia
forma de saber cuales: la ruta del chat no guardaba nada. Sin este registro,
mejorar el asistente es adivinar.

`cleaner_id` es nullable y sin cascada a proposito: dar de baja a una
trabajadora no puede borrar el diagnostico. Los indices son los dos por los que
se entra de verdad: por fecha (las ultimas) y por `sin_datos` (las que hay que
arreglar).

Es dato de salud —las preguntas llevan nombres de residentes— asi que la tabla
solo se mira con `admin_required` y se borra sola a los 90 dias desde
`flask purge-messages`.
"""
from alembic import op
import sqlalchemy as sa

revision = 'f3c8a26e91d4'
down_revision = 'e5b1c43d7f82'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'chatbot_query',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('cleaner_id', sa.Integer(), nullable=True),
        sa.Column('origen', sa.String(length=10), nullable=False),
        sa.Column('pregunta', sa.Text(), nullable=False),
        sa.Column('respuesta', sa.Text(), nullable=True),
        sa.Column('herramientas', sa.Text(), nullable=True),
        sa.Column('vueltas', sa.Integer(), nullable=True),
        sa.Column('segundos', sa.Float(), nullable=True),
        sa.Column('tokens_cache_leidos', sa.Integer(), nullable=True),
        sa.Column('sin_datos', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['cleaner_id'], ['cleaner.id'],
                                name='fk_chatbot_query_cleaner'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('chatbot_query', schema=None) as batch_op:
        batch_op.create_index('ix_chatbot_query_cleaner_id',
                              ['cleaner_id'], unique=False)
        batch_op.create_index('ix_chatbot_query_created_at',
                              ['created_at'], unique=False)
        batch_op.create_index('ix_chatbot_query_sin_datos',
                              ['sin_datos'], unique=False)


def downgrade():
    with op.batch_alter_table('chatbot_query', schema=None) as batch_op:
        batch_op.drop_index('ix_chatbot_query_sin_datos')
        batch_op.drop_index('ix_chatbot_query_created_at')
        batch_op.drop_index('ix_chatbot_query_cleaner_id')
    op.drop_table('chatbot_query')
