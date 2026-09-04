from __future__ import annotations

import json
import os
import stat
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

APPROVAL_MODES = {"on", "off"}

# approval_semantics v3: on=confirm every tool, off=autonomous
# v2: on=autonomous, off=confirm every tool
# v1 (pre-migration): on=confirm bash, off=autonomous
APPROVAL_SEMANTICS = 3

# legacy tokens ask/auto/plan always carry v1 meanings
_LEGACY_APPROVAL_V1 = {"ask": "on", "auto": "off", "plan": "on"}


def config_home() -> Path:
    override = os.environ.get("BLAZECODE_HOME")
    return Path(override).expanduser() if override else Path.home() / ".blazecode"


def config_path() -> Path:
    return config_home() / "config.json"


@dataclass(slots=True)
class Provider:
    name: str
    base_url: str
    api_key: str = "none"
    models: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Provider":
        return cls(
            name=str(value["name"]).strip(),
            base_url=str(value["base_url"]).rstrip("/"),
            api_key=str(value.get("api_key", "none")),
            models=[str(model) for model in value.get("models", [])],
        )

    def resolved_api_key(self) -> str | None:
        if self.api_key == "none" or not self.api_key:
            return None
        if self.api_key.startswith("env:"):
            variable = self.api_key[4:]
            value = os.environ.get(variable)
            if not value:
                raise ValueError(
                    f"API key environment variable {variable} is not set. "
                    f"Export {variable}, or run /provider to update the key."
                )
            return value
        return self.api_key

    def masked_api_key(self) -> str:
        if self.api_key.startswith("env:") or self.api_key == "none":
            return self.api_key
        if len(self.api_key) <= 8:
            return "••••"
        return f"{self.api_key[:3]}...{self.api_key[-4:]}"


@dataclass(slots=True)
class Settings:
    default_provider: str
    default_model: str
    # on = confirm every tool (safe default); off = autonomous
    approval_mode: str = "on"
    providers: list[Provider] = field(default_factory=list)
    context_window: int = 128_000
    compaction_ratio: float = 0.7
    approval_semantics: int = APPROVAL_SEMANTICS

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        source = path or config_path()
        try:
            raw = json.loads(source.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"configuration not found: {source}") from exc
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON in {source}: {exc}") from exc
        try:
            providers = [
                Provider.from_dict(item) for item in raw.get("providers", [])
            ]
            semantics = int(raw.get("approval_semantics", 1))
            approval = str(raw.get("approval_mode", "off"))
            approval, semantics, migrated = _migrate_approval(approval, semantics)
            settings = cls(
                default_provider=str(raw.get("default_provider", "")),
                default_model=str(raw.get("default_model", "")),
                approval_mode=approval,
                providers=providers,
                context_window=int(raw.get("context_window", 128_000)),
                compaction_ratio=float(raw.get("compaction_ratio", 0.7)),
                approval_semantics=semantics,
            )
            settings.validate()
        except (TypeError, KeyError, ValueError) as exc:
            raise ValueError(f"invalid configuration in {source}: {exc}") from exc
        if migrated:
            try:
                settings.save(source)
            except OSError:
                pass
        return settings

    def validate(self) -> None:
        if self.approval_mode not in APPROVAL_MODES:
            raise ValueError(
                f"approval_mode must be one of {', '.join(sorted(APPROVAL_MODES))}"
            )
        for provider in self.providers:
            provider.name = provider.name.strip()
            provider.base_url = provider.base_url.strip().rstrip("/")
        names = [provider.name for provider in self.providers]
        if any(not provider.name or not provider.base_url for provider in self.providers):
            raise ValueError("every provider requires a name and base_url")
        if any(
            not provider.base_url.startswith(("http://", "https://"))
            for provider in self.providers
        ):
            raise ValueError("provider base_url must use http or https")
        if len(names) != len(set(names)):
            raise ValueError("provider names must be unique")
        if not self.providers:
            raise ValueError("at least one provider is required")
        if self.default_provider not in names:
            raise ValueError(
                f"provider {self.default_provider!r} is not configured. "
                f"Run /provider to add it, or choose one of: {', '.join(names)}."
            )
        provider = self.provider()
        if not provider.models:
            raise ValueError(
                f"provider {provider.name!r} has no models configured. "
                "Run /provider to add models."
            )
        if self.default_model not in provider.models:
            raise ValueError(
                f"model {self.default_model!r} is not configured for "
                f"provider {provider.name!r}. Run /models to pick one of: "
                f"{', '.join(provider.models)}."
            )
        if self.context_window < 1:
            raise ValueError("context_window must be positive")
        if not 0 < self.compaction_ratio <= 1:
            raise ValueError("compaction_ratio must be between 0 and 1")

    def provider(self, name: str | None = None) -> Provider:
        target = name or self.default_provider
        for provider in self.providers:
            if provider.name == target:
                return provider
        raise ValueError(
            f"provider {target!r} is not configured. "
            "Run /provider to add it, or choose another with /models."
        )

    def save(self, path: Path | None = None) -> Path:
        destination = path or config_path()
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.approval_semantics = APPROVAL_SEMANTICS
        payload = asdict(self)
        temporary = destination.with_suffix(".tmp")
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
            stat.S_IRUSR | stat.S_IWUSR,
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        os.replace(temporary, destination)
        destination.chmod(0o600)
        return destination

    def upsert_provider(self, provider: Provider, model: str) -> None:
        previous = (list(self.providers), self.default_provider, self.default_model)
        try:
            self.providers = [
                current for current in self.providers if current.name != provider.name
            ]
            self.providers.append(provider)
            self.default_provider = provider.name
            self.default_model = model
            self.validate()
        except Exception:
            self.providers, self.default_provider, self.default_model = previous
            raise


def _migrate_approval(mode: str, semantics: int) -> tuple[str, int, bool]:
    # v3 meanings equal v1 meanings: on=confirm, off=autonomous
    # v2 flipped meanings: on=autonomous, off=confirm
    # legacy tokens ask/auto/plan always carry v1 meanings
    if mode in _LEGACY_APPROVAL_V1:
        mode = _LEGACY_APPROVAL_V1[mode]
        return mode, APPROVAL_SEMANTICS, True
    if semantics >= APPROVAL_SEMANTICS:
        return mode, semantics, False
    if semantics == 2:
        # v2 on (autonomous) -> off; v2 off (confirm) -> on
        mode = "off" if mode == "on" else "on"
    return mode, APPROVAL_SEMANTICS, True
