import os
import json
import re
import asyncio
import logging
from typing import Dict, Any, List, Optional

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from .services.config_service import ConfigService
from .services.sheets_service import SheetsService
from .views.form_modal import DynamicFormModal
from .views.start_button import StartFormView

# Logging setup
logging.basicConfig(level=logging.INFO, format='[%(asctime)s] %(levelname)s: %(message)s')
logger = logging.getLogger("formbot")

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
DEFAULT_TZ = os.getenv("DEFAULT_TIMEZONE", "UTC")

intents = discord.Intents.default()
intents.members = True

bot = commands.Bot(command_prefix=commands.when_mentioned_or("!"), intents=intents)

activity = discord.Activity(type=discord.ActivityType.watching, name="/apply")

config_service = ConfigService(config_path=os.path.join(os.path.dirname(os.path.dirname(__file__)), 'config', 'forms.json'))
sheets_service = SheetsService()

# /form command group
form_group = app_commands.Group(name="form", description="Form commands")


async def _can_reload(interaction: discord.Interaction) -> bool:
    try:
        if interaction.guild is None or interaction.user is None:
            return False
        guild = interaction.guild
        user = interaction.user
        # Guild owner always allowed
        if getattr(guild, 'owner_id', None) == getattr(user, 'id', None):
            return True
        # Permissions: admin or manage_guild
        if isinstance(user, discord.Member):
            perms = user.guild_permissions
            if perms.administrator or getattr(perms, 'manage_guild', False):
                return True
            # Config-based role allowlist
            cfg = config_service.get_guild_config(guild.id)
            names = set((cfg.get('admin_roles') or []))
            ids = set((cfg.get('admin_role_ids') or []))
            for r in user.roles:
                if r.name in names or r.id in ids:
                    return True
        return False
    except Exception:
        return False


def _clean_questions_payload(raw: str) -> str:
    # Remove code fences and language tags
    s = raw.strip()
    # Strip ```json ... ``` or ``` ... ```
    if s.startswith("```") and s.endswith("```"):
        s = s[3:-3].strip()
        # Remove leading language token like 'json' if present
        if s.lower().startswith("json"):
            s = s[4:].strip()
    # Replace smart quotes with straight quotes
    s = s.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    # If extra text exists after the JSON array, cut to last closing bracket
    if "]" in s:
        last = s.rfind("]")
        if last != -1:
            s = s[: last + 1]
    return s


def _parse_questions(raw: str) -> List[Dict[str, Any]]:
    s = _clean_questions_payload(raw)
    try:
        data = json.loads(s)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON: {e.msg} at pos {e.pos}") from e
    if not isinstance(data, list):
        raise ValueError("Payload must be a JSON array of question objects")
    return data


@form_group.command(name="reload", description="Reload form configuration")
@app_commands.check(_can_reload)
async def form_reload_cmd(interaction: discord.Interaction):
    try:
        config_service.reload()
    except Exception as e:
        logger.exception("Failed to reload config: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to reload config.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to reload config.", ephemeral=True)
        return
    # Success
    if interaction.response.is_done():
        await interaction.followup.send("Config reloaded.", ephemeral=True)
    else:
        await interaction.response.send_message("Config reloaded.", ephemeral=True)


@form_group.command(name="setup_button", description="Post a Start Application button in this channel")
@app_commands.check(_can_reload)
async def form_setup_button(interaction: discord.Interaction):
    try:
        view = StartFormView(open_modal=open_form_from_button)
        await interaction.response.send_message(
            "Click the button below to start your application.",
            view=view
        )
    except Exception as e:
        logger.exception("Failed to post setup button: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to post start button.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to post start button.", ephemeral=True)


