"""Hosted text models and local configuration. No Discord objects reach this module."""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

import aiohttp
from dotenv import dotenv_values


ENDPOINTS = {
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "oathbreaker": "https://oathbreaker.ai/v1/chat/completions",
}


@dataclass(frozen=True)
class Model:
    provider: str
    name: str
    key: str = field(repr=False)


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False)
    owner: int
    guild: int
    owner_only: bool
    chat: Model
    rp: Model

    @classmethod
    def load(cls):
        # Never search parent folders or inherit keys from other applications.
        return cls.parse(dotenv_values(Path(__file__).with_name(".env"), interpolate=False,
                                       encoding="utf-8-sig"))

    @classmethod
    def parse(cls, values: Mapping[str, str | None]):
        def read(key):
            return (values.get(key) or "").strip()

        def required(key):
            value = read(key)
            if not value or any(c.isspace() for c in value):
                raise ValueError(f"Set {key} in the local .env without spaces.")
            return value

        def snowflake(key):
            value = required(key)
            if not (value.isascii() and value.isdigit() and 17 <= len(value) <= 20
                    and 0 < int(value) < 2**64):
                raise ValueError(f"Use Copy ID in Discord for {key}.")
            return int(value)

        def model(mode):
            provider = required(f"{mode}_PROVIDER").lower()
            if provider not in ENDPOINTS:
                raise ValueError(f"{mode}_PROVIDER must be openrouter, gemini or oathbreaker.")
            return Model(provider, required(f"{mode}_MODEL"), required(f"{provider.upper()}_API_KEY"))

        token = required("DISCORD_BOT_TOKEN")
        owner, guild = snowflake("OWNER_ID"), snowflake("DISCORD_GUILD_ID")
        if owner == guild:
            raise ValueError("OWNER_ID and DISCORD_GUILD_ID must be different.")
        private = read("OWNER_ONLY").lower() or "true"
        if private not in ("true", "false"):
            raise ValueError("OWNER_ONLY must be true or false.")
        chat = model("CHAT")
        rp = model("RP") if read("RP_PROVIDER") or read("RP_MODEL") else chat
        return cls(token, owner, guild, private == "true", chat, rp)


class ModelError(Exception):
    """Safe to display. Never include HTTP bodies, credentials or user input."""


async def complete(session: aiohttp.ClientSession, model: Model, messages: list[dict]) -> str:
    try:
        async with session.post(
            ENDPOINTS[model.provider],
            headers={"Authorization": f"Bearer {model.key}"},
            json={"model": model.name, "messages": messages, "max_tokens": 1024},
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=75),
        ) as response:
            if response.status != 200:
                raise ModelError(f"Provider returned HTTP {response.status}. See the setup guide.")
            payload = await response.json()
            reply = payload["choices"][0]["message"]["content"]
            if not isinstance(reply, str) or not reply.strip():
                raise ModelError("The model returned no text. Try a shorter prompt or another model.")
            return reply.strip()
    except TimeoutError:
        raise ModelError("The model timed out. Try again later.") from None
    except (aiohttp.ClientError, KeyError, IndexError, TypeError, ValueError):
        raise ModelError("Could not read a reply from the provider. Check its service and model.") from None
