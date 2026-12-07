from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    secret_key: str = "dev-insecure-change-me"
    owner_password_hash: str = ""
    database_url: str = "sqlite:///./data/business.db"
    budget_cap_cents: int = 50_000
    cookie_secure: bool = False
    auto_migrate: bool = True

    # sha256 hex of the token used by the owner's external AI content system (scope: content only)
    content_api_token_hash: str = ""
    anthropic_api_key: str = ""
    ai_monthly_limit_cents: int = 2_000
    cj_api_key: str = ""
    cj_access_token: str = ""
    shopify_store_domain: str = ""
    shopify_admin_token: str = ""
    meta_access_token: str = ""
    tiktok_access_token: str = ""

    def integration_status(self) -> dict[str, bool]:
        """Which integrations are configured. Never returns secret values."""
        return {
            "Anthropic (Claude API)": bool(self.anthropic_api_key),
            "CJdropshipping API (read-only)": bool(self.cj_api_key or self.cj_access_token),
            "Shopify Admin API": bool(self.shopify_store_domain and self.shopify_admin_token),
            "Meta Marketing API": bool(self.meta_access_token),
            "TikTok API": bool(self.tiktok_access_token),
            "AI content system (scoped token)": bool(self.content_api_token_hash),
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
