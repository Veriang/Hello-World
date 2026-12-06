from alembic import context
from sqlalchemy import engine_from_config, pool

from app import models  # noqa: F401
from app.config import get_settings
from app.db import Base

config = context.config
if not config.get_main_option("sqlalchemy.url") or config.get_main_option("sqlalchemy.url").endswith("business.db"):
    config.set_main_option("sqlalchemy.url", get_settings().database_url)


def run():
    eng = engine_from_config(config.get_section(config.config_ini_section), prefix="sqlalchemy.",
                             poolclass=pool.NullPool)
    with eng.connect() as conn:
        context.configure(connection=conn, target_metadata=Base.metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


run()
