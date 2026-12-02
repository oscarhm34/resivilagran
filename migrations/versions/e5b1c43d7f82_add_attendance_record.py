"""add attendance record

Revision ID: e5b1c43d7f82
Revises: d7a3f81c9e24
Create Date: 2026-12-02

Control de presencia: a que hora entra y a que hora sale cada trabajadora.

La aplicacion sabia que se habia hecho —cada atencion y cada limpieza con su
hora— pero no cuando habia estado cada una en la casa; las horas de jornada se
llevaban fuera del sistema.

`check_out` es nullable y no se rellena nunca sola: sin salida fichada la fila es
o alguien que esta dentro ahora, o una salida que se olvido, y lo segundo lo
corrige coordinacion con la hora real. Los dos `device_*` van con `SET NULL`
porque dar de baja un telefono no puede borrar una jornada, y `corrected_by`
marca las filas que ha tocado una persona.
"""
from alembic import op
import sqlalchemy as sa

revision = 'e5b1c43d7f82'
down_revision = 'd7a3f81c9e24'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'attendance_record',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('cleaner_id', sa.Integer(), nullable=False),
        sa.Column('check_in', sa.DateTime(), nullable=False),
        sa.Column('check_out', sa.DateTime(), nullable=True),
        sa.Column('device_in_id', sa.Integer(), nullable=True),
        sa.Column('device_out_id', sa.Integer(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('corrected_by', sa.Integer(), nullable=True),
        sa.Column('corrected_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['cleaner_id'], ['cleaner.id'],
                                name='fk_attendance_cleaner'),
        sa.ForeignKeyConstraint(['device_in_id'], ['worker_device.id'],
                                name='fk_attendance_device_in', ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['device_out_id'], ['worker_device.id'],
                                name='fk_attendance_device_out', ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['corrected_by'], ['cleaner.id'],
                                name='fk_attendance_corrected_by'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('attendance_record', schema=None) as batch_op:
        batch_op.create_index('ix_attendance_record_cleaner_id',
                              ['cleaner_id'], unique=False)
        batch_op.create_index('ix_attendance_record_check_in',
                              ['check_in'], unique=False)
        batch_op.create_index('ix_attendance_record_device_in_id',
                              ['device_in_id'], unique=False)
        batch_op.create_index('ix_attendance_record_device_out_id',
                              ['device_out_id'], unique=False)
        # El listado del panel es siempre "esta persona, este mes".
        batch_op.create_index('ix_attendance_cleaner_check_in',
                              ['cleaner_id', 'check_in'], unique=False)


def downgrade():
    with op.batch_alter_table('attendance_record', schema=None) as batch_op:
        batch_op.drop_index('ix_attendance_cleaner_check_in')
        batch_op.drop_index('ix_attendance_record_device_out_id')
        batch_op.drop_index('ix_attendance_record_device_in_id')
        batch_op.drop_index('ix_attendance_record_check_in')
        batch_op.drop_index('ix_attendance_record_cleaner_id')
    op.drop_table('attendance_record')