@form_group.command(name="lock_channel", description="Lock this channel for bot-only interactions (hide user messages)")
@app_commands.check(_can_reload)
async def form_lock_channel(interaction: discord.Interaction):
    channel = interaction.channel
    guild = interaction.guild
    if guild is None or not isinstance(channel, discord.TextChannel):
        if interaction.response.is_done():
            await interaction.followup.send("Run this in a server text channel.", ephemeral=True)
        else:
            await interaction.response.send_message("Run this in a server text channel.", ephemeral=True)
        return
    try:
        me = guild.me
        everyone = guild.default_role
        # Deny user messages but allow viewing and interactions
        everyone_over = channel.overwrites_for(everyone)
        everyone_over.view_channel = True
        everyone_over.read_message_history = True
        everyone_over.send_messages = False
        everyone_over.add_reactions = False
        everyone_over.create_public_threads = False
        everyone_over.create_private_threads = False
        everyone_over.send_messages_in_threads = False
        # Ensure users can still use slash commands in this channel
        try:
            everyone_over.use_application_commands = True
        except Exception:
            pass

        await channel.set_permissions(everyone, overwrite=everyone_over, reason="Lock channel for bot-only interactions")

        # Allow bot to post freely
        if me is not None:
            bot_over = channel.overwrites_for(me)
            bot_over.view_channel = True
            bot_over.read_message_history = True
            bot_over.send_messages = True
            bot_over.add_reactions = True
            bot_over.embed_links = True
            bot_over.attach_files = True
            await channel.set_permissions(me, overwrite=bot_over, reason="Allow bot to post")

        msg = "Channel locked. Users can't send messages here; they can interact with the bot and only see their own responses."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except discord.Forbidden:
        err = "I need the Manage Channels permission to change channel permissions."
        if interaction.response.is_done():
            await interaction.followup.send(err, ephemeral=True)
        else:
            await interaction.response.send_message(err, ephemeral=True)
    except Exception as e:
        logger.exception("Failed to lock channel: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to lock this channel.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to lock this channel.", ephemeral=True)


@form_group.command(name="set_dm", description="Set the confirmation DM template for this server")
@app_commands.check(_can_reload)
@app_commands.describe(message="Template using placeholders: {user_mention}, {user_name}, {guild_name}, {welcome_channel}")
async def form_set_dm(interaction: discord.Interaction, message: str):
    guild = interaction.guild
    if guild is None:
        if interaction.response.is_done():
            await interaction.followup.send("Run this in a server.", ephemeral=True)
        else:
            await interaction.response.send_message("Run this in a server.", ephemeral=True)
        return
    try:
        # Store as the primary template
        config_service.set_guild_values(guild.id, {"dm_template": message})
        tip = (
            "DM template updated. Placeholders: {user_mention}, {user_name}, {guild_name}, {welcome_channel}."
        )
        if interaction.response.is_done():
            await interaction.followup.send(tip, ephemeral=True)
        else:
            await interaction.response.send_message(tip, ephemeral=True)
    except Exception as e:
        logger.exception("Failed to update DM: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to update DM.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to update DM.", ephemeral=True)


@form_group.command(name="set_dm_template", description="Set a custom DM template with placeholders")
@app_commands.check(_can_reload)
@app_commands.describe(template="Template using placeholders: {user_mention}, {user_name}, {guild_name}, {welcome_channel}")
async def form_set_dm_template(interaction: discord.Interaction, template: str):
    guild = interaction.guild
    if guild is None:
        if interaction.response.is_done():
            await interaction.followup.send("Run this in a server.", ephemeral=True)
        else:
            await interaction.response.send_message("Run this in a server.", ephemeral=True)
        return
    try:
        config_service.set_guild_values(guild.id, {"dm_template": template})
        msg = (
            "DM template updated. Available placeholders: {user_mention}, {user_name}, {guild_name}, {welcome_channel}."
        )
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except Exception as e:
        logger.exception("Failed to set DM template: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to set DM template.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to set DM template.", ephemeral=True)


