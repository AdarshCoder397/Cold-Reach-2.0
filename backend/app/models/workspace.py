"""Workspace data is independent of campaign membership and deletion."""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, JSON, Index
from app.core.database import Base


class Contact(Base):
    __tablename__ = 'contacts'
    id = Column(Integer, primary_key=True)
    owner = Column(Integer, nullable=False, index=True)
    email = Column(String(320), nullable=False)
    name = Column(String(300), default="")
    company = Column(String(300), default="")
    stage = Column(String(30), default="Prospect")
    value = Column(Integer, default=0)
    due = Column(String(10), default="")
    notes = Column(Text, default="")
    research = Column(JSON, default=dict)
    tags = Column(String(512), default="")
    evidence = Column(Text, default="")
    link = Column(Text, default="")
    opener = Column(Text, default="")
    permission = Column(String(500), default="")
    hold = Column(Boolean, default=False)
    updated = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    __table_args__ = (Index("one_contact_per_owner", "owner","email",unique=True),)


class Preferences(Base):
    __tablename__ = 'workspace_preferences'
    owner = Column(Integer, primary_key=True)
    paused = Column(Boolean, default=False)
    rules = Column(JSON, default=dict)
    knowledge = Column(JSON, default=dict)


class Audit(Base):
    __tablename__ = 'workspace_events'
    id = Column(Integer, primary_key=True)
    owner = Column(Integer, index=True)
    address = Column(String(320), index=True)
    action = Column(String(300))
    at = Column(DateTime, default=datetime.utcnow)


class QueueReview(Base):
    __tablename__ = 'queue_reviews'
    scheduled_id = Column(Integer, primary_key=True)
    owner = Column(Integer, index=True)
    fingerprint = Column(String(64))
    approved = Column(DateTime, default=datetime.utcnow)


class EmailCheck(Base):
    """Whether a mailbox exists. One result per address, shared by every campaign."""
    __tablename__ = 'email_checks'
    id = Column(Integer, primary_key=True)
    owner = Column(Integer, nullable=False)
    email = Column(String(320), nullable=False)
    status = Column(String(12), nullable=False)
    reason = Column(String(200), default="")
    source = Column(String(30), default="")
    checked = Column(DateTime, default=datetime.utcnow)
    __table_args__ = (Index("one_check_per_address", "owner", "email", unique=True),)
