# LuneBot

LuneBot is a self-hosted, text-only Discord bot for one server. It runs a single neutral assistant with two modes. Ask a question with `/chat` or describe a fictional role and scene with `/rp`. Both modes use the same hosted model by default. You can optionally choose a different model for roleplay.

There is no built-in character or personal profile. Each command starts fresh. The owner ID controls access and is never included in the assistant's prompt.

**Private by default.** Only the configured owner can spend API credit until you enable other members. LuneBot has no message listener, member tracking, profiling, analytics, database or transcript files. It uses no privileged gateway intents. There are no game systems, voice calls, speech engines or local model downloads.

| Command | What happens |
| --- | --- |
| `/chat message:Give me three names for a moon base` | Starts a fresh private chat. Set **share** to **True** to post a single answer in the channel. |
| `/rp scene:You are a lighthouse keeper. A lost airship arrives at dusk.` | Starts a fresh private scene using the RP model. |
| `/help` | Shows privacy and usage tips without calling a model. |
| `/status` | Shows the configured models and access mode to the bot owner only. No keys are shown. |

Private answers have **Continue** and **End** buttons. Use **Continue** to send another turn. A fresh slash command always starts over. [Read how temporary context works](#privacy-and-costs).

## 1. Install the bot files

Use [Python 3.12](https://www.python.org/downloads/) with pip. The commands below use Windows PowerShell. On this repository's GitHub page, choose **Code → Download ZIP**, extract it and open PowerShell in the folder containing `lunebot.py`. If you prefer Git, copy the HTTPS address under **Code**, clone it and open the same folder.

Create an isolated Python environment and a local settings file:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
notepad .env
```

Keep the editor open for the next steps. Save the file as **.env** in the same folder as `lunebot.py`. Check that Windows has not added `.txt`. The bot reads only this file. Keep real values out of `.env.example`, commits, issues, screenshots and Discord.

## 2. Connect a dedicated Discord application

1. Open the [Discord Developer Portal](https://discord.com/developers/applications), choose **New Application**, give it a name and open **Bot**. Under **Token**, use **Reset Token** and copy the new **bot token** into `DISCORD_BOT_TOKEN`. Do this only for the new app. Resetting an existing token invalidates it. Leave all privileged intents off.
2. In **Installation**, enable **Guild Install**. Use the **Discord Provided Link**. Under **Default Install Settings → Guild Install**, select the `bot` and `applications.commands` scopes. Allow **View Channels** and **Send Messages** in your test channel. Administrator permission is unnecessary. Save your changes.
3. Open the install link, select **Add to Server**, choose a server where you can manage apps and authorize it. Leave **Interactions Endpoint URL** empty. This bot receives commands over Discord's gateway.
4. In the Discord desktop app, turn on **User Settings → Advanced → Developer Mode**. Right-click **your own user** and select **Copy User ID**. Paste the digits into `OWNER_ID`. Right-click the **server icon** and select **Copy Server ID** for `DISCORD_GUILD_ID`.

The owner is a **human Discord account**. The bot ID, application ID and server ID cannot substitute for it. You do not need a client secret, OAuth redirect URL, personal Discord token or public web server.

See Discord's [application and installation guide](https://docs.discord.com/developers/quick-start/getting-started) and [instructions for copying IDs](https://support.discord.com/hc/en-us/articles/206346498-Where-can-I-find-my-User-Server-Message-ID).

## 3. Choose a hosted model

For the simplest setup, create an [OpenRouter API key](https://openrouter.ai/settings/keys), check your credit and paste the key into `OPENROUTER_API_KEY`. Leave the default chat model and both RP fields as supplied. This uses one key for both commands. Only fill in keys for providers you actually use.

| Provider setting | Where to create a key | Key field | Example model ID |
| --- | --- | --- | --- |
| `openrouter` | [OpenRouter keys](https://openrouter.ai/settings/keys) · [catalog](https://openrouter.ai/models) | `OPENROUTER_API_KEY` | [`openai/gpt-4o-mini`](https://openrouter.ai/openai/gpt-4o-mini) |
| `gemini` | [Google AI Studio](https://aistudio.google.com/apikey) · [API setup](https://ai.google.dev/gemini-api/docs/openai) | `GEMINI_API_KEY` | `gemini-helium` |
| `oathbreaker` | [Oathbreaker console](https://oathbreaker.ai/dashboard) · [catalog and prices](https://oathbreaker.ai/models) | `OATHBREAKER_API_KEY` | `oathbreaker-deepseek-v4.1-flash-1214` |

To switch chat providers, set **both** `CHAT_PROVIDER` and `CHAT_MODEL` to a matching pair from the table. Copy the exact model ID from the provider if you choose another text model. Check availability, account restrictions and pricing before use. LuneBot never silently switches to a different provider.

### Optional abliterated RP models

Oathbreaker hosts models modified to reduce refusals. Outputs can be unpredictable. Review the [provider guide](https://oathbreaker.ai/guides/abliterated-models), Discord rules and your server's audience before enabling access.

1. Sign in to the [Oathbreaker console](https://oathbreaker.ai/dashboard), check your plan or add prepaid credit, and create a dedicated API key.
2. Paste it into `OATHBREAKER_API_KEY`. Keep your normal chat settings. Replace the two empty RP lines in `.env` with:

```dotenv
RP_PROVIDER=oathbreaker
RP_MODEL=oathbreaker-deepseek-v4.1-flash-1214
```

3. Alternatively, use [`oathbreaker-glm-5.3-flash`](https://oathbreaker.ai/models/glm-5-3-flash-abliterated) if available. Restart and check `/status`. Clearing both RP fields restores the chat model for RP.

## 4. Check, register and start

Run these commands one at a time in the project folder. Stop and fix any errors before continuing.

```powershell
.\.venv\Scripts\python.exe lunebot.py --check
.\.venv\Scripts\python.exe lunebot.py --sync
.\.venv\Scripts\python.exe lunebot.py
```

- **Check** validates the local configuration without connecting. It cannot verify live tokens, model availability or credit.
- **Sync** logs in to Discord, replaces this application's server-specific commands in the selected server with the four commands above, and exits. Use a dedicated app to avoid replacing another bot's commands. Repeat only when command definitions or the target server change.
- **Start** connects without registering commands. Leave the terminal open. Look for **LuneBot connected**, then try `/help` and `/status`. Your first `/chat` or `/rp` request can cost money. Stop with **Ctrl+C**. After settings changes, run the check and start again.

To let server members use the models, set `OWNER_ONLY=false` and restart. Anyone in the configured server with permission to use these commands could spend your balance. Restrict command access in Discord's server integration settings first. The owner-only status command stays restricted.

## Privacy and costs

- Discord processes commands and replies. Private means Discord displays the response only to the person who invoked it. A shared answer can reveal details from its prompt.
- Each model request sends a short instruction and the text you submit to the chosen hosted provider. **Continue** includes at most three earlier prompt/reply pairs from that conversation. LuneBot never attaches Discord IDs, usernames, server details or unrelated channel history. Anything you type into the prompt can reach the provider.
- For private replies, LuneBot holds that limited context and the invoking user ID in memory for up to ten minutes per reply. **End**, expiry or shutdown discards the active context. Continuing consumes the previous button, even if the new request fails. Shared answers have no continuation. Ending a chat does not delete Discord messages or change a provider's retention policy.
- Check your provider's data policy and spending controls. The bot accepts one request at a time with at least three seconds between starts. This is **not a spending cap**. Prompts are limited to 1,800 characters. Replies are shortened to fit Discord.

## Troubleshooting

| Symptom | Try this |
| --- | --- |
| `py` or Python 3.12 missing | Install Python 3.12 with the Windows launcher, reopen PowerShell and run `py -3.12 --version`. |
| Discord rejects the token | Copy the dedicated app's Bot token again. If a credential leaked, revoke it at the issuer, replace it locally and restart. |
| No slash commands or missing access | Check the server ID, installation scopes, channel access and **Use Application Commands** permission. Run `--sync` once for the correct app, then start the bot. |
| Owner access denied | Copy your personal user ID again and restart. Server ownership alone does not grant bot owner access. |
| Provider HTTP 400 / 404 | Verify the exact model ID and provider pair in the provider's catalog. |
| Provider HTTP 401 / 403 / 402 / 429 | Check the selected key, model access, credit and rate limits. Avoid repeated paid retries. |
| Expired button or failed continuation | Start a new `/chat` or `/rp`. After a restart old buttons no longer have context. |

For a local test without any credentials, run `.\.venv\Scripts\python.exe -B -m unittest -v`. The tests use synthetic settings and mock external calls.
