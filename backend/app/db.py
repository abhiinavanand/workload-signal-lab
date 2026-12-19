from typing import Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import JSON, Float, ForeignKey, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Settings(BaseSettings):
    environment: Literal["development", "production"] = "development"
    kube_in_cluster_only: bool = False
    kubeconfig: str = ""
    kube_monitor_namespace: str = ""
    auto_connect_in_cluster: bool = False
    prometheus_endpoint: str = ""
    jaeger_endpoint: str = ""
    trusted_hosts: str = "localhost,127.0.0.1,testserver"
    session_secret: SecretStr = SecretStr("")
    bootstrap_token: SecretStr = SecretStr("")
    cookie_secure: bool = True
    session_seconds: int = Field(default=28800, ge=300, le=604800)
    login_attempts: int = Field(default=5, ge=2, le=50)
    login_window_seconds: int = Field(default=900, ge=60)
    prometheus_credential_origin: str = ""
    jaeger_credential_origin: str = ""
    prometheus_bearer_token: SecretStr = SecretStr("")
    jaeger_bearer_token: SecretStr = SecretStr("")
    allow_insecure_integration_auth: bool = False
    notification_destinations: dict[str, str] = Field(default_factory=dict, repr=False)
    notification_allowed_hosts: str = ""
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""
    dashboard_url: str = ""
    log_level: str = "INFO"
    prometheus_allowed_hosts: str = "localhost,127.0.0.1,host.docker.internal"
    integration_allowed_origins: str = ""
    prometheus_namespace_label: str = Field(default="namespace", pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    prometheus_pod_label: str = Field(default="pod", pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    detection_profile: Literal["conservative", "balanced", "fast"] = "conservative"
    anomaly_extended_metrics: bool = False
    anomaly_min_requests: float = Field(default=0, ge=0)
    monitoring_default_interval: int = Field(default=15, ge=15, le=300)
    monitoring_cycle_budget: float = Field(default=120, gt=0)
    anomaly_z_threshold: float = Field(default=3, gt=0)
    anomaly_min_samples: int = Field(default=5, ge=2)
    anomaly_consecutive: int = Field(default=3, ge=1)
    anomaly_max_age: float = Field(default=120, gt=0)
    anomaly_max_gap: float = Field(default=45, gt=0)
    anomaly_floors: dict[str, float] = Field(default_factory=dict)
    anomaly_deltas: dict[str, float] = Field(default_factory=dict)
    chaos_lab_preview_enabled: bool = False
    chaos_lab_context: str = ""
    chaos_lab_namespace: str = ""
    database_url: str = "postgresql+psycopg://localhost:55432/tracemesh"

    model_config = SettingsConfigDict(env_file=".env", hide_input_in_errors=True)

    @model_validator(mode="after")
    def production_boundaries(self):
        if self.environment != "production":
            return self
        if len(self.session_secret.get_secret_value()) < 32:
            raise ValueError("Production requires a strong session secret")
        bootstrap = self.bootstrap_token.get_secret_value()
        if bootstrap and len(bootstrap) < 32:
            raise ValueError("Bootstrap token must be at least 32 characters")
        hosts = {h.strip().lower() for h in self.trusted_hosts.split(",")}
        if not hosts or any("*" in h for h in hosts) or hosts & {"", "localhost", "127.0.0.1", "testserver"}:
            raise ValueError("Production requires explicit dashboard hostnames")
        if not self.cookie_secure or not (self.kube_in_cluster_only or self.kubeconfig):
            raise ValueError("Production requires secure cookies and explicit Kubernetes access")
        import re
        if self.kube_monitor_namespace and not re.fullmatch(r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?", self.kube_monitor_namespace):
            raise ValueError("Invalid Kubernetes monitoring namespace")
        if self.allow_insecure_integration_auth or self.chaos_lab_preview_enabled:
            raise ValueError("Development integration authentication and Chaos Lab must be disabled")
        if not any(origin.strip() for origin in self.integration_allowed_origins.split(",")):
            raise ValueError("Production requires explicit integration origins")
        if not self.database_url.startswith("postgresql+psycopg://"):
            raise ValueError("Production requires an explicit PostgreSQL database URL")
        if parse_qs(urlsplit(self.database_url).query).get("sslmode") != ["verify-full"]:
            raise ValueError("Production requires PostgreSQL TLS with sslmode=verify-full")
        return self


settings = Settings()
engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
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


class ProfileBaseline(Base):
    __tablename__ = "profile_baselines"
    context: Mapped[str] = mapped_column(String(255), primary_key=True)
    workload_uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    metric: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile: Mapped[str] = mapped_column(String(32), primary_key=True)
    summary: Mapped[dict] = mapped_column(JSON)
    captured_at: Mapped[float] = mapped_column(Float)


def baseline_rows(session, context, uid=None):
    from sqlalchemy import select
    if settings.detection_profile == "conservative":
        query = select(BaselineSummary).where(BaselineSummary.context == context)
        if uid is not None:
            query = query.where(BaselineSummary.workload_uid == uid)
    else:
        query = select(ProfileBaseline).where(
            ProfileBaseline.context == context, ProfileBaseline.profile == settings.detection_profile)
        if uid is not None:
            query = query.where(ProfileBaseline.workload_uid == uid)
    return list(session.scalars(query))


class MonitoringConfig(Base):
    __tablename__ = "monitoring_config"
    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    interval: Mapped[int] = mapped_column(default=15)
    namespaces: Mapped[list] = mapped_column(JSON, default=list)
    recovery_count: Mapped[int] = mapped_column(default=3)
    retention_days: Mapped[int] = mapped_column(default=30)
    last_success: Mapped[float | None] = mapped_column(Float)
    last_error: Mapped[str | None] = mapped_column(String(512))
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    cycle_summary: Mapped[dict] = mapped_column(JSON, default=dict)


class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    context: Mapped[str] = mapped_column(String(255), index=True)
    namespace: Mapped[str] = mapped_column(String(255), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    detected_at: Mapped[float] = mapped_column(Float)
    last_seen: Mapped[float] = mapped_column(Float)
    recovery_at: Mapped[float | None] = mapped_column(Float)
    resolved_at: Mapped[float | None] = mapped_column(Float)
    healthy_count: Mapped[int] = mapped_column(default=0)
    payload: Mapped[dict] = mapped_column(JSON)




class IncidentObservation(Base):
    __tablename__ = "incident_observations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    timestamp: Mapped[float] = mapped_column(Float)
    evidence: Mapped[dict] = mapped_column(JSON)


class IncidentRanking(Base):
    __tablename__ = "incident_rankings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    timestamp: Mapped[float] = mapped_column(Float)
    ranking: Mapped[dict] = mapped_column(JSON)


class IncidentTransition(Base):
    __tablename__ = "incident_transitions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    timestamp: Mapped[float] = mapped_column(Float)
    previous: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(255))


class BaselineCaptureAttempt(Base):
    __tablename__ = "baseline_capture_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    context: Mapped[str] = mapped_column(String(255), index=True)
    workload_uid: Mapped[str] = mapped_column(String(64), index=True)
    timestamp: Mapped[float] = mapped_column(Float)
    outcome: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(512))
    rejected_counts: Mapped[dict] = mapped_column(JSON, default=dict)


class MonitoringCycle(Base):
    __tablename__ = "monitoring_cycles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    worker_id: Mapped[str] = mapped_column(String(36))
    started_at: Mapped[float] = mapped_column(Float, index=True)
    finished_at: Mapped[float | None] = mapped_column(Float)
    elapsed_seconds: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(32), index=True)
    context: Mapped[str | None] = mapped_column(String(255))
    error: Mapped[str | None] = mapped_column(String(512))
