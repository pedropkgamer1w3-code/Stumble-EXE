from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands
from discord.app_commands.errors import CommandOnCooldown


logger = logging.getLogger(__name__)

# Stumble EXE dark red.
EMBED_COLOR = 0x640D14

# /dm rate limit: each staff member can send up to 3 DMs per 60 seconds.
DM_COOLDOWN_USES = 3
DM_COOLDOWN_SECONDS = 60.0

# Keep the message comfortably within Discord's embed description limit.
DM_MESSAGE_MAX_LENGTH = 3500


class Utilitarios(commands.Cog):
    """Slash commands for basic bot utilities. Help is handled by help.py."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="ping",
        description="Check the bot's response time.",
    )
    @app_commands.guild_only()
    async def ping(self, interaction: discord.Interaction) -> None:
        latency = round(self.bot.latency * 1000)
        await interaction.response.send_message(
            f"🏓 Pong! Latency: `{latency}ms`",
            ephemeral=True,
        )

    @app_commands.command(
        name="dm",
        description="Send an official direct message to a server member.",
    )
    @app_commands.guild_only()
    @app_commands.describe(
        member="The member who will receive the direct message.",
        message="Message content. Discord emojis, custom emojis and Markdown are supported.",
    )
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.checks.cooldown(
        DM_COOLDOWN_USES,
        DM_COOLDOWN_SECONDS,
        key=lambda interaction: interaction.user.id,
    )
    async def dm(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        message: str,
    ) -> None:
        if not message.strip():
            await interaction.response.send_message(
                "❌ The message cannot be empty.",
                ephemeral=True,
            )
            return

        if len(message) > DM_MESSAGE_MAX_LENGTH:
            await interaction.response.send_message(
                f"❌ The message is too long. Maximum length: {DM_MESSAGE_MAX_LENGTH} characters.",
                ephemeral=True,
            )
            return

        if member.bot:
            await interaction.response.send_message(
                "❌ You cannot use this command to send a DM to a bot.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        guild = interaction.guild
        sender_name = interaction.user.display_name
        sender_avatar = interaction.user.display_avatar.url

        embed = discord.Embed(
            title="📩 Official Message | Stumble EXE",
            description=f"**Message:**\n{message}",
            color=EMBED_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_author(
            name=f"Message sent by {sender_name}",
            icon_url=sender_avatar,
        )

        if guild is not None:
            embed.set_footer(
                text=f"{guild.name} • Official Staff Message",
                icon_url=guild.icon.url if guild.icon else None,
            )
        else:
            embed.set_footer(text="Stumble EXE • Official Staff Message")

        try:
            await member.send(
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.Forbidden:
            await interaction.followup.send(
                f"❌ I couldn't send a DM to {member.mention}. Their DMs may be closed, or they may have blocked the bot.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        except discord.HTTPException as error:
            logger.warning(
                "Discord failed to deliver a DM from %s to %s: %s",
                interaction.user.id,
                member.id,
                error,
            )
            await interaction.followup.send(
                "❌ Discord couldn't deliver the message. Please try again later.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            f"✅ Your message was successfully sent to {member.mention} via DM.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            response = "❌ You need the **Manage Messages** permission to use this command."
        elif isinstance(error, CommandOnCooldown):
            retry_seconds = max(1, int(error.retry_after + 0.999))
            response = (
                "⏳ You are sending DMs too quickly. "
                f"Please wait **{retry_seconds} seconds** before using `/dm` again. "
                f"Limit: **{DM_COOLDOWN_USES} DMs every {int(DM_COOLDOWN_SECONDS)} seconds**."
            )
        else:
            logger.exception("Slash command error: %s", error)
            response = "❌ An error occurred while running this command."

        if interaction.response.is_done():
            await interaction.followup.send(response, ephemeral=True)
        else:
            await interaction.response.send_message(response, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Utilitarios(bot))
