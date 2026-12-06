"""add media read view to existing channel database schemas

Revision ID: b1c7d4e8f2a0
Revises: a92edb7f4410
Create Date: 2026-12-06 16:30:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "b1c7d4e8f2a0"
down_revision: Union[str, None] = "a92edb7f4410"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        DO $migration$
        DECLARE
            channel_role RECORD;
        BEGIN
            FOR channel_role IN
                SELECT channel_id, role_name, schema_name
                FROM public.channel_db_roles
            LOOP
                EXECUTE format(
                    'CREATE OR REPLACE VIEW %I.v_message_media AS
                     SELECT
                         cs.channel_id,
                         m.conversation_id,
                         m.id AS message_id,
                         mm.id AS media_id,
                         mm.variant,
                         mm.status,
                         mm.error_summary,
                         mm.recovery_hint,
                         ma.mime_type,
                         ma.size_bytes,
                         ma.width,
                         ma.height,
                         ma.sha256,
                         ma.relative_path
                     FROM public.message_media mm
                     JOIN public.messages m ON m.id = mm.message_id
                     JOIN public.channel_sources cs
                       ON cs.conversation_id = m.conversation_id
                      AND cs.account_id = m.account_id
                     LEFT JOIN public.media_assets ma ON ma.id = mm.asset_id
                     WHERE cs.channel_id = %s',
                    channel_role.schema_name,
                    channel_role.channel_id
                );
                EXECUTE format(
                    'GRANT SELECT ON %I.v_message_media TO %I',
                    channel_role.schema_name,
                    channel_role.role_name
                );
            END LOOP;
        END
        $migration$
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $migration$
        DECLARE
            channel_role RECORD;
        BEGIN
            FOR channel_role IN
                SELECT schema_name
                FROM public.channel_db_roles
            LOOP
                EXECUTE format(
                    'DROP VIEW IF EXISTS %I.v_message_media',
                    channel_role.schema_name
                );
            END LOOP;
        END
        $migration$
        """
    )
