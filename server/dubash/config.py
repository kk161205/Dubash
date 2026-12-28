"""Settings, read from the environment or from `.env` in the project root."""

import os
import sys
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

if getattr(sys, "frozen", False):
    # The Windows app: its own files are unpacked in one place, and yours stay in another.
    PROGRAM = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    ROOT = Path(os.environ.get("APPDATA") or Path.home()) / "Dubash"
else:
    PROGRAM = ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_ignore_empty=True, extra="ignore")

    sarvam_api_key: SecretStr | None = None
    sarvam_voice_agents_api_key: SecretStr | None = None
    sarvam_org_id: str | None = None
    sarvam_workspace_id: str | None = None
    sarvam_app_id: str | None = None
    sarvam_app_version: int | None = None

    public_base_url: str | None = None
    tool_shared_secret: SecretStr | None = None

    # Optional. Without one of them the app hides the supplier search. Exa takes over when
    # Tavily has reached its limit.
    tavily_api_key: SecretStr | None = None
    exa_api_key: SecretStr | None = None

    data_dir: Path = Path("data")

    # The website that anyone may use. Never set this on your own computer.
    public_demo: bool = False
    # Render sets this to the website's own address.
    render_external_url: str | None = None

    live_voice_enabled: bool = False
    max_conversation_seconds: int = 115
    # Real phone calls. All three are needed, and each call is still approved by itself.
    real_calls_enabled: bool = False
    sarvam_phone_connection_id: str | None = None
    sarvam_phone_number: str | None = None
    session_budget_rupees: int = 20
    total_budget_rupees: int = 300

    @property
    def data_path(self) -> Path:
        """`DATA_DIR`, with relative paths counted from the project root."""
        return self.data_dir if self.data_dir.is_absolute() else ROOT / self.data_dir

    @property
    def database_path(self) -> Path:
        return self.data_path / "dubash.sqlite3"

    @property
    def voice_agents_key(self) -> SecretStr | None:
        return self.sarvam_voice_agents_api_key or self.sarvam_api_key


@lru_cache
def get_settings() -> Settings:
    return Settings()
