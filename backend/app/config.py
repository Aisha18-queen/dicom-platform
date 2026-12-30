from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "sqlite:///./dev.db"  # overridden by docker-compose
    secret_key: str = "dev-secret-change-me"
    token_minutes: int = 60
    admin_username: str = "admin"
    admin_password: str = "admin"
    upload_dir: str = "./data/uploads"
    # Upload limits (goal 5.1: validate type, size, count)
    max_files: int = 1000
    max_file_mb: int = 200
    max_total_mb: int = 1000
    # Frontend addresses allowed to call this API (CORS)
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Job queue
    #   off    : the study stays "anonymized", nothing is analysed
    #   local  : a DUMMY worker runs inside the backend (no Docker needed)
    #   celery : the job goes to Redis; separate worker containers pick it up
    queue_mode: str = "off"
    celery_broker_url: str = "redis://localhost:6379/0"
    # Hand-over area between the zones. Folders are named by the RANDOM KEY, never by study id.
    transfer_dir: str = "./data/transfer"
    worker_secret: str = "dev-worker-secret"  # CHANGE in .env for any real deployment
    dummy_delay_seconds: float = 3.0          # makes "processing" visible in the UI
    # A job still queued/processing after this long is marked failed (JOB_TIMEOUT).
    # Real models on CPU can be slow: raise this if a legitimate run needs more time.
    job_timeout_minutes: int = 30

    # Orthanc (the DICOM store + OHIF viewer, in the CLINICAL zone). Empty URL = disabled.
    # Only the backend talks to it, with its own login; workers cannot reach it.
    orthanc_url: str = ""                 # inside Docker: http://orthanc:8042
    orthanc_user: str = "backend"
    orthanc_password: str = ""
    # The address the DOCTOR's browser uses to open the viewer (for now: straight to Orthanc,
    # reachable from this computer only; later it goes behind the platform's login).
    orthanc_public_url: str = "http://localhost:8081"   # the Caddy door, not Orthanc itself
    # Viewer access: a short-lived cookie that opens ONE study in the viewer.
    viewer_cookie_name: str = "viewer_session"
    viewer_token_minutes: int = 30
    cookie_secure: bool = False   # True once the site is served over HTTPS (Azure)


settings = Settings()