@form_group.command(name="clear_dm_template", description="Clear the custom DM template and use the default style")
@app_commands.check(_can_reload)
async def form_clear_dm_template(interaction: discord.Interaction):
    guild = interaction.guild
    if guild is None:
        if interaction.response.is_done():
            await interaction.followup.send("Run this in a server.", ephemeral=True)
        else:
            await interaction.response.send_message("Run this in a server.", ephemeral=True)
        return
    try:
        config_service.set_guild_values(guild.id, {"dm_template": ""})
        if interaction.response.is_done():
            await interaction.followup.send("Cleared DM template.", ephemeral=True)
        else:
            await interaction.response.send_message("Cleared DM template.", ephemeral=True)
    except Exception as e:
        logger.exception("Failed to clear DM template: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to clear DM template.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to clear DM template.", ephemeral=True)

@form_group.command(name="set_questions_json", description="Replace form questions with a JSON array (max 5)")
@app_commands.check(_can_reload)
@app_commands.describe(payload="JSON array of questions: [{label, style: short|paragraph, required: true|false}]")
async def form_set_questions_json(interaction: discord.Interaction, payload: str):
    guild = interaction.guild
    if guild is None:
        if interaction.response.is_done():
            await interaction.followup.send("Run this in a server.", ephemeral=True)
        else:
            await interaction.response.send_message("Run this in a server.", ephemeral=True)
        return
    try:
        data = _parse_questions(payload)
        config_service.set_guild_questions(guild.id, data)
        qlen = len(config_service.get_guild_config(guild.id).get('questions', []))
        msg = f"Questions updated. {qlen} question(s) active (max 5)."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except Exception as e:
        logger.exception("Failed to set questions: %s", e)
        tip = (
            "Make sure it's a JSON array like: "
            "[{\"label\":\"Name\",\"style\":\"short\",\"required\":true}] "
            "You can also wrap it in ```json code fences```; we'll strip them."
        )
        if interaction.response.is_done():
            await interaction.followup.send(f"Failed to set questions. {tip}", ephemeral=True)
        else:
            await interaction.response.send_message(f"Failed to set questions. {tip}", ephemeral=True)


@form_group.command(name="add_question", description="Add a single question (max 5)")
@app_commands.check(_can_reload)
@app_commands.describe(label="Prompt shown to the user", style="short or paragraph", required="Is this field required?")
async def form_add_question(interaction: discord.Interaction, label: str, style: str = "short", required: bool = True):
    guild = interaction.guild
    if guild is None:
        if interaction.response.is_done():
            await interaction.followup.send("Run this in a server.", ephemeral=True)
        else:
            await interaction.response.send_message("Run this in a server.", ephemeral=True)
        return
    try:
        style_norm = 'paragraph' if style.lower() == 'paragraph' else 'short'
        cfg = config_service.get_guild_config(guild.id)
        current = list(cfg.get('questions', []))
        if len(current) >= 5:
            msg = "You already have 5 questions. Use /form set_questions_json to replace them."
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
            return
        current.append({"label": label, "style": style_norm, "required": bool(required)})
        config_service.set_guild_questions(guild.id, current)
        if interaction.response.is_done():
            await interaction.followup.send(f"Added question: {label}", ephemeral=True)
        else:
            await interaction.response.send_message(f"Added question: {label}", ephemeral=True)
    except Exception as e:
        logger.exception("Failed to add question: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to add question.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to add question.", ephemeral=True)


@form_group.command(name="clear_questions", description="Remove all questions for this server")
@app_commands.check(_can_reload)
async def form_clear_questions(interaction: discord.Interaction):
    guild = interaction.guild
    if guild is None:
        if interaction.response.is_done():
            await interaction.followup.send("Run this in a server.", ephemeral=True)
        else:
            await interaction.response.send_message("Run this in a server.", ephemeral=True)
        return
    try:
        config_service.set_guild_questions(guild.id, [])
        if interaction.response.is_done():
            await interaction.followup.send("Cleared all questions.", ephemeral=True)
        else:
            await interaction.response.send_message("Cleared all questions.", ephemeral=True)
    except Exception as e:
        logger.exception("Failed to clear questions: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to clear questions.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to clear questions.", ephemeral=True)


