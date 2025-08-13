# Discord Form Bot (Python)

A multi-guild Discord bot that presents configurable form questions, sends responses to Google Sheets, and auto-updates roles (removes `unverified`, adds `member`) upon successful submission.

- Multi-server ready: per-guild config (JSON)
- Update forms and DM message live via admin slash commands (no restart needed)
- Google Sheets integration via Service Account
- Slash commands and a modal-based form UI

## Features
- Join flow: on member join, bot auto-assigns `unverified` role (configurable)
- Start-here button: authorized admins can post a persistent "Start Application" button
- `/apply` opens a modal form with your configured questions (alternative to the button)
- Responses are written to a Google Sheet per guild (sheet IDs in config)
- Role automation: remove `unverified` role, add `member` role on submit
- Confirmation DM to the user after submission (customizable)
- Channel locking: make a channel bot-only (users can’t send messages and only see their own ephemeral interactions)
- Admin commands to change questions/DM text at runtime and persist to `config/forms.json`
  - Note: Discord modals support up to 5 text inputs per form.

## Quickstart

### 1) Create a Discord Application & Bot
1. Go to https://discord.com/developers/applications
2. Create Application > Bot > Reset Token (copy it)
3. Privileged Gateway Intents: enable Server Members Intent, Message Content not required
4. OAuth2 > URL Generator: scopes `bot applications.commands`, permissions: `Manage Roles`, `Manage Channels`, `Send Messages`, `Use Slash Commands`, `Read Message History`
5. Invite the bot to your servers

### 2) Google Cloud: Service Account + Sheets API
1. Create a Google Cloud project
2. Enable Google Sheets API
3. Create Service Account and a JSON key file (download it)
4. Share your target Google Sheet with the service account email (Editor)

### 3) Project Setup

Create a `.env` in the project root with:

```
DISCORD_TOKEN=your-bot-token
GOOGLE_CREDENTIALS_PATH=service_account.json
DEFAULT_TIMEZONE=UTC
```

Place your service account JSON at the path you set.

### 4) Configure Forms and Guild Settings
Edit `config/forms.json`:

```
{
  "default": {
    "sheet_id": "<google-sheet-id>",
    "member_role": "member",
    "unverified_role": "unverified",
    "start_button_label": "Start Application",
    "welcome_channel": "main-chat",
    "announce_channel": "",               
    "public_post_answers": true,
    "dm_post_answers": true,
    "confirmation_dm": "Thanks! Your application has been received and your access has been updated.",
    "questions": [
      { "label": "Full Name", "style": "short", "required": true },
      { "label": "Email", "style": "short", "required": true },
      { "label": "About You", "style": "paragraph", "required": false }
    ]
  },
  "guilds": {
    "<guild_id>": {
      "sheet_id": "<sheet-id-for-this-guild>",
      "member_role": "Member",
      "unverified_role": "Unverified",
      "admin_roles": ["Managers", "Mods"],
      "admin_role_ids": ["123456789012345678"],
      "questions": [
        { "label": "IGN", "style": "short", "required": true },
        { "label": "Age", "style": "short", "required": true }
      ]
    }
  }
}
```

- `style`: `short` or `paragraph`
- Use the `default` block for fallback values across all guilds.
- Override per guild with its ID (Enable Developer Mode in Discord to copy the server ID).
- Discord modals allow at most 5 inputs; if you list more, only the first 5 are shown. For longer forms, split into multiple steps (future enhancement).
- `announce_channel`: leave empty to keep submission confirmations private in DMs only. Set to a channel name to also post in public.
- `dm_post_answers` / `public_post_answers`: whether to include the answers embed in the DM/public post respectively.
- `admin_roles` / `admin_role_ids`: users with these roles can run admin commands without full Administrator.

### 5) Install and Run

Windows PowerShell:

```
python -m venv .venv
.\.venv\Scripts\Activate.ps1
# optional: upgrade pip if needed
python -m pip install -U pip
pip install -r requirements.txt
python -m src.main
```

