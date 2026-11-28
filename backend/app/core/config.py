"""應用程式設定：全部從環境變數（或 backend/.env）讀取，欄位說明見 .env.example"""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    api_prefix: str = "/api"
    # 當地時間與 UTC 的差（小時）：燃盡圖用它把完成時間換成當地日期（Sprint 的起訖日也是當地日期）；預設台灣 +8
    utc_offset_hours: int = 8
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:5174", "http://localhost:5175"]

    # 資料庫：本機為 docker-compose 的 Postgres，雲端為 Supabase 的連線字串
    # 本機用 127.0.0.1 而不是 localhost：Windows 會先試 IPv6（::1），每次連線要多等約 15 秒才退回 IPv4
    database_url: str = "postgresql+psycopg://taskline:taskline@127.0.0.1:5433/taskline"
    # 遷移（alembic）用的連線字串；留空時沿用 database_url，若是 Supabase Transaction pooler（6543）
    # 會自動改走 Session pooler（5432），因為 DDL 與 advisory lock 不適合在 transaction mode 執行
    migration_database_url: str = ""

    @property
    def resolved_migration_database_url(self) -> str:
        if self.migration_database_url:
            return self.migration_database_url
        return self.database_url.replace(".pooler.supabase.com:6543", ".pooler.supabase.com:5432")

    # 登入：Supabase Auth 簽發的 JWT，由後端驗證
    supabase_url: str = ""
    supabase_jwt_secret: str = ""

    # 檔案儲存：Supabase Storage
    supabase_service_role_key: str = ""
    storage_bucket: str = "documents"

    # LLM：OpenAI API（AI 功能目前使用這個；app/ai/llm.py）
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1"
    openai_timeout_seconds: float = 60.0
    # [v0.2 修改] 取樣溫度：越低輸出越穩定。結構化輸出（切 Story、拆 Task、指派等）用低溫，純文字對話稍高。
    # 換成不支援 temperature 的模型（例如推理模型）時，在 .env 設為空字串即不傳送此參數。
    openai_temperature: float | None = 0.2
    openai_text_temperature: float | None = 0.5

    @field_validator("openai_temperature", "openai_text_temperature", mode="before")
    @classmethod
    def _blank_is_none(cls, v: object) -> object:
        """[v0.2 修改] .env 中留空代表「不傳 temperature」"""
        return None if isinstance(v, str) and not v.strip() else v

    # 假資料：是否預先建好規劃中的 Sprint 3。設 false 就從畫面的「建立 Sprint」開始規劃（重新啟動後端才生效）
    seed_planning_sprint: bool = True

    # AI 稽核紀錄：每次呼叫模型的提示詞、token、原始回傳、程式的修正與回給前端的內容（app/ai/audit.py）
    # 留空表示不記錄；紀錄含會議紀錄等使用者資料，檔案已加入 .gitignore，不要提交
    ai_log_path: str = "logs/ai-calls.jsonl"

    # GitHub App（同步 PR 狀態）
    github_app_id: str = ""
    github_app_slug: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""
    github_private_key_path: str = ""
    github_webhook_secret: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
