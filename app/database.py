import os
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, Enum
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import datetime
import enum

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/railway")

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class StatusEnum(str, enum.Enum):
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    SENT = "SENT"
    REPLIED = "REPLIED"
    REJECTED = "REJECTED"

class Prospect(Base):
    __tablename__ = "prospects"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(255), nullable=True)
    linkedin_url = Column(String(500), unique=True, index=True, nullable=False)
    company = Column(String(255), nullable=True)
    job_title = Column(String(255), nullable=True)
    intent_data = Column(Text, nullable=True)
    
    generated_pitch = Column(Text, nullable=True)
    status = Column(Enum(StatusEnum), default=StatusEnum.PENDING_REVIEW)
    
    sent_at = Column(DateTime, nullable=True)
    response_text = Column(Text, nullable=True)
    replied_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

def init_db():
    Base.metadata.create_all(bind=engine)
