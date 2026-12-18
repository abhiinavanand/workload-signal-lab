from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import JSON, Float, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Settings(BaseSettings):
    prometheus_allowed_hosts: str = "localhost,127.0.0.1,host.docker.internal"
    anomaly_z_threshold: float = Field(default=3, gt=0)
    anomaly_min_samples: int = Field(default=5, ge=2)
    anomaly_consecutive: int = Field(default=3, ge=1)
    anomaly_max_age: float = Field(default=120, gt=0)
    anomaly_max_gap: float = Field(default=45, gt=0)
    anomaly_floors: dict[str, float] = Field(default_factory=dict)
    anomaly_deltas: dict[str, float] = Field(default_factory=dict)
    database_url: str = "postgresql+psycopg://tracemesh:tracemesh@localhost:55432/tracemesh"

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
engine = create_engine(settings.database_url, pool_pre_ping=True)
Session = sessionmaker(engine)


class Base(DeclarativeBase):
    pass


class Connection(Base):
    __tablename__ = "connections"
    context: Mapped[str] = mapped_column(String(255), primary_key=True)


class PrometheusConfig(Base):
    __tablename__ = "prometheus_config"
    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(512))


class TracingConfig(Base):
    __tablename__ = "tracing_config"
    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(512))


class BaselineSummary(Base):
    __tablename__ = "baseline_summaries"
    context: Mapped[str] = mapped_column(String(255), primary_key=True)
    workload_uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    metric: Mapped[str] = mapped_column(String(64), primary_key=True)
    summary: Mapped[dict] = mapped_column(JSON)
    captured_at: Mapped[float] = mapped_column(Float)
