"""Database models for orchestrator persistence."""

from datetime import datetime
from typing import Optional
from sqlalchemy import (
    Column, Integer, String, DateTime, Text, 
    ForeignKey, Boolean, JSON, Index
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship

Base = declarative_base()


class DAGRun(Base):
    """
    Represents a single execution instance of a DAG.
    """
    __tablename__ = 'dag_runs'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    dag_id = Column(String(250), nullable=False, index=True)
    run_id = Column(String(250), nullable=False, unique=True, index=True)
    state = Column(String(50), nullable=False, index=True)  # running, success, failed
    execution_date = Column(DateTime, nullable=False, index=True)
    start_date = Column(DateTime, nullable=True)
    end_date = Column(DateTime, nullable=True)
    
    # Configuration and parameters
    conf = Column(JSON, nullable=True)  # Run configuration
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    task_instances = relationship("TaskInstance", back_populates="dag_run", cascade="all, delete-orphan")
    xcom_entries = relationship("XCom", back_populates="dag_run", cascade="all, delete-orphan")
    
    # Indexes for common queries
    __table_args__ = (
        Index('idx_dag_run_state_date', 'dag_id', 'state', 'execution_date'),
    )
    
    def __repr__(self):
        return f"<DAGRun {self.run_id}: {self.state}>"


class TaskInstance(Base):
    """
    Represents a single execution of a task within a DAG run.
    """
    __tablename__ = 'task_instances'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(250), nullable=False, index=True)
    dag_id = Column(String(250), nullable=False, index=True)
    dag_run_id = Column(Integer, ForeignKey('dag_runs.id', ondelete='CASCADE'), nullable=False)
    
    # Execution state
    state = Column(String(50), nullable=False, index=True)  # pending, queued, running, success, failed, retry
    try_number = Column(Integer, default=1, nullable=False)
    max_tries = Column(Integer, default=0, nullable=False)
    
    # Timing
    start_date = Column(DateTime, nullable=True)
    end_date = Column(DateTime, nullable=True)
    duration_seconds = Column(Integer, nullable=True)
    
    # Execution details
    hostname = Column(String(250), nullable=True)
    pid = Column(Integer, nullable=True)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    dag_run = relationship("DAGRun", back_populates="task_instances")
    logs = relationship("Log", back_populates="task_instance", cascade="all, delete-orphan")
    
    # Indexes
    __table_args__ = (
        Index('idx_task_instance_state', 'dag_id', 'task_id', 'state'),
        Index('idx_task_instance_dag_run', 'dag_run_id', 'state'),
    )
    
    def __repr__(self):
        return f"<TaskInstance {self.dag_id}.{self.task_id}: {self.state}>"


class Log(Base):
    """
    Stores execution logs for task instances.
    """
    __tablename__ = 'logs'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    task_instance_id = Column(Integer, ForeignKey('task_instances.id', ondelete='CASCADE'), nullable=False)
    
    # Log content
    log_level = Column(String(20), nullable=False, default='INFO')  # DEBUG, INFO, WARNING, ERROR
    message = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    
    # Source information
    source = Column(String(100), nullable=True)  # stdout, stderr, system
    
    # Relationships
    task_instance = relationship("TaskInstance", back_populates="logs")
    
    # Indexes
    __table_args__ = (
        Index('idx_log_task_timestamp', 'task_instance_id', 'timestamp'),
    )
    
    def __repr__(self):
        return f"<Log {self.log_level}: {self.message[:50]}>"


class XCom(Base):
    """
    Cross-communication storage for sharing data between tasks.
    
    Tasks can push and pull values using XCom.
    """
    __tablename__ = 'xcom'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    key = Column(String(250), nullable=False, index=True)
    value = Column(JSON, nullable=True)  # Stores serialized data
    
    # Task and DAG information
    task_id = Column(String(250), nullable=False, index=True)
    dag_id = Column(String(250), nullable=False, index=True)
    dag_run_id = Column(Integer, ForeignKey('dag_runs.id', ondelete='CASCADE'), nullable=False)
    
    # Metadata
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    dag_run = relationship("DAGRun", back_populates="xcom_entries")
    
    # Indexes
    __table_args__ = (
        Index('idx_xcom_key', 'dag_id', 'task_id', 'key'),
    )
    
    def __repr__(self):
        return f"<XCom {self.task_id}.{self.key}>"


class DAGMetadata(Base):
    """
    Stores metadata about registered DAGs.
    """
    __tablename__ = 'dag_metadata'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    dag_id = Column(String(250), nullable=False, unique=True, index=True)
    
    # DAG configuration
    description = Column(Text, nullable=True)
    schedule_interval = Column(String(100), nullable=True)  # Cron expression
    is_paused = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    
    # File information
    fileloc = Column(String(500), nullable=True)  # Path to DAG file
    file_hash = Column(String(64), nullable=True)  # Hash of DAG file for change detection
    
    # Statistics
    last_scheduler_run = Column(DateTime, nullable=True)
    last_execution_date = Column(DateTime, nullable=True)
    next_execution_date = Column(DateTime, nullable=True)
    
    # Tags
    tags = Column(JSON, nullable=True)  # List of tags
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    def __repr__(self):
        return f"<DAGMetadata {self.dag_id}>"
