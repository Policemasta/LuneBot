"""Offline checks using synthetic values and fake Discord / HTTPS boundaries."""
import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from dotenv import dotenv_values

import lunebot
from providers import ENDPOINTS, ModelError, Settings, complete


OWNER, GUILD = 10**17, 2 * 10**17
FIXTURE = dict(DISCORD_BOT_TOKEN="test-token", OWNER_ID=str(OWNER), DISCORD_GUILD_ID=str(GUILD),
               CHAT_PROVIDER="openrouter", CHAT_MODEL="example/chat", OPENROUTER_API_KEY="test-key")


def interaction(user=OWNER, guild=GUILD):
    return SimpleNamespace(user=SimpleNamespace(id=user), guild_id=guild,
                           response=AsyncMock(), followup=AsyncMock())


class Configuration(unittest.TestCase):
    def test_template_and_defaults(self):
        from pathlib import Path
        template = dotenv_values(Path(__file__).with_name(".env.example"), interpolate=False)
        for key, value in template.items():
            if key.endswith(("_KEY", "_TOKEN", "_ID")):
                self.assertEqual(value, "")
        config = Settings.parse(template | FIXTURE)
        self.assertTrue(config.owner_only)
        self.assertIs(config.chat, config.rp)
        self.assertNotIn("test-key", repr(config))
        self.assertNotIn("test-token", repr(config))

    def test_invalid_settings_fail_closed(self):
        for change in (dict(DISCORD_BOT_TOKEN=""), dict(OWNER_ID="name"), dict(OWNER_ID=str(GUILD)),
                       dict(DISCORD_GUILD_ID="0"), dict(OWNER_ONLY="sometimes"),
                       dict(CHAT_PROVIDER="https://example.invalid"), dict(OPENROUTER_API_KEY=""),
                       dict(RP_PROVIDER="gemini"), dict(RP_MODEL="abc"),
                       dict(RP_PROVIDER="oathbreaker", RP_MODEL="example")):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                Settings.parse(FIXTURE | change)

    def test_offline_cli(self):
        output = io.StringIO()
        with patch("providers.dotenv_values", return_value=FIXTURE), patch("sys.argv", ["lunebot.py", "--check"]), \
                patch("lunebot.start") as start, redirect_stdout(output):
            lunebot.main()
        start.assert_not_called()
        self.assertIn("Local configuration OK", output.getvalue())
        self.assertNotIn("test-key", output.getvalue())

    def test_discord_length(self):
        for text in ("a" * 2100, "🌙" * 2001):
            self.assertLessEqual(len(lunebot.fit(text).encode("utf-16-le")), 4000)