@form_group.command(name="set_questions_file", description="Replace questions from an uploaded JSON file")
@app_commands.check(_can_reload)
@app_commands.describe(file="A .json file containing a JSON array of question objects")
async def form_set_questions_file(interaction: discord.Interaction, file: discord.Attachment):
    guild = interaction.guild
    if guild is None:
        if interaction.response.is_done():
            await interaction.followup.send("Run this in a server.", ephemeral=True)
        else:
            await interaction.response.send_message("Run this in a server.", ephemeral=True)
        return
    try:
        if not file.filename.lower().endswith('.json'):
            raise ValueError("Please upload a .json file")
        content_bytes = await file.read()
        text = content_bytes.decode('utf-8', errors='replace')
        data = _parse_questions(text)
        config_service.set_guild_questions(guild.id, data)
        qlen = len(config_service.get_guild_config(guild.id).get('questions', []))
        msg = f"Questions updated from file. {qlen} question(s) active (max 5)."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except Exception as e:
        logger.exception("Failed to set questions from file: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to set questions from file.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to set questions from file.", ephemeral=True)


@form_group.command(name="show", description="Show the current form settings for this server")
@app_commands.check(_can_reload)
async def form_show(interaction: discord.Interaction):
    guild = interaction.guild
    if guild is None:
        if interaction.response.is_done():
            await interaction.followup.send("Run this in a server.", ephemeral=True)
        else:
            await interaction.response.send_message("Run this in a server.", ephemeral=True)
        return
    try:
        cfg = config_service.get_guild_config(guild.id)
        questions = cfg.get('questions', [])
        confirmation_dm = str(cfg.get('confirmation_dm') or '')
        dm_preview = (confirmation_dm[:1000] + ('…' if len(confirmation_dm) > 1000 else '')) or '—'

        embed = discord.Embed(title=f"Form settings for {guild.name}", color=discord.Color.blurple())
        embed.add_field(name="Questions", value=f"{len(questions)} configured (max 5)", inline=False)
        for idx, q in enumerate(questions, start=1):
            label = q.get('label', '—')
            style = q.get('style', 'short')
            req = 'yes' if q.get('required', False) else 'no'
            embed.add_field(name=f"{idx}. {label}", value=f"style: {style}, required: {req}", inline=False)

        # Other key settings
        member_role = cfg.get('member_role') or 'member'
        unverified_role = cfg.get('unverified_role') or 'unverified'
        start_label = cfg.get('start_button_label') or 'Start Application'
        welcome_channel = cfg.get('welcome_channel') or '—'
        announce_channel = cfg.get('announce_channel') or '—'
        public_post_answers = bool(cfg.get('public_post_answers', True))
        dm_post_answers = bool(cfg.get('dm_post_answers', True))

        embed.add_field(name="Member role", value=str(member_role), inline=True)
        embed.add_field(name="Unverified role", value=str(unverified_role), inline=True)
        embed.add_field(name="Start button label", value=str(start_label), inline=True)
        embed.add_field(name="Welcome channel", value=str(welcome_channel), inline=True)
        embed.add_field(name="Announce channel", value=str(announce_channel), inline=True)
        embed.add_field(name="Post answers: public/DM", value=f"{public_post_answers}/{dm_post_answers}", inline=True)
        embed.add_field(name="Confirmation DM (preview)", value=dm_preview, inline=False)

        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)
    except Exception as e:
        logger.exception("Failed to show config: %s", e)
        if interaction.response.is_done():
            await interaction.followup.send("Failed to show form settings.", ephemeral=True)
        else:
            await interaction.response.send_message("Failed to show form settings.", ephemeral=True)


