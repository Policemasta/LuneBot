"""LuneBot: explicit Discord slash commands, with private follow-ups in memory."""
import argparse
import asyncio
import time

import aiohttp
import discord
from discord import app_commands, ui

from providers import ModelError, Settings, complete


CHAT = ("Answer clearly and concisely. Use only the current conversation for user context. "
        "Do not assume a name, identity, preferences or prior relationship with the user.")
RP = CHAT + (" Collaborate on the fictional scene the user describes. Play the requested role "
             "and leave the user's actions and dialogue to them. Keep each turn short.")
LIMIT = 1800


def fit(text: str) -> str:
    # Discord counts UTF-16 units, so emoji can occupy two positions.
    raw = text.encode("utf-16-le")
    if len(raw) <= 4000:
        return text
    return raw[:3900].decode("utf-16-le", errors="ignore") + "\n… [reply shortened]"


class Conversation(ui.View):
    """One private reply owns its context. No session directory or user history."""

    def __init__(self, bot, user_id, roleplay, turns):
        super().__init__(timeout=600)
        self.bot = bot
        self.user_id = user_id
        self.roleplay = roleplay
        self.turns = turns[-6:]
        self.expires = time.monotonic() + 600
        # Discord resets its own inactivity timer when someone opens a modal.
        self.expiry_handle = asyncio.get_running_loop().call_later(600, self.forget)

    def valid(self, interaction):
        return (not self.is_finished() and time.monotonic() < self.expires
                and interaction.user.id == self.user_id and self.bot.allowed(interaction))

    async def interaction_check(self, interaction):
        if self.valid(interaction):
            return True
        await interaction.response.send_message("Start a new conversation with /chat or /rp.", ephemeral=True)
        return False

    def forget(self):
        self.expiry_handle.cancel()
        self.user_id = None
        self.turns.clear()
        self.stop()

    async def on_timeout(self):
        self.forget()

    @ui.button(label="Continue", style=discord.ButtonStyle.primary)
    async def follow(self, interaction, button):
        await interaction.response.send_modal(FollowUp(self))

    @ui.button(label="End")
    async def end(self, interaction, button):
        self.forget()
        await interaction.response.edit_message(view=None)


class FollowUp(ui.Modal, title="Continue conversation"):
    message = ui.Label(text="Your next message", component=ui.TextInput(
        style=discord.TextStyle.paragraph, max_length=LIMIT))

    def __init__(self, previous):
        super().__init__(timeout=300)
        self.previous = previous

    async def on_submit(self, interaction):
        if not await self.previous.interaction_check(interaction):
            return
        await self.previous.bot.answer(interaction, self.message.component.value, self.previous.roleplay,
                                       previous=self.previous)