### 6) Commands
- User
  - `/apply` — open the configured form (modal)

- Admin/Authorized (Owner, Manage Server, or roles in `admin_roles`/`admin_role_ids`)
  - `/form setup_button` — post a persistent "Start Application" button in the current channel
  - `/form lock_channel` — make the current channel bot-only: users can see and interact (slash commands/buttons), but cannot send messages or reactions; interactions are ephemeral
  - `/form reload` — reload `config/forms.json` from disk (useful after manual edits)
  - `/form set_dm message:<text>` — set the confirmation DM template for this guild
    - Placeholders: `{user_mention}`, `{user_name}`, `{guild_name}`, `{welcome_channel}`
    - Example (matches your desired format):
      ```
      /form set_dm message: 🎉 Thanks for filling out the form {user_mention}!
      You now have access to {guild_name}’s Discord Server 🥳

      Take a look around, say hi in {welcome_channel}, and get ready for exclusive updates, drops, and perks!
      ```
      - Tip: If your client doesn’t accept newlines in the slash field, use \n escapes:
        ```
        /form set_dm message: 🎉 Thanks for filling out the form {user_mention}!\nYou now have access to {guild_name}’s Discord Server 🥳\n\nTake a look around, say hi in {welcome_channel}, and get ready for exclusive updates, drops, and perks!
        ```
  - `/form clear_dm_template` — clear the custom DM template and return to default style
  - `/form set_questions_json payload:<json>` — replace all questions with a JSON array (max 5)
    - Tip: You can paste JSON with ```json code fences```; the bot strips the fences before parsing.
    - Example payload:
      ```json
      [
        {"label":"Full Name","style":"short","required":true},
        {"label":"About You","style":"paragraph","required":false}
      ]
      ```
  - `/form set_questions_file file:<.json>` — upload a .json file that contains the questions array
  - `/form add_question label:<text> style:<short|paragraph> required:<true|false>` — add a single question (up to 5)
  - `/form clear_questions` — remove all questions
  - `/form show` — show an ephemeral preview of current settings/questions

To follow the requested flow:
1. Ensure your server has roles named to match `unverified` and `member` (or change names in config).
2. Optionally run `/form lock_channel` in your `#start-here` channel so only the bot can post there.
3. Use `/form setup_button` in your `#start-here` channel to drop the button.
4. New users will be auto-assigned `unverified` on join.
5. Users click the button or run `/apply`, submit the form, the bot saves to Google Sheets, removes `unverified`, adds `member`, and sends a confirmation DM (customizable).

## Notes
- Role changes require the bot's role to be above the target roles in the role hierarchy.
- Ensure the bot has Manage Roles permission.
- For multiple guilds, add each guild's settings under `guilds`.
- The start button is persistent (survives restarts) via a custom_id; keep its label in `config/forms.json`.

## Troubleshooting
- If sheets writes fail, confirm the service account has access to the sheet.
- If slash commands don't show:
  - Type `/` and select from the autocomplete (don’t send plain text).
  - Ensure the bot has the `Use Application Commands` permission in the channel.
  - The bot syncs globally and per-guild on startup; try reinviting if scopes changed; allow up to ~1 minute to propagate.
- If role changes fail, check hierarchy and guild config role names.
- If a command says you lack permission, add your staff role name/ID to `admin_roles`/`admin_role_ids` in `config/forms.json` or grant Manage Server.
- Channel lock requires the bot to have `Manage Channels` permission.

## Data written to Google Sheets
- Header row is ensured: `Timestamp`, `Guild ID`, `User ID`, `Username`, followed by your question labels.
- Each submission appends a row with values aligned to the header.

## Security and permissions
- The bot needs: `Manage Roles`, `Manage Channels`, `Send Messages`, `Use Application Commands`, `Read Message History`.
- Admin commands are guarded by a relaxed check: Server Owner, users with `Manage Server`, or those having roles listed in `admin_roles`/`admin_role_ids` in the config.
