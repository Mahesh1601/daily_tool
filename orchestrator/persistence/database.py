"""Database connection and session management."""

import logging
from typing import Generator
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from contextlib import contextmanager

from .models import Base

logger = logging.getLogger(__name__)


class Database:
    """
    Database connection manager.
    
    Handles SQLAlchemy engine and session creation.
    """
    
    def __init__(self, database_url: str, echo: bool = False):
        """
        Initialize database connection.
        
        Args:
            database_url: SQLAlchemy database URL (e.g., 'sqlite:///orchestrator.db')
            echo: Whether to echo SQL statements
        """
        self.database_url = database_url
        self.echo = echo
        
        # Create engine
        # Create engine
        if database_url.startswith('sqlite'):
            connect_args = {"check_same_thread": False}
            
            # Only use StaticPool for in-memory databases
            if ':memory:' in database_url:
                self.engine = create_engine(
                    database_url,
                    echo=echo,
                    connect_args=connect_args,
                    poolclass=StaticPool
                )
            else:
                # File-based SQLite handles concurrency better with default pool (QueuePool)
                # or NullPool, but we still need check_same_thread=False for multithreading
                self.engine = create_engine(
                    database_url,
                    echo=echo,
                    connect_args=connect_args
                )
        else:
            self.engine = create_engine(database_url, echo=echo)
        
        # Create session factory
        self.SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=self.engine
        )
        
        logger.info(f"Database initialized: {database_url}")
    
    def create_tables(self):
        """Create all database tables."""
        logger.info("Creating database tables...")
        Base.metadata.create_all(bind=self.engine)
        logger.info("Database tables created successfully")
    
    def drop_tables(self):
        """Drop all database tables (use with caution!)."""
        logger.warning("Dropping all database tables...")
        Base.metadata.drop_all(bind=self.engine)
        logger.info("Database tables dropped")
    
    @contextmanager
    def get_session(self) -> Generator[Session, None, None]:
        """
        Get a database session.
        
        Usage:
            with db.get_session() as session:
                # Use session here
                pass
        """
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    
    def close(self):
        """Close database connection."""
        self.engine.dispose()
        logger.info("Database connection closed")


# Global database instance (will be initialized by the application)
_db_instance: Database = None


def init_db(database_url: str, echo: bool = False) -> Database:
    """
    Initialize the global database instance.
    
    Args:
        database_url: SQLAlchemy database URL
        echo: Whether to echo SQL statements
        
    Returns:
        Database instance
    """
    global _db_instance
    _db_instance = Database(database_url, echo)
    _db_instance.create_tables()
    return _db_instance


def get_db() -> Database:
    """
    Get the global database instance.
    
    Returns:
        Database instance
        
    Raises:
        RuntimeError: If database has not been initialized
    """
    if _db_instance is None:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    return _db_instance


def get_session() -> Generator[Session, None, None]:
    """
    Dependency for FastAPI to get a database session.
    
    Usage in FastAPI:
        @app.get("/")
        def endpoint(db: Session = Depends(get_session)):
            # Use db session here
            pass
    """
    db = get_db()
    with db.get_session() as session:
        yield session