group_added = False
form_cog_ref: Optional["FormCommands"] = None


async def open_form_from_button(interaction: discord.Interaction):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Use this in a server.", ephemeral=True)
        return
    cfg = config_service.get_guild_config(guild.id)
    questions = cfg.get('questions', [])
    sheet_id = cfg.get('sheet_id')
    if not questions:
        await interaction.response.send_message("No form configured for this server.", ephemeral=True)
        return
    if not sheet_id:
        await interaction.response.send_message("Sheet ID not configured for this server.", ephemeral=True)
        return
    if form_cog_ref is None:
        await interaction.response.send_message("Bot not ready. Try again shortly.", ephemeral=True)
        return
    modal = DynamicFormModal(title="Application Form", questions=questions, on_submit=form_cog_ref.handle_form_submit)
    await interaction.response.send_modal(modal)


@bot.event
async def on_ready():
    try:
        global group_added
        if not group_added:
            try:
                bot.tree.add_command(form_group)
                group_added = True
            except Exception:
                # Ignore if already registered
                pass
        # Register persistent view for the start button with label from default config
        default_cfg = config_service.get_guild_config(0)  # use default
        btn_label = default_cfg.get('start_button_label') or "Start Application"
        bot.add_view(StartFormView(open_modal=open_form_from_button, label=btn_label))
        # Global sync (can take time to propagate)
        await bot.tree.sync()
        # Also sync per-guild for immediate availability
        for g in list(bot.guilds):
            try:
                await bot.tree.sync(guild=g)
            except Exception as e:
                logger.warning("Guild sync failed for %s (%s): %s", g.name, g.id, e)
        await bot.change_presence(status=discord.Status.online, activity=activity)
        if bot.user is not None:
            logger.info(f"Logged in as {bot.user} (ID: {bot.user.id})")
        else:
            logger.info("Logged in (bot user unknown)")
        logger.info("Slash commands synced.")
    except Exception as e:
        logger.exception("Error during on_ready: %s", e)


async def ensure_sheet_for_guild(guild: discord.Guild) -> Optional[str]:
    cfg = config_service.get_guild_config(guild.id)
    sheet_id = cfg.get('sheet_id')
    if not sheet_id:
        logger.warning(f"No sheet_id configured for guild {guild.name} ({guild.id}).")
        return None
    # Ensure header row exists
    try:
        await sheets_service.ensure_header(sheet_id, ["Timestamp", "Guild ID", "User ID", "Username"] + [q['label'] for q in cfg.get('questions', [])])
    except Exception:
        logger.exception("Failed to ensure header for sheet %s", sheet_id)
    return sheet_id


