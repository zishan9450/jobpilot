"""YAML config plus environment variables. Secrets stay in the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv


@dataclass(frozen=True)
class CompanySource:
    name: str
    ats: str
    board: str


@dataclass(frozen=True)
class FeedSource:
    name: str
    kind: str
    url: str
    enabled: bool
    options: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderSettings:
    name: str
    model: str
    base_url: str | None
    api_key: str | None
    json_mode: bool


@dataclass(frozen=True)
class Settings:
    config_path: Path
    profile_path: Path
    answers_path: Path
    database: Path
    companies: tuple[CompanySource, ...]
    feeds: tuple[FeedSource, ...]
    discover_delay: float
    prefilter_threshold: float
    shortlist: int
    provider_name: str
    providers: dict[str, ProviderSettings]
    apply_mode: str
    apply_max_per_run: int
    apply_delay: float
    storage_state_dir: Path
    apply_timeout_ms: int
    report_path: Path
    tailored_dir: Path
    user_agent: str = "jobpilot/0.1 (self-hosted job search)"

    def provider(self) -> ProviderSettings | None:
        if self.provider_name in {"", "none"}:
            return None
        chosen = self.providers.get(self.provider_name)
        if chosen is None:
            return None
        if chosen.name != "ollama" and not chosen.api_key:
            return None
        return chosen


def _env(name: str | None, default: str | None = None) -> str | None:
    if not name:
        return default
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _mapping(raw: object) -> dict[str, object]:
    if isinstance(raw, dict):
        return raw
    return {}


def resolve_config_path(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit)
    env_path = os.environ.get("JOBPILOT_CONFIG")
    if env_path:
        return Path(env_path)
    preferred = Path("config/jobpilot.yaml")
    if preferred.exists():
        return preferred
    local = Path("jobpilot.yaml")
    if local.exists():
        return local
    return Path("config/jobpilot.example.yaml")


def _provider(name: str, raw: object) -> ProviderSettings:
    data = _mapping(raw)
    model = _env(str(data.get("model_env") or "") or None, str(data.get("model") or ""))
    base_default = str(data.get("base_url") or "") or None
    base_url = _env(str(data.get("base_url_env") or "") or None, base_default)
    api_key = _env(str(data.get("api_key_env") or "") or None)
    return ProviderSettings(
        name=name,
        model=model or "",
        base_url=base_url,
        api_key=api_key,
        json_mode=bool(data.get("json_mode", True)),
    )


def load_settings(explicit: str | None = None) -> Settings:
    load_dotenv(Path(".env"), override=False)
    path = resolve_config_path(explicit)
    if not path.exists():
        raise FileNotFoundError(
            f"Config not found at {path}. Copy config/jobpilot.example.yaml to config/jobpilot.yaml."
        )
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    data = _mapping(loaded)
    discover = _mapping(data.get("discover"))
    score = _mapping(data.get("score"))
    apply_cfg = _mapping(data.get("apply"))
    track = _mapping(data.get("track"))
    tailor = _mapping(data.get("tailor"))
    llm = _mapping(data.get("llm"))

    companies: list[CompanySource] = []
    for item in discover.get("companies") or []:
        if not isinstance(item, dict):
            continue
        if item.get("enabled") is False:
            continue
        companies.append(
            CompanySource(
                name=str(item.get("name") or item.get("board") or "").strip(),
                ats=str(item.get("ats") or "").strip().lower(),
                board=str(item.get("board") or "").strip(),
            )
        )

    feeds: list[FeedSource] = []
    reserved = {
        "name",
        "type",
        "url",
        "enabled",
    }
    for item in discover.get("feeds") or []:
        if not isinstance(item, dict):
            continue
        options = {key: value for key, value in item.items() if key not in reserved}
        feeds.append(
            FeedSource(
                name=str(item.get("name") or item.get("url") or "feed"),
                kind=str(item.get("type") or "json").lower(),
                url=str(item.get("url") or ""),
                enabled=bool(item.get("enabled", True)),
                options=options,
            )
        )

    providers = {
        "openai": _provider("openai", llm.get("openai")),
        "gemini": _provider("gemini", llm.get("gemini")),
        "ollama": _provider("ollama", llm.get("ollama")),
    }
    provider_name = str(score.get("provider") or "none").strip().lower()
    return Settings(
        config_path=path,
        profile_path=Path(str(data.get("profile") or "config/profile.example.yaml")),
        answers_path=Path(str(data.get("answers") or "config/answers.example.yaml")),
        database=Path(str(data.get("database") or "data/jobpilot.db")),
        companies=tuple(companies),
        feeds=tuple(feeds),
        discover_delay=float(discover.get("delay_seconds") or 0),
        prefilter_threshold=float(score.get("prefilter_threshold") or 0.18),
        shortlist=int(score.get("shortlist") or 20),
        provider_name=provider_name,
        providers=providers,
        apply_mode=str(apply_cfg.get("mode") or "dry-run"),
        apply_max_per_run=int(apply_cfg.get("max_per_run") or 5),
        apply_delay=float(apply_cfg.get("delay_seconds") or 0),
        storage_state_dir=Path(str(apply_cfg.get("storage_state_dir") or "data/sessions")),
        apply_timeout_ms=int(apply_cfg.get("timeout_ms") or 30000),
        report_path=Path(str(track.get("report") or "data/report.html")),
        tailored_dir=Path(str(tailor.get("output_dir") or "data/tailored")),
    )
