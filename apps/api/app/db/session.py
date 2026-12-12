from collections.abc import Generator
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from app.core.config import get_settings

def create_database_engine() -> Engine:
    return create_engine(str(get_settings().database_url), pool_pre_ping=True)

engine = create_database_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

def get_db_session() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session

def check_database_connection() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
