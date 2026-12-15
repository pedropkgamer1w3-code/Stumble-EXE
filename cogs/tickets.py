from __future__ import annotations

import io
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands


# ============================================================
# TICKET SYSTEM CONFIGURATION
# Edit the Discord IDs and questions below to match your server.
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_PATH = BASE_DIR / "tickets.sqlite3"

# Discord IDs. Use an empty set to disable the support-role system.
TICKET_CATEGORY_ID = 1581391159656325300
SUPPORT_ROLE_IDS = {
    1580700738076545164,
    1580696651159576577,
    1580696656435744798,
    1580696652656934972,
    1580700752601554966,
}
LOG_CHANNEL_ID = 1580696826078564524

# Roles that can be called as supervisors using the "Call Supervisor" button.
# Entries with role_id = 0 are ignored.
SUPERIOR_ROLES = [
    {"label": "Co-Owner", "role_id": 1580700738076545164, "description": "Call the Co-Owner."},
    {"label": "Manager", "role_id": 0, "description": "Call a Manager."},
    {"label": "Director", "role_id": 0, "description": "Call the Director."},
]

# Dark red embed color.
EMBED_COLOR = 0x640D14

# Mention configured support roles when a ticket is created.
MENTION_SUPPORT_ROLES = True

# Panel emojis. Supports Unicode and custom Discord emojis.
# Example custom emoji: "<:emoji_name:123456789012345678>"
PANEL_EMOJIS = {
    "panel": "🎫",
    "support": "❓",
    "report": "🚨",
    "partnership": "🤝",
    "other": "📩",
}

# Ticket types and channel name prefixes.
# Channel format: prefix-username-incremental_number.
TICKET_TYPES = {
    "support": {
        "label": "Question / Support",
        "description": "Get help, ask questions, or report an issue.",
        "channel_prefix": "support",
    },
    "report": {
        "label": "Report",
        "description": "Report a user or an incident.",
        "channel_prefix": "report",
    },
    "partnership": {
        "label": "Partnership",
        "description": "Discuss a potential partnership.",
        "channel_prefix": "partnership",
    },
    "other": {
        "label": "Other Requests",
        "description": "Any other type of request.",
        "channel_prefix": "other",
    },
}

# EDITABLE FORMS.
# Each ticket type can have 1 to 5 questions (Discord modal limit).
# style: "paragraph" for long answers or "short" for short answers.
FORM_QUESTIONS = {
    "support": [
        {
            "label": "What do you need help with?",
            "placeholder": "Explain what happened or what you need help with...",
            "style": "paragraph",
            "required": True,
        },
        {
            "label": "What have you tried so far?",
            "placeholder": "Tell us what you have already tried (optional).",
            "style": "paragraph",
            "required": False,
        },
    ],
    "report": [
        {
            "label": "Who are you reporting?",
            "placeholder": "Provide the username and, if possible, the user ID.",
            "style": "short",
            "required": True,
        },
        {
            "label": "What happened?",
            "placeholder": "Describe the situation and include evidence if available.",
            "style": "paragraph",
            "required": True,
        },
    ],
    "partnership": [
        {
            "label": "What is your project called?",
            "placeholder": "Server, project, or organization name.",
            "style": "short",
            "required": True,
        },
        {
            "label": "Describe your proposal",
            "placeholder": "Explain what the partnership would look like.",
            "style": "paragraph",
            "required": True,
        },
    ],
    "other": [
        {
            "label": "How can we help you?",
            "placeholder": "Describe the reason for contacting the team.",
            "style": "paragraph",
            "required": True,
        },
    ],
}


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def parse_emoji(value: str | None) -> discord.PartialEmoji | str | None:
    if not value:
        return None
    if value.startswith("<") and value.endswith(">"):
        try:
            return discord.PartialEmoji.from_str(value)
        except (TypeError, ValueError):
            return None
    return value


def topic_data(channel: discord.TextChannel) -> dict[str, str]:
    data: dict[str, str] = {}
    if not channel.topic:
        return data
    for part in channel.topic.split(";"):
        if "=" in part:
            key, value = part.split("=", 1)
            data[key.strip()] = value.strip()
    return data