class LuneBot(discord.Client):
    def __init__(self, settings):
        super().__init__(intents=discord.Intents.none(), max_messages=None,
                         allowed_mentions=discord.AllowedMentions.none())
        self.settings = settings
        self.guild_ref = discord.Object(id=settings.guild)
        self.tree = app_commands.CommandTree(self)
        self.busy = asyncio.Lock()
        self.next_request = 0.0
        self.register_commands()

    def allowed(self, interaction):
        return (interaction.guild_id == self.settings.guild and
                (not self.settings.owner_only or interaction.user.id == self.settings.owner))

    async def on_ready(self):
        print("LuneBot connected. Use /help in your configured server.", flush=True)

    async def answer(self, interaction, text, roleplay, share=False, previous=None):
        if not self.allowed(interaction):
            return await interaction.response.send_message("Access is restricted.", ephemeral=True)
        if not text.strip() or len(text) > LIMIT:
            return await interaction.response.send_message("Enter 1–1800 characters.", ephemeral=True)
        if self.busy.locked() or time.monotonic() < self.next_request:
            return await interaction.response.send_message("Busy. Try again in a few seconds.", ephemeral=True)
        async with self.busy:
            self.next_request = time.monotonic() + 3
            turns = []
            if previous is not None:
                # Consume the previous button once, even if two modals were opened.
                if share or not previous.valid(interaction):
                    return await interaction.response.send_message("This conversation ended.", ephemeral=True)
                turns = previous.turns.copy()
                previous.forget()
                await interaction.response.edit_message(view=None)
            else:
                await interaction.response.defer(ephemeral=not share, thinking=True)
            model = self.settings.rp if roleplay else self.settings.chat
            turns.append({"role": "user", "content": text.strip()})
            messages = [{"role": "system", "content": RP if roleplay else CHAT}, *turns]
            options = {}
            try:
                async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
                    reply = fit(await complete(session, model, messages))
            except ModelError as exc:
                reply = str(exc)
            else:
                if not share:
                    turns.append({"role": "assistant", "content": reply})
                    options["view"] = Conversation(self, interaction.user.id, roleplay, turns)
            await interaction.followup.send(reply, ephemeral=not share, suppress_embeds=True,
                                            allowed_mentions=discord.AllowedMentions.none(), **options)

    def register_commands(self):
        command = self.tree.command
        guild = self.guild_ref

        @command(name="chat", description="Start a new conversation.", guild=guild)
        @app_commands.describe(message="What would you like to ask?",
                               share="Post this one reply to the channel without follow-ups (default off)")
        async def chat(interaction: discord.Interaction, message: app_commands.Range[str, 1, LIMIT],
                       share: bool = False):
            await self.answer(interaction, message, False, share)

        @command(name="rp", description="Start a private fictional roleplay.", guild=guild)
        @app_commands.describe(scene="Describe the setting, characters and your opening line.")
        async def rp(interaction: discord.Interaction, scene: app_commands.Range[str, 1, LIMIT]):
            await self.answer(interaction, scene, True)

        @command(name="help", description="See how chat, roleplay and privacy work.", guild=guild)
        async def guide(interaction: discord.Interaction):
            await interaction.response.send_message(
                "/chat starts fresh. Only share:True posts an answer to the channel. /rp starts private fiction. "
                "Continue sends up to three previous turns plus your new text to the hosted provider. "
                "End clears that context. Buttons expire after 10 minutes. Never enter secrets. "
                f"Chat uses {self.settings.chat.provider}. RP uses {self.settings.rp.provider}.",
                ephemeral=True)

        @command(name="status", description="Owner only: check the active text models.", guild=guild)
        async def status(interaction: discord.Interaction):
            if interaction.user.id != self.settings.owner or interaction.guild_id != self.settings.guild:
                return await interaction.response.send_message("Owner only.", ephemeral=True)
            s = self.settings
            await interaction.response.send_message(
                f"Chat — {s.chat.provider} / {s.chat.name}\nRP — {s.rp.provider} / {s.rp.name}\n"
                f"Owner only — {s.owner_only}", ephemeral=True)


async def start(settings, sync):
    async with LuneBot(settings) as bot:
        if sync:
            await bot.login(settings.token)
            commands = await bot.tree.sync(guild=bot.guild_ref)
            print(f"Registered {len(commands)} server commands. Start LuneBot without --sync.")
        else:
            await bot.start(settings.token)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Validate local settings offline")
    mode.add_argument("--sync", action="store_true", help="Replace this app's commands in the configured server")
    args = parser.parse_args()
    try:
        settings = Settings.load()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    if args.check:
        LuneBot(settings)
        print("Local configuration OK. No connections made. Credentials have not been verified.")
        return
    try:
        asyncio.run(start(settings, args.sync))
    except KeyboardInterrupt:
        pass
    except discord.LoginFailure:
        raise SystemExit("Discord rejected the bot token. Check DISCORD_BOT_TOKEN.") from None
    except (discord.DiscordException, aiohttp.ClientError, OSError):
        raise SystemExit("Discord connection failed. Check network, server ID and app installation.") from None


if __name__ == "__main__":
    main()