class FormCommands(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="apply", description="Open the application form")
    async def apply(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
            return
        cfg = config_service.get_guild_config(guild.id)
        questions = cfg.get('questions', [])
        if not questions:
            await interaction.response.send_message("No form configured for this server.", ephemeral=True)
            return

        sheet_id = cfg.get('sheet_id')
        if not sheet_id:
            await interaction.response.send_message("Sheet ID not configured for this server.", ephemeral=True)
            return

        modal = DynamicFormModal(title="Application Form", questions=questions, on_submit=self.handle_form_submit)
        await interaction.response.send_modal(modal)

    async def handle_form_submit(self, interaction: discord.Interaction, answers: Dict[str, str]):
        guild = interaction.guild
        assert guild is not None
        user = interaction.user
        cfg = config_service.get_guild_config(guild.id)
        sheet_id = cfg.get('sheet_id')
        tz = DEFAULT_TZ
        try:
            if not sheet_id:
                await interaction.followup.send("Sheet ID not configured for this server.", ephemeral=True)
                return
            # Ensure header exists and in the right order
            headers = ["Timestamp", "Guild ID", "User ID", "Username"] + [q['label'] for q in cfg.get('questions', [])]
            await sheets_service.ensure_header(sheet_id, headers)
            await sheets_service.append_submission(sheet_id, guild, user, answers, tz)
        except Exception as e:
            logger.exception("Failed to write submission: %s", e)
            await interaction.followup.send("Submission save failed. Please contact an admin.", ephemeral=True)
            return

        # Roles update
        try:
            member_role_name = cfg.get('member_role', 'member')
            unverified_role_name = cfg.get('unverified_role', 'unverified')
            member_role = discord.utils.get(guild.roles, name=member_role_name)
            unverified_role = discord.utils.get(guild.roles, name=unverified_role_name)
            if member_role and isinstance(user, discord.Member):
                await user.add_roles(member_role, reason="Form submitted")
            if unverified_role and isinstance(user, discord.Member):
                await user.remove_roles(unverified_role, reason="Form submitted")
        except discord.Forbidden:
            logger.warning("Missing permissions to modify roles in guild %s", guild.id)
        except Exception:
            logger.exception("Error updating roles")

        # Send confirmation DM with optional answers embed
        try:
            welcome_channel_name = cfg.get('welcome_channel')
            dm_post_answers = bool(cfg.get('dm_post_answers', True))

            # Build DM content, allowing a fully custom template if provided
            class _SafeDict(dict):
                def __missing__(self, key):
                    return ""

            dm_template = cfg.get('dm_template')
            content: str
            if isinstance(dm_template, str) and dm_template.strip():
                # Prepare placeholders
                values = _SafeDict(
                    user_mention=getattr(user, 'mention', str(user)),
                    user_name=getattr(user, 'display_name', str(user)),
                    guild_name=getattr(guild, 'name', 'this server'),
                    welcome_channel=(f"#{welcome_channel_name}" if welcome_channel_name else "")
                )
                try:
                    content = dm_template.format_map(values)
                except Exception:
                    # Fallback to default style if formatting fails
                    content = f"🎉 Thanks for filling out the form {user.mention}!\nYou now have access to {guild.name}’s Discord Server 🥳"
            else:
                # Default style header + optional tail + optional custom text
                header = f"🎉 Thanks for filling out the form {user.mention}!\nYou now have access to {guild.name}’s Discord Server 🥳"
                tail = ""
                if welcome_channel_name:
                    tail = f"\n\nTake a look around, say hi in #{welcome_channel_name}, and get ready for exclusive updates, drops, and perks!"
                dm_text = cfg.get('confirmation_dm')
                if dm_text:
                    tail = (tail + "\n\n" + dm_text) if tail else ("\n\n" + dm_text)
                content = header + tail

            embed: Optional[discord.Embed] = None
            if dm_post_answers:
                embed = discord.Embed(color=discord.Color.blurple())
                try:
                    if isinstance(user, discord.Member):
                        embed.set_author(name=user.display_name, icon_url=user.display_avatar.url)
                    else:
                        embed.set_author(name=str(user))
                except Exception:
                    embed.set_author(name=str(user))
                for q in cfg.get('questions', []):
                    label = q.get('label')
                    if not label:
                        continue
                    val = answers.get(label, '').strip() or "—"
                    embed.add_field(name=label, value=val, inline=False)
                embed.set_footer(text="Successfully submitted form")

            if isinstance(user, discord.Member):
                if embed is not None:
                    await user.send(content=content, embed=embed)
                else:
                    await user.send(content=content)
        except discord.Forbidden:
            logger.info("User has DMs closed; skipping confirmation DM.")
        except Exception:
            logger.exception("Failed sending confirmation DM")

        # Public announcement with answers (configurable). Only post if announce_channel is set.
        try:
            announce_channel_name = cfg.get('announce_channel')  # channel name to post in
            if announce_channel_name:
                welcome_channel_name = cfg.get('welcome_channel')    # channel name to mention for next steps
                public_post_answers = bool(cfg.get('public_post_answers', True))

                announce_channel: Optional[discord.abc.MessageableChannel] = None
                if isinstance(guild, discord.Guild):
                    announce_channel = discord.utils.get(guild.text_channels, name=announce_channel_name)

                # Build content
                header = f"🎉 Thanks for filling out the form {user.mention}!\nYou now have access to {guild.name}’s Discord Server 🥳"
                tail = ""
                if welcome_channel_name and isinstance(guild, discord.Guild):
                    wc = discord.utils.get(guild.text_channels, name=welcome_channel_name)
                    if wc:
                        tail = f"\n\nTake a look around, say hi in {wc.mention}, and get ready for exclusive updates, drops, and perks!"

                embed: Optional[discord.Embed] = None
                if public_post_answers and isinstance(guild, discord.Guild):
                    embed = discord.Embed(color=discord.Color.blurple())
                    # Author block with user
                    try:
                        if isinstance(user, discord.Member):
                            embed.set_author(name=user.display_name, icon_url=user.display_avatar.url)
                        else:
                            embed.set_author(name=str(user))
                    except Exception:
                        embed.set_author(name=str(user))
                    # Add fields for each answer
                    for q in cfg.get('questions', []):
                        label = q.get('label')
                        if not label:
                            continue
                        val = answers.get(label, '').strip() or "—"
                        embed.add_field(name=label, value=val, inline=False)
                    embed.set_footer(text="Successfully submitted form")

                if announce_channel:
                    if embed is not None:
                        await announce_channel.send(content=header + tail, embed=embed)
                    else:
                        await announce_channel.send(content=header + tail)
        except discord.Forbidden:
            logger.warning("Missing permissions to post announcement in guild %s", guild.id)
        except Exception:
            logger.exception("Failed to post public announcement")

        await interaction.followup.send("Thanks! Your application has been submitted.", ephemeral=True)

    # form reload moved to /form reload group command

    # No extra binding required; command is registered via add_cog


async def main():
    global form_cog_ref
    form_cog_ref = FormCommands(bot)
    await bot.add_cog(form_cog_ref)
    async with bot:
        assert DISCORD_TOKEN is not None
        await bot.start(DISCORD_TOKEN)


@bot.event
async def on_member_join(member: discord.Member):
    try:
        cfg = config_service.get_guild_config(member.guild.id)
        unverified_role_name = cfg.get('unverified_role', 'unverified')
        role = discord.utils.get(member.guild.roles, name=unverified_role_name)
        if role:
            await member.add_roles(role, reason="Auto assign unverified on join")
    except discord.Forbidden:
        logger.warning("Missing permissions to add unverified role in guild %s", member.guild.id)
    except Exception:
        logger.exception("Error in on_member_join handler")


@bot.event
async def on_guild_join(guild: discord.Guild):
    # Ensure commands appear immediately when the bot is added
    try:
        await bot.tree.sync(guild=guild)
        logger.info("Synced commands for new guild: %s (%s)", guild.name, guild.id)
    except Exception as e:
        logger.warning("Failed to sync commands for new guild %s (%s): %s", guild.name, guild.id, e)


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: Exception):
    try:
        # Handle permission-related check failures gracefully
        if isinstance(error, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            msg = (
                "You don't have permission to run this command. "
                "Server Owner, users with Manage Server, or roles listed in admin_roles/admin_role_ids may run it."
            )
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
            return

        # Log and notify for other unexpected errors
        logger.exception("App command error: %s", error)
        if not interaction.response.is_done():
            await interaction.response.send_message("Something went wrong handling this command.", ephemeral=True)
        else:
            await interaction.followup.send("Something went wrong handling this command.", ephemeral=True)
    except Exception:
        # Last-resort: avoid raising further
        logger.exception("Failed to handle app command error")

if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise SystemExit("DISCORD_TOKEN not set. Create a .env file with DISCORD_TOKEN.")
    asyncio.run(main())