def build_topic(data: dict[str, str]) -> str:
    # Discord channel topics have a 1,024-character limit.
    return ";".join(f"{key}={value}" for key, value in data.items())[:1024]


def safe_username(username: str) -> str:
    normalized = unicodedata.normalize("NFKD", username)
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9-]+", "-", ascii_name).strip("-")
    return (slug or "user")[:24]


def next_ticket_number() -> int:
    """Return a globally increasing number that persists across bot restarts."""
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS ticket_counter "
            "(id INTEGER PRIMARY KEY CHECK (id = 1), value INTEGER NOT NULL)"
        )
        connection.execute(
            "INSERT OR IGNORE INTO ticket_counter (id, value) VALUES (1, 0)"
        )
        connection.execute("UPDATE ticket_counter SET value = value + 1 WHERE id = 1")
        row = connection.execute(
            "SELECT value FROM ticket_counter WHERE id = 1"
        ).fetchone()
        return int(row[0])


def claim_ticket_atomic(channel_id: int, staff_id: int) -> int:
    """Register the first staff member to claim a ticket and return the winner's ID."""
    with sqlite3.connect(DATABASE_PATH, timeout=15) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS ticket_claims "
            "(channel_id INTEGER PRIMARY KEY, staff_id INTEGER NOT NULL)"
        )
        connection.execute(
            "INSERT OR IGNORE INTO ticket_claims (channel_id, staff_id) VALUES (?, ?)",
            (channel_id, staff_id),
        )
        row = connection.execute(
            "SELECT staff_id FROM ticket_claims WHERE channel_id = ?",
            (channel_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Could not register the ticket assignee.")
        return int(row[0])


def release_ticket_claim(channel_id: int, staff_id: int) -> None:
    """Release a claim if configuring channel permissions fails."""
    with sqlite3.connect(DATABASE_PATH, timeout=15) as connection:
        connection.execute(
            "DELETE FROM ticket_claims WHERE channel_id = ? AND staff_id = ?",
            (channel_id, staff_id),
        )


# ============================================================
# TICKET OPENING MODAL
# ============================================================
class TicketFormModal(discord.ui.Modal):
    def __init__(self, cog: "Tickets", ticket_type: str) -> None:
        config = TICKET_TYPES[ticket_type]
        super().__init__(
            title=f"Open Ticket • {config['label']}"[:45],
            timeout=300,
        )
        self.cog = cog
        self.ticket_type = ticket_type
        self.form_inputs: list[tuple[str, discord.ui.TextInput]] = []

        questions = FORM_QUESTIONS.get(ticket_type, FORM_QUESTIONS["other"])
        if not 1 <= len(questions) <= 5:
            raise ValueError(
                f"The '{ticket_type}' form must contain between 1 and 5 questions."
            )

        for index, question in enumerate(questions):
            style = (
                discord.TextStyle.paragraph
                if question.get("style", "short").lower() == "paragraph"
                else discord.TextStyle.short
            )
            text_input = discord.ui.TextInput(
                label=question["label"][:45],
                placeholder=question.get("placeholder", "")[:100] or None,
                style=style,
                required=bool(question.get("required", True)),
                max_length=max(1, min(int(question.get("max_length", 1000)), 4000)),
                custom_id=f"ticket_form:{ticket_type}:{index}",
            )
            self.form_inputs.append((question["label"], text_input))
            self.add_item(text_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        answers = [
            (label, text_input.value.strip() or "Not provided")
            for label, text_input in self.form_inputs
        ]
        await self.cog.create_ticket(interaction, self.ticket_type, answers)


class TicketSelect(discord.ui.Select):
    def __init__(self, cog: "Tickets") -> None:
        self.cog = cog
        options: list[discord.SelectOption] = []
        for key, config in TICKET_TYPES.items():
            options.append(
                discord.SelectOption(
                    label=config["label"][:100],
                    description=config["description"][:100],
                    emoji=parse_emoji(PANEL_EMOJIS.get(key)),
                    value=key,
                )
            )

        super().__init__(
            placeholder="Select a ticket category...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="tickets:select_type",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        ticket_type = self.values[0]
        legacy_values = {
            "duvida": "support",
            "denuncia": "report",
            "parceria": "partnership",
            "outros": "other",
        }
        ticket_type = legacy_values.get(ticket_type, ticket_type)
        await interaction.response.send_modal(
            TicketFormModal(self.cog, ticket_type)
        )


class TicketPanelView(discord.ui.View):
    def __init__(self, cog: "Tickets") -> None:
        super().__init__(timeout=None)
        self.add_item(TicketSelect(cog))


# ============================================================
# SUPERVISOR ROLE SELECTION MENU
# ============================================================
class SuperiorRoleSelect(discord.ui.Select):
    def __init__(self, cog: "Tickets", roles: list[dict[str, Any]]) -> None:
        self.cog = cog
        self.allowed_role_ids = {int(item["role_id"]) for item in roles}
        options = [
            discord.SelectOption(
                label=item["label"][:100],
                description=item.get("description", "Call this role.")[:100],
                value=str(int(item["role_id"])),
            )
            for item in roles
        ]
        super().__init__(
            placeholder="Which supervisor role would you like to call?",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="tickets:call_superior_select",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel) or interaction.guild is None:
            await interaction.response.send_message(
                "This channel does not appear to be a ticket.", ephemeral=True
            )
            return

        data = topic_data(channel)
        if "ticket_owner" not in data or data.get("ticket_status", "open") != "open":
            await interaction.response.send_message(
                "This ticket is not open.", ephemeral=True
            )
            return
        if data.get("ticket_staff", "0") != str(interaction.user.id):
            await interaction.response.send_message(
                "Only the staff member assigned to this ticket can call a supervisor.",
                ephemeral=True,
            )
            return

        role_id = int(self.values[0])
        if role_id not in self.allowed_role_ids:
            await interaction.response.send_message(
                "Invalid role. Please check the configuration in the code.", ephemeral=True
            )
            return

        role = interaction.guild.get_role(role_id)
        if role is None:
            await interaction.response.send_message(
                "I could not find that role in this server.", ephemeral=True
            )
            return

        called_roles = {
            int(value)
            for value in data.get("ticket_superiors", "").split(",")
            if value.isdigit()
        }
        await interaction.response.defer(thinking=True)
        try:
            await channel.set_permissions(
                role,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            )
            called_roles.add(role.id)
            data["ticket_superiors"] = ",".join(
                str(value) for value in sorted(called_roles)
            )
            await channel.edit(topic=build_topic(data))
            await interaction.followup.send(
                f"{role.mention}, {interaction.user.mention} has requested your help "
                f"in this ticket: {channel.mention}.",
                allowed_mentions=discord.AllowedMentions(roles=True, users=True),
            )
            await self.cog.log_event(
                interaction.guild,
                "Supervisor Called",
                f"{interaction.user.mention} called {role.mention} in {channel.mention}.",
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "I do not have permission to grant this role access to the ticket.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            await interaction.followup.send(
                "Discord returned an error while granting the supervisor access.",
                ephemeral=True,
            )
            print(f"[SUPERVISOR CALL ERROR] {type(error).__name__}: {error}")


class SuperiorRoleView(discord.ui.View):
    def __init__(self, cog: "Tickets", roles: list[dict[str, Any]]) -> None:
        super().__init__(timeout=90)
        self.add_item(SuperiorRoleSelect(cog, roles))


# ============================================================
# TICKET CONTROL BUTTONS
# ============================================================
class TicketControlView(discord.ui.View):
    def __init__(self, cog: "Tickets") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="Claim Ticket",
        emoji="🧑‍💻",
        style=discord.ButtonStyle.primary,
        custom_id="tickets:take:v2",
    )
    async def take_ticket(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        channel = interaction.channel
        if not self.cog.is_staff(interaction.user):
            await interaction.response.send_message(
                "Only support staff members can claim tickets.", ephemeral=True
            )
            return
        if (
            not isinstance(channel, discord.TextChannel)
            or "ticket_owner" not in topic_data(channel)
        ):
            await interaction.response.send_message(
                "This channel does not appear to be a ticket.", ephemeral=True
            )
            return

        data = topic_data(channel)
        if data.get("ticket_status", "open") != "open":
            await interaction.response.send_message(
                "This ticket is already closed.", ephemeral=True
            )
            return

        current_staff = data.get("ticket_staff", "0")
        if current_staff not in ("", "0"):
            if current_staff == str(interaction.user.id):
                await interaction.response.send_message(
                    "You are already assigned to this ticket.", ephemeral=True
                )
            else:
                await interaction.response.send_message(
                    f"This ticket has already been claimed by <@{current_staff}>.",
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            # SQLite INSERT OR IGNORE ensures that only one staff member wins,
            # even if multiple people click the button at nearly the same time.
            winning_staff_id = claim_ticket_atomic(channel.id, interaction.user.id)
            if winning_staff_id != interaction.user.id:
                await interaction.followup.send(
                    f"This ticket has already been claimed by <@{winning_staff_id}>.",
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return

            # Support roles can still view the channel, but cannot send messages.
            # The assigned staff member receives an individual permission overwrite.
            if interaction.guild is not None:
                for role_id in SUPPORT_ROLE_IDS:
                    support_role = interaction.guild.get_role(role_id)
                    if support_role is not None:
                        await channel.set_permissions(
                            support_role,
                            view_channel=True,
                            send_messages=False,
                            read_message_history=True,
                            attach_files=False,
                            embed_links=False,
                        )

            await channel.set_permissions(
                interaction.user,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            )

            data["ticket_staff"] = str(interaction.user.id)
            await channel.edit(topic=build_topic(data))

            if interaction.message and interaction.message.embeds:
                embed = interaction.message.embeds[0].copy()
                staff_field_index = next(
                    (
                        index
                        for index, field in enumerate(embed.fields)
                        if field.name == "Assigned Staff"
                    ),
                    None,
                )
                field_value = interaction.user.mention
                if staff_field_index is None:
                    embed.add_field(
                        name="Assigned Staff",
                        value=field_value,
                        inline=False,
                    )
                else:
                    embed.set_field_at(
                        staff_field_index,
                        name="Assigned Staff",
                        value=field_value,
                        inline=False,
                    )
                await interaction.message.edit(embed=embed)

            await interaction.followup.send(
                f"You have claimed {channel.mention}. Other support staff can now "
                "view the ticket but cannot send messages. Only you and the ticket "
                "owner can chat until a supervisor is called.",
                ephemeral=True,
            )
            await channel.send(
                f"🧑‍💻 This ticket has been claimed by {interaction.user.mention}. "
                "Other support team members have read-only access.",
                allowed_mentions=discord.AllowedMentions(users=True, roles=False),
            )
            if interaction.guild:
                await self.cog.log_event(
                    interaction.guild,
                    "Ticket Claimed",
                    f"{interaction.user.mention} claimed {channel.mention}. "
                    "General support roles now have read-only access.",
                )

        except discord.Forbidden:
            if topic_data(channel).get("ticket_staff", "0") in ("", "0"):
                release_ticket_claim(channel.id, interaction.user.id)
            await interaction.followup.send(
                "I do not have permission to update this ticket's channel permissions. "
                "Make sure the bot's role is positioned above the support and supervisor roles.",
                ephemeral=True,
            )
        except (discord.HTTPException, RuntimeError, sqlite3.Error) as error:
            if topic_data(channel).get("ticket_staff", "0") in ("", "0"):
                release_ticket_claim(channel.id, interaction.user.id)
            print(f"[CLAIM TICKET ERROR] {type(error).__name__}: {error}")
            await interaction.followup.send(
                "An error occurred while claiming this ticket. Please try again or check the console.",
                ephemeral=True,
            )

    @discord.ui.button(
        label="Call Supervisor",
        emoji="📣",
        style=discord.ButtonStyle.secondary,
        custom_id="tickets:call_superior:v2",
    )
    async def call_superior(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "This channel does not appear to be a ticket.", ephemeral=True
            )
            return

        data = topic_data(channel)
        if "ticket_owner" not in data or data.get("ticket_status", "open") != "open":
            await interaction.response.send_message(
                "This ticket is not open.", ephemeral=True
            )
            return
        if data.get("ticket_staff", "0") != str(interaction.user.id):
            await interaction.response.send_message(
                "Only the staff member assigned to this ticket can call a supervisor.",
                ephemeral=True,
            )
            return

        configured_roles = [
            item for item in SUPERIOR_ROLES if int(item.get("role_id", 0)) > 0
        ]
        if not configured_roles:
            await interaction.response.send_message(
                "Configure supervisor roles in SUPERIOR_ROLES at the top of cogs/tickets.py.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            "Select the supervisor role you would like to call:",
            view=SuperiorRoleView(self.cog, configured_roles),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Close",
        emoji="🔒",
        style=discord.ButtonStyle.danger,
        custom_id="tickets:close",
    )
    async def close_ticket(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self.cog.close_ticket(interaction)

    @discord.ui.button(
        label="Delete Channel",
        emoji="🗑️",
        style=discord.ButtonStyle.danger,
        custom_id="tickets:delete:v2",
    )
    async def delete_ticket(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self.cog.delete_ticket(interaction)


# ============================================================
# MAIN TICKETS COG
# ============================================================
class Tickets(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        # Persistent views continue working after the bot restarts.
        self.bot.add_view(TicketPanelView(self))
        self.bot.add_view(TicketControlView(self))
        DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        next_ticket_number()  # Create the local database table if it does not exist.

    def is_staff(self, user: discord.abc.User) -> bool:
        if not isinstance(user, discord.Member):
            return False
        if user.guild_permissions.administrator or user.guild_permissions.manage_channels:
            return True
        return any(role.id in SUPPORT_ROLE_IDS for role in user.roles)

    async def get_log_channel(
        self, guild: discord.Guild
    ) -> discord.TextChannel | None:
        if not LOG_CHANNEL_ID:
            return None
        channel = guild.get_channel(LOG_CHANNEL_ID)
        if channel is None:
            try:
                channel = await guild.fetch_channel(LOG_CHANNEL_ID)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return None
        return channel if isinstance(channel, discord.TextChannel) else None

    async def log_event(
        self,
        guild: discord.Guild,
        title: str,
        description: str,
        *,
        file: discord.File | None = None,
    ) -> bool:
        log_channel = await self.get_log_channel(guild)
        if log_channel is None:
            print(
                f"[LOG NOT SENT] Configure LOG_CHANNEL_ID. "
                f"Event: {title} - {description}"
            )
            return False

        embed = discord.Embed(
            title=title,
            description=description[:4000],
            color=EMBED_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        try:
            if file is not None:
                await log_channel.send(embed=embed, file=file)
            else:
                await log_channel.send(embed=embed)
            return True
        except (discord.Forbidden, discord.HTTPException) as error:
            print(f"[LOG ERROR] {type(error).__name__}: {error}")
            return False

    async def build_transcript(self, channel: discord.TextChannel) -> tuple[str, bytes]:
        data = topic_data(channel)
        lines = [
            f"TICKET TRANSCRIPT #{data.get('ticket_number', 'N/A')}",
            f"Server: {channel.guild.name} ({channel.guild.id})",
            f"Channel: #{channel.name} ({channel.id})",
            f"Created by user ID: {data.get('ticket_owner', 'N/A')}",
            f"Type: {data.get('ticket_type', 'N/A')}",
            f"Generated at: {datetime.now(timezone.utc).isoformat()}",
            "=" * 78,
            "",
        ]

        async for message in channel.history(limit=None, oldest_first=True):
            timestamp = message.created_at.replace(tzinfo=timezone.utc).isoformat()
            author = f"{message.author} ({message.author.id})"
            lines.append(f"[{timestamp}] {author}")
            content = message.content.strip() if message.content else ""
            if content:
                lines.append(content)
            elif not message.attachments and not message.embeds:
                lines.append(
                    "[No message text was returned by the API. To include message text, "
                    "enable MESSAGE_CONTENT_INTENT in the .env file and Developer Portal.]"
                )

            for attachment in message.attachments:
                lines.append(f"[ATTACHMENT] {attachment.filename}: {attachment.url}")
            for embed in message.embeds:
                if embed.title:
                    lines.append(f"[EMBED] {embed.title}")
                if embed.description:
                    lines.append(f"[EMBED] {embed.description}")
            lines.append("-" * 78)

        transcript = "\n".join(lines)
        encoded = transcript.encode("utf-8", errors="replace")
        max_bytes = 5 * 1024 * 1024
        if len(encoded) > max_bytes:
            encoded = encoded[:max_bytes] + b"\n\n[Transcript limited to 5 MB.]"
        safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", channel.name)
        filename = f"transcript-{safe_name}.txt"
        return filename, encoded

    async def send_transcript(
        self, channel: discord.TextChannel, reason: str
    ) -> bool:
        if not LOG_CHANNEL_ID:
            print(
                f"[TRANSCRIPT NOT SENT] Configure LOG_CHANNEL_ID. "
                f"Channel: {channel.name}"
            )
            return False

        filename, contents = await self.build_transcript(channel)
        file = discord.File(io.BytesIO(contents), filename=filename)
        data = topic_data(channel)
        embed = discord.Embed(
            title="Ticket Transcript",
            description=(
                f"**Channel:** #{channel.name}\n"
                f"**Ticket Number:** #{data.get('ticket_number', 'N/A')}\n"
                f"**Reason:** {reason}"
            ),
            color=EMBED_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        log_channel = await self.get_log_channel(channel.guild)
        if log_channel is None:
            return False
        try:
            await log_channel.send(embed=embed, file=file)
            return True
        except (discord.Forbidden, discord.HTTPException) as error:
            print(f"[TRANSCRIPT ERROR] {type(error).__name__}: {error}")
            return False

    async def create_ticket(
        self,
        interaction: discord.Interaction,
        ticket_type: str,
        answers: list[tuple[str, str]],
    ) -> None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "Tickets can only be opened inside a server.",
                ephemeral=True,
            )
            return

        owner_marker = f"ticket_owner={interaction.user.id}"
        existing = next(
            (
                channel
                for channel in guild.text_channels
                if channel.topic
                and owner_marker in channel.topic
                and topic_data(channel).get("ticket_status", "open") == "open"
            ),
            None,
        )
        if existing is not None:
            await interaction.response.send_message(
                f"You already have an open ticket: {existing.mention}",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        config = TICKET_TYPES.get(ticket_type, TICKET_TYPES["other"])
        ticket_number = next_ticket_number()
        channel_name = (
            f"{config['channel_prefix']}-{safe_username(interaction.user.name)}-"
            f"{ticket_number:04d}"
        )[:100]

        overwrites: dict[Any, discord.PermissionOverwrite] = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            ),
        }

        try:
            if self.bot.user is not None:
                bot_member = await guild.fetch_member(self.bot.user.id)
                overwrites[bot_member] = discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                    manage_channels=True,
                    attach_files=True,
                    embed_links=True,
                )

            support_roles = [
                guild.get_role(role_id)
                for role_id in SUPPORT_ROLE_IDS
                if guild.get_role(role_id) is not None
            ]
            for support_role in support_roles:
                overwrites[support_role] = discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                    attach_files=True,
                    embed_links=True,
                )

            category = guild.get_channel(TICKET_CATEGORY_ID) if TICKET_CATEGORY_ID else None
            if category is not None and not isinstance(category, discord.CategoryChannel):
                category = None

            topic = build_topic(
                {
                    "ticket_owner": str(interaction.user.id),
                    "ticket_type": ticket_type,
                    "ticket_status": "open",
                    "ticket_number": str(ticket_number),
                    "ticket_staff": "0",
                    "ticket_superiors": "",
                    "transcript_sent": "0",
                }
            )
            ticket_channel = await guild.create_text_channel(
                name=channel_name,
                category=category,
                overwrites=overwrites,
                topic=topic,
                reason=f"Ticket #{ticket_number} opened by {interaction.user}",
            )

            ticket_embed = discord.Embed(
                title=f"{config['label']} • Ticket #{ticket_number:04d}",
                description=(
                    f"Hello, {interaction.user.mention}! Your request has been submitted.\n"
                    "The support team will assist you here."
                ),
                color=EMBED_COLOR,
                timestamp=datetime.now(timezone.utc),
            )
            ticket_embed.add_field(
                name="Opened By", value=interaction.user.mention, inline=True
            )
            for question, answer in answers:
                ticket_embed.add_field(
                    name=question[:256],
                    value=(answer[:1021] + "...") if len(answer) > 1024 else answer,
                    inline=False,
                )
            ticket_embed.set_footer(text="Use the buttons below to manage this ticket.")

            mentions = interaction.user.mention
            should_mention_support = bool(MENTION_SUPPORT_ROLES and support_roles)
            if should_mention_support:
                mentions += " " + " ".join(role.mention for role in support_roles)

            await ticket_channel.send(
                content=mentions,
                embed=ticket_embed,
                view=TicketControlView(self),
                allowed_mentions=discord.AllowedMentions(
                    users=True,
                    roles=should_mention_support,
                    everyone=False,
                ),
            )

            await interaction.followup.send(
                f"Your ticket has been created: {ticket_channel.mention}",
                ephemeral=True,
            )
            await self.log_event(
                guild,
                "Ticket Opened",
                f"Ticket #{ticket_number:04d} was created by {interaction.user.mention}: "
                f"{ticket_channel.mention} ({config['label']}).",
            )

        except discord.Forbidden:
            await interaction.followup.send(
                "I could not create the ticket. Give the bot the following permissions: "
                "**Manage Channels**, **View Channels**, **Send Messages**, and "
                "**Read Message History**.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            print(f"[CREATE TICKET ERROR] {type(error).__name__}: {error}")
            await interaction.followup.send(
                "Discord returned an error while creating the ticket. Please try again.",
                ephemeral=True,
            )
        except Exception as error:
            print(f"[UNEXPECTED TICKET ERROR] {type(error).__name__}: {error}")
            await interaction.followup.send(
                "An unexpected error occurred while creating the ticket. Check the console.",
                ephemeral=True,
            )

    async def close_ticket(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel) or interaction.guild is None:
            await interaction.response.send_message(
                "This channel does not appear to be a ticket.", ephemeral=True
            )
            return

        data = topic_data(channel)
        if "ticket_owner" not in data:
            await interaction.response.send_message(
                "This channel does not appear to be a ticket.", ephemeral=True
            )
            return
        try:
            owner_id = int(data.get("ticket_owner", "0"))
        except ValueError:
            owner_id = 0

        is_owner = interaction.user.id == owner_id
        if not (is_owner or self.is_staff(interaction.user)):
            await interaction.response.send_message(
                "Only the ticket owner or a staff member can close this ticket.",
                ephemeral=True,
            )
            return
        if data.get("ticket_status", "open") == "closed":
            await interaction.response.send_message(
                "This ticket is already closed. A staff member can delete the channel.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            # Block the ticket owner.
            owner = interaction.guild.get_member(owner_id)
            if owner is None and owner_id:
                try:
                    owner = await interaction.guild.fetch_member(owner_id)
                except discord.NotFound:
                    owner = None
            if owner is not None:
                await channel.set_permissions(
                    owner,
                    send_messages=False,
                    add_reactions=False,
                    attach_files=False,
                    embed_links=False,
                )

            # Block the assigned staff member's individual permission overwrite.
            try:
                assigned_staff_id = int(data.get("ticket_staff", "0"))
            except ValueError:
                assigned_staff_id = 0
            assigned_staff = (
                discord.Object(id=assigned_staff_id) if assigned_staff_id else None
            )
            if assigned_staff is not None:
                await channel.set_permissions(
                    assigned_staff,
                    send_messages=False,
                    add_reactions=False,
                    attach_files=False,
                    embed_links=False,
                )

            # Block all support roles and all supervisors who were called.
            for role_id in SUPPORT_ROLE_IDS:
                role = interaction.guild.get_role(role_id)
                if role is not None:
                    await channel.set_permissions(role, send_messages=False)

            superior_ids = {
                int(value)
                for value in data.get("ticket_superiors", "").split(",")
                if value.isdigit()
            }
            for role_id in superior_ids:
                role = interaction.guild.get_role(role_id)
                if role is not None:
                    await channel.set_permissions(role, send_messages=False)

            data["ticket_status"] = "closed"
            data["closed_by"] = str(interaction.user.id)
            await channel.edit(topic=build_topic(data))

            transcript_ok = await self.send_transcript(channel, "Ticket closed")
            if transcript_ok:
                data["transcript_sent"] = "1"
                await channel.edit(topic=build_topic(data))

            await self.log_event(
                interaction.guild,
                "Ticket Closed",
                f"{channel.mention} was closed by {interaction.user.mention}.",
            )
            await interaction.followup.send(
                "The ticket has been closed. The owner, assigned staff member, and "
                "called supervisors can now only view the channel. "
                + (
                    "The transcript was sent to the logs."
                    if transcript_ok
                    else "The transcript could not be sent. Check LOG_CHANNEL_ID and the bot's permissions."
                ),
                ephemeral=True,
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "I do not have permission to update the channel or generate the transcript.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            print(f"[CLOSE TICKET ERROR] {type(error).__name__}: {error}")
            await interaction.followup.send(
                "Discord returned an error while closing this ticket.", ephemeral=True
            )

    async def delete_ticket(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if not self.is_staff(interaction.user):
            await interaction.response.send_message(
                "Only support staff members can delete ticket channels.",
                ephemeral=True,
            )
            return
        if not isinstance(channel, discord.TextChannel) or interaction.guild is None:
            await interaction.response.send_message(
                "This channel does not appear to be a ticket.", ephemeral=True
            )
            return
        data = topic_data(channel)
        if "ticket_owner" not in data:
            await interaction.response.send_message(
                "This channel does not appear to be a ticket.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if data.get("transcript_sent", "0") != "1":
                transcript_ok = await self.send_transcript(
                    channel, "Transcript before ticket deletion"
                )
                if transcript_ok:
                    data["transcript_sent"] = "1"
                    await channel.edit(topic=build_topic(data))
            await self.log_event(
                interaction.guild,
                "Ticket Deleted",
                f"Channel #{channel.name} was deleted by {interaction.user.mention}.",
            )
            await channel.delete(reason=f"Ticket deleted by {interaction.user}")
            await interaction.followup.send(
                "The ticket channel has been deleted.", ephemeral=True
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "I do not have permission to delete this channel.", ephemeral=True
            )
        except discord.HTTPException as error:
            print(f"[DELETE TICKET ERROR] {type(error).__name__}: {error}")
            await interaction.followup.send(
                "Discord returned an error while deleting this ticket.", ephemeral=True
            )

    @app_commands.command(
        name="panel",
        description="Post the ticket panel.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def panel(self, interaction: discord.Interaction) -> None:
        panel_emoji = PANEL_EMOJIS.get("panel", "🎫")
        embed = discord.Embed(
            title=f"{panel_emoji} Stumble EXE Support",
            description=(
                "## 🛡️ Responsibility\n"
                "Creating tickets to harm or disrupt the support system is a serious violation.\n\n"
                "## 🛡️ Requirements\n"
                "Before opening a ticket, make sure you meet the requirements for the support you are requesting.\n\n"
                "## 🛡️ Please Wait for Assistance\n"
                "Response times may vary depending on the complexity of your case and the current number of requests."
            ),
            color=EMBED_COLOR,
        )
        embed.set_footer(text="Support • Please open only one ticket at a time")
        await interaction.response.send_message(
            embed=embed,
            view=TicketPanelView(self),
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @panel.error
    async def panel_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You must be an administrator to use this command."
        else:
            print(f"[/PANEL ERROR] {type(error).__name__}: {error}")
            message = "An error occurred while posting the panel. Check the bot console."

        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Tickets(bot))