class Providers(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_and_bearer(self):
        for provider, url in ENDPOINTS.items():
            settings = Settings.parse(FIXTURE | {"CHAT_PROVIDER": provider,
                                                 provider.upper() + "_API_KEY": "fixture"})
            session = MagicMock()
            response = session.post.return_value.__aenter__.return_value
            response.status = 200
            response.json = AsyncMock(return_value={"choices": [{"message": {"content": " hi "}}]})
            messages = [{"role": "user", "content": "hello"}]
            self.assertEqual(await complete(session, settings.chat, messages), "hi")
            args, kwargs = session.post.call_args
            self.assertEqual(args, (url,))
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fixture")
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(kwargs["json"]["messages"], messages)

    async def test_provider_errors_do_not_expose_body(self):
        for status, data in [(401, {"error": "private"}), (200, {"choices": []}),
                             (200, {"choices": [{"message": {"content": None}}]})]:
            session = MagicMock()
            response = session.post.return_value.__aenter__.return_value
            response.status = status
            response.json = AsyncMock(return_value=data)
            with self.assertRaises(ModelError) as error:
                await complete(session, Settings.parse(FIXTURE).chat, [])
            self.assertNotIn("private", str(error.exception))
            self.assertNotIn("test-key", str(error.exception))


class Commands(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.settings = Settings.parse(FIXTURE | dict(RP_PROVIDER="oathbreaker", RP_MODEL="example-rp",
                                                       OATHBREAKER_API_KEY="rp-key"))
        self.bot = lunebot.LuneBot(self.settings)
        self.commands = {c.name: c.callback for c in self.bot.tree.get_commands(guild=self.bot.guild_ref)}
        self.complete = self.enterContext(patch("lunebot.complete", new_callable=AsyncMock))
        self.complete.return_value = "Hello!"

    async def test_server_commands_only(self):
        self.assertEqual(set(self.commands), {"chat", "rp", "status", "help"})
        self.assertFalse(self.bot.tree.get_commands())
        self.assertEqual(self.bot.intents.value, 0)
        for cmd in self.bot.tree.get_commands(guild=self.bot.guild_ref):
            self.assertEqual(cmd.to_dict(self.bot.tree)["name"], cmd.name)

    async def test_owner_and_guest_get_identical_chat_context(self):
        self.bot.settings = Settings.parse(FIXTURE | {"OWNER_ONLY": "false"})
        for user_id in (OWNER, OWNER + 1):
            self.bot.next_request = 0
            await self.commands["chat"](interaction(user_id), "Hello", True)
        owner, guest = self.complete.await_args_list
        self.assertEqual(owner.args[2], guest.args[2])
        self.assertNotIn(str(OWNER), str(owner.args[2]))
        self.assertNotIn(str(GUILD), str(owner.args[2]))
        self.assertTrue(lunebot.RP.startswith(lunebot.CHAT))

    async def test_owner_and_guild_checks(self):
        for user in (interaction(OWNER + 1), interaction(guild=GUILD + 1)):
            await self.commands["chat"](user, "hello")
            await self.commands["rp"](user, "hello")
            await self.commands["status"](user)
            self.assertEqual(user.response.send_message.await_count, 3)
        self.complete.assert_not_awaited()
        self.bot.settings = Settings.parse(FIXTURE | {"OWNER_ONLY": "false"})
        guest = interaction(OWNER + 1)
        await self.commands["status"](guest)
        guest.response.send_message.assert_awaited_once_with("Owner only.", ephemeral=True)
        await self.commands["chat"](guest, "hello", True)
        self.complete.assert_awaited_once()

    async def test_shared_chat_is_single_turn(self):
        user = interaction()
        await self.commands["chat"](user, "hello", True)
        user.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
        options = user.followup.send.await_args.kwargs
        self.assertFalse(options["ephemeral"])
        self.assertNotIn("view", options)
        self.assertFalse(options["allowed_mentions"].everyone)
        self.assertIs(self.complete.await_args.args[1], self.settings.chat)
        self.assertEqual(self.complete.await_args.args[2], [
            {"role": "system", "content": lunebot.CHAT}, {"role": "user", "content": "hello"}])

    async def test_help_and_status_do_not_use_credit(self):
        for name in ("help", "status"):
            user = interaction()
            await self.commands[name](user)
            sent = user.response.send_message.await_args
            self.assertTrue(sent.kwargs["ephemeral"])
            for secret in ("test-token", "test-key", "rp-key"):
                self.assertNotIn(secret, sent.args[0])
        self.complete.assert_not_awaited()

    async def test_new_chat_starts_fresh(self):
        first = interaction()
        await self.commands["chat"](first, "old topic")
        view = first.followup.send.await_args.kwargs["view"]
        self.bot.next_request = 0
        await self.commands["chat"](interaction(), "new topic", True)
        self.assertNotIn("old topic", str(self.complete.await_args.args[2]))
        view.forget()
        self.assertIsNone(view.user_id)

    async def test_private_rp_and_continue(self):
        first = interaction()
        await self.commands["rp"](first, "A moonlit forest")
        first.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        view = first.followup.send.await_args.kwargs["view"]
        self.assertFalse(await view.interaction_check(interaction(OWNER + 1)))
        self.assertFalse(await view.interaction_check(interaction(guild=GUILD + 1)))
        self.bot.next_request = 0
        second = interaction()
        await view.follow.callback(second)
        modal = second.response.send_modal.await_args.args[0]
        self.assertEqual(modal.to_dict()["components"][0]["component"]["max_length"], lunebot.LIMIT)
        modal.message.component._value = "I follow the river"
        await modal.on_submit(second)
        self.assertIs(self.complete.await_args.args[1], self.settings.rp)
        self.assertEqual([m["content"] for m in self.complete.await_args.args[2]],
                         [lunebot.RP, "A moonlit forest", "Hello!", "I follow the river"])
        self.assertTrue(second.followup.send.await_args.kwargs["ephemeral"])
        self.assertFalse(view.turns)
        self.assertFalse(view.valid(first))
        current = second.followup.send.await_args.kwargs["view"]
        await current.end.callback(interaction())
        self.assertFalse(current.turns)
        self.assertTrue(current.is_finished())

    async def test_expiry_and_history_limit(self):
        view = lunebot.Conversation(self.bot, OWNER, False, list(range(20)))
        self.assertEqual(view.turns, list(range(14, 20)))
        view.expires = 0
        self.assertFalse(view.valid(interaction()))
        await view.on_timeout()
        self.assertFalse(view.turns)

    async def test_busy_and_failed_calls(self):
        async with self.bot.busy:
            await self.commands["chat"](interaction(), "hello")
        self.complete.assert_not_awaited()
        self.complete.side_effect = ModelError("Unavailable")
        user = interaction()
        await self.commands["chat"](user, "hello")
        self.assertEqual(user.followup.send.await_args.args[0], "Unavailable")
        self.assertNotIn("view", user.followup.send.await_args.kwargs)
        await self.commands["chat"](interaction(), "hello")
        self.complete.assert_awaited_once()

    async def test_start_and_sync_are_separate(self):
        with patch.object(lunebot.LuneBot, "start", new_callable=AsyncMock) as start, \
                patch.object(lunebot.LuneBot, "login", new_callable=AsyncMock) as login, \
                patch.object(lunebot.app_commands.CommandTree, "sync", new_callable=AsyncMock) as sync:
            await lunebot.start(self.settings, False)
            start.assert_awaited_once_with("test-token")
            sync.assert_not_awaited()
            sync.return_value = list(self.commands)
            with redirect_stdout(io.StringIO()):
                await lunebot.start(self.settings, True)
            login.assert_awaited_once_with("test-token")
            self.assertEqual(sync.await_args.kwargs["guild"].id, GUILD)
            self.assertEqual(start.await_count, 1)


if __name__ == "__main__":
    unittest.main()
