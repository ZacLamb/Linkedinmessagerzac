import os
import datetime
import enum
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, Enum, Float, text
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/railway")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
# SQLAlchemy 2.1 defaults postgresql:// to psycopg 3; this app ships psycopg2, so name the driver.
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class StatusEnum(str, enum.Enum):
    PENDING_REVIEW = "PENDING_REVIEW"   # new signal, message drafted, waiting for Zac
    APPROVED = "APPROVED"               # Zac opened it / copied the message
    SENT = "SENT"                       # Zac sent it on LinkedIn (or wherever the signal lives)
    REPLIED = "REPLIED"
    REJECTED = "REJECTED"               # skipped


class Prospect(Base):
    __tablename__ = "prospects"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(255), nullable=True)
    # The link Zac opens to send the message: a LinkedIn profile when we know it, otherwise the
    # post / job / thread itself. Unique, so the same signal is never queued twice.
    linkedin_url = Column(String(500), unique=True, index=True, nullable=False)
    company = Column(String(255), nullable=True)
    job_title = Column(String(255), nullable=True)
    intent_data = Column(Text, nullable=True)        # human-readable "why now"

    # Signal finder fields (added Dec 2026)
    source = Column(String(40), nullable=True)       # linkedin_post | linkedin_job | reddit | web | csv
    signal_type = Column(String(60), nullable=True)  # hiring | crm_shopping | centrex_pain | new_shop | competitor
    signal_url = Column(String(800), nullable=True)
    signal_text = Column(Text, nullable=True)
    score = Column(Integer, nullable=True)           # 1-10 fit, from the AI check
    channel = Column(String(120), nullable=True)      # where to send: LinkedIn DM / Reddit reply / comment

    generated_pitch = Column(Text, nullable=True)
    status = Column(Enum(StatusEnum), default=StatusEnum.PENDING_REVIEW)
    sent_at = Column(DateTime, nullable=True)
    response_text = Column(Text, nullable=True)
    replied_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class Run(Base):
    __tablename__ = "signal_runs"
    id = Column(Integer, primary_key=True)
    started_at = Column(DateTime, default=datetime.datetime.utcnow)
    queries = Column(Integer, default=0)
    results = Column(Integer, default=0)
    added = Column(Integer, default=0)
    cost = Column(Float, default=0)
    note = Column(Text, nullable=True)


NEW_COLUMNS = {
    "source": "VARCHAR(40)", "signal_type": "VARCHAR(60)", "signal_url": "VARCHAR(800)",
    "signal_text": "TEXT", "score": "INTEGER", "channel": "VARCHAR(120)",
}


def init_db():
    Base.metadata.create_all(bind=engine)
    # create_all never alters an existing table, so add the new columns by hand (idempotent).
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        for name, typ in NEW_COLUMNS.items():
            conn.execute(text(f"ALTER TABLE prospects ADD COLUMN IF NOT EXISTS {name} {typ}"))
        conn.execute(text("ALTER TABLE prospects ALTER COLUMN channel TYPE VARCHAR(120)"))
