from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks


# ============================================================
# CONFIGURATION
# Database is created automatically beside the main.py file.
# ============================================================
BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_PATH = BASE_DIR / "moderacao.db"
logger = logging.getLogger(__name__)

TIMEOUT_MAX_MINUTES = 28 * 24 * 60  # Discord timeout limit: 28 days.


class Moderacao(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_database()
        self.check_tempbans.start()

    def cog_unload(self) -> None:
        self.check_tempbans.cancel()

    @staticmethod
    def _connect() -> sqlite3.Connection:
        return sqlite3.connect(DATABASE_PATH, timeout=15)

    def _initialize_database(self) -> None:
        """Create the warning and temporary-ban tables if they do not exist."""
        with self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS warns "
                "(user_id INTEGER, guild_id INTEGER, reason TEXT)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS tempbans "
                "(user_id INTEGER, guild_id INTEGER, unban_time TEXT)"
            )

    @staticmethod
    def _is_higher_or_owner(actor: discord.Member, target: discord.Member) -> bool:
        """Return True when the actor can moderate the target by role hierarchy."""
        if actor.id == actor.guild.owner_id:
            return target.id != actor.guild.owner_id
        if target.id == actor.guild.owner_id:
            return False
        return actor.top_role > target.top_role

    async def _check_target(
        self,
        interaction: discord.Interaction,
        target: discord.Member,
    ) -> bool:
        """Check server ownership and role hierarchy before a moderation action."""
        actor = interaction.user
        if not isinstance(actor, discord.Member) or interaction.guild is None:
            await self._send(interaction, "❌ This command can only be used inside a server.")
            return False

        if target.id == actor.id:
            await self._send(interaction, "❌ You cannot use this command on yourself.")
            return False

        if not self._is_higher_or_owner(actor, target):
            await self._send(
                interaction,
                "❌ You cannot moderate a member whose highest role is equal to or above yours.",
            )
            return False

        bot_member = interaction.guild.me
        if bot_member is None:
            try:
                bot_member = await interaction.guild.fetch_member(self.bot.user.id)  # type: ignore[union-attr]
            except (discord.Forbidden, discord.HTTPException, AttributeError):
                await self._send(interaction, "❌ I could not verify my role permissions.")
                return False

        if target.id == interaction.guild.owner_id or target.top_role >= bot_member.top_role:
            await self._send(
                interaction,
                "❌ My highest role must be above the target member's highest role.",
            )
            return False
        return True

    @staticmethod
    async def _send(
        interaction: discord.Interaction,
        content: str | None = None,
        *,
        embed: discord.Embed | None = None,
    ) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(content=content, embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(content=content, embed=embed, ephemeral=True)

    @staticmethod
    async def _defer(interaction: discord.Interaction) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True, thinking=True)

    @staticmethod
    async def _notify_user(user: discord.abc.User, embed: discord.Embed) -> bool:
        try:
            await user.send(embed=embed)
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    @staticmethod
    def _role_failure_message() -> str:
        return "❌ Discord blocked this action. Check the bot's permissions and role hierarchy."

    # ========================================================
    # AUTOMATIC TEMPBAN EXPIRATION
    # ========================================================
    @tasks.loop(minutes=1)
    async def check_tempbans(self) -> None:
        now = datetime.now(timezone.utc)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT user_id, guild_id, unban_time FROM tempbans"
            ).fetchall()

        for user_id, guild_id, unban_time_text in rows:
            try:
                unban_time = datetime.fromisoformat(unban_time_text)
                if unban_time.tzinfo is None:
                    # Compatibility with records created by the older local-time version.
                    unban_time = unban_time.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                logger.exception("Invalid temporary-ban date for user %s", user_id)
                continue

            if now < unban_time:
                continue

            guild = self.bot.get_guild(int(guild_id))
            if guild is None:
                # Keep the record; the bot will retry when the guild is available.
                continue

            try:
                await guild.unban(
                    discord.Object(id=int(user_id)),
                    reason="Temporary ban expired.",
                )
            except discord.NotFound:
                # The user was already unbanned, so the database entry can be removed.
                pass
            except (discord.Forbidden, discord.HTTPException):
                logger.exception(
                    "Could not automatically unban user %s from guild %s",
                    user_id,
                    guild_id,
                )
                continue

            with self._connect() as connection:
                connection.execute(
                    "DELETE FROM tempbans WHERE user_id = ? AND guild_id = ?",
                    (int(user_id), int(guild_id)),
                )

    @check_tempbans.before_loop
    async def before_check_tempbans(self) -> None:
        await self.bot.wait_until_ready()

    # ========================================================
    # BAN
    # ========================================================
    @app_commands.command(name="ban", description="Ban a member from the server.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    async def ban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Not specified",
    ) -> None:
        if not await self._check_target(interaction, member):
            return
        await self._defer(interaction)

        dm_embed = discord.Embed(
            title="🔨 You have been banned",
            description=(
                f"You have been banned from **{interaction.guild.name}**.\n\n"
                f"**Reason:** {reason}"
            ),
            color=discord.Color.red(),
        )
        dm_sent = await self._notify_user(member, dm_embed)

        try:
            await member.ban(reason=reason)
            embed = discord.Embed(
                title="🔨 Member Banned",
                description=f"**{member}** has been banned.\n**Reason:** {reason}",
                color=discord.Color.red(),
            )
            if not dm_sent:
                embed.add_field(name="Notice", value="The user's DM could not be delivered.", inline=False)
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(self._role_failure_message(), ephemeral=True)
        except discord.HTTPException as error:
            logger.exception("Ban failed")
            await interaction.followup.send(f"❌ The ban failed: {error}", ephemeral=True)

    # ========================================================
    # SOFTBAN
    # ========================================================
    @app_commands.command(
        name="softban",
        description="Ban and immediately unban a member to remove recent messages.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    async def softban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Not specified",
    ) -> None:
        if not await self._check_target(interaction, member):
            return
        await self._defer(interaction)

        dm_embed = discord.Embed(
            title="🧹 You have received a softban",
            description=f"You were softbanned from **{interaction.guild.name}**.\n**Reason:** {reason}",
            color=discord.Color.orange(),
        )
        await self._notify_user(member, dm_embed)

        try:
            await interaction.guild.ban(
                member,
                reason=reason,
                delete_message_seconds=86400,
            )
            await interaction.guild.unban(member, reason="Automatic softban removal.")
            embed = discord.Embed(
                title="🧹 Softban Applied",
                description=f"**{member}** was softbanned successfully.\n**Reason:** {reason}",
                color=discord.Color.orange(),
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(self._role_failure_message(), ephemeral=True)
        except discord.HTTPException as error:
            logger.exception("Softban failed")
            await interaction.followup.send(f"❌ The softban failed: {error}", ephemeral=True)

    # ========================================================
    # TEMPBAN
    # ========================================================
    @app_commands.command(name="tempban", description="Temporarily ban a member for a number of hours.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    async def tempban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        hours: app_commands.Range[int, 1, 8760],
        reason: str = "Not specified",
    ) -> None:
        if not await self._check_target(interaction, member):
            return
        await self._defer(interaction)

        expires_at = datetime.now(timezone.utc) + timedelta(hours=hours)
        dm_embed = discord.Embed(
            title="⏳ You have been temporarily banned",
            description=(
                f"You have been banned from **{interaction.guild.name}** for **{hours} hour(s)**.\n"
                f"**Reason:** {reason}"
            ),
            color=discord.Color.red(),
        )
        dm_sent = await self._notify_user(member, dm_embed)

        try:
            await member.ban(reason=reason)
            with self._connect() as connection:
                connection.execute(
                    "DELETE FROM tempbans WHERE user_id = ? AND guild_id = ?",
                    (member.id, interaction.guild.id),
                )
                connection.execute(
                    "INSERT INTO tempbans (user_id, guild_id, unban_time) VALUES (?, ?, ?)",
                    (member.id, interaction.guild.id, expires_at.isoformat()),
                )

            embed = discord.Embed(
                title="⏳ Temporary Ban Applied",
                description=(
                    f"**{member}** was banned for **{hours} hour(s)**.\n"
                    f"**Reason:** {reason}\n"
                    f"**Automatic unban:** <t:{int(expires_at.timestamp())}:F>"
                ),
                color=discord.Color.red(),
            )
            if not dm_sent:
                embed.add_field(name="Notice", value="The user's DM could not be delivered.", inline=False)
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(self._role_failure_message(), ephemeral=True)
        except sqlite3.Error:
            logger.exception("Could not save temporary-ban record")
            await interaction.followup.send(
                "⚠️ The member was banned, but the temporary-ban record could not be saved. "
                "Please unban them manually; automatic unban is not scheduled.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            logger.exception("Temporary ban failed")
            await interaction.followup.send(f"❌ The temporary ban failed: {error}", ephemeral=True)

    # ========================================================
    # UNBAN
    # ========================================================
    @app_commands.command(name="unban", description="Unban a user by their Discord ID.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    async def unban(
        self,
        interaction: discord.Interaction,
        user_id: str,
        reason: str = "Not specified",
    ) -> None:
        if not user_id.isdigit():
            await self._send(interaction, "❌ Please provide a valid numeric Discord user ID.")
            return
        await self._defer(interaction)

        try:
            user = await self.bot.fetch_user(int(user_id))
            await interaction.guild.unban(user, reason=reason)
            with self._connect() as connection:
                connection.execute(
                    "DELETE FROM tempbans WHERE user_id = ? AND guild_id = ?",
                    (user.id, interaction.guild.id),
                )
            embed = discord.Embed(
                title="✅ User Unbanned",
                description=f"The ban for **{user}** has been removed.\n**Reason:** {reason}",
                color=discord.Color.green(),
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.NotFound:
            await interaction.followup.send("❌ This user was not found in the server's ban list.", ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(self._role_failure_message(), ephemeral=True)
        except discord.HTTPException as error:
            logger.exception("Unban failed")
            await interaction.followup.send(f"❌ The unban failed: {error}", ephemeral=True)

    # ========================================================
    # BAN INFO
    # ========================================================
    @app_commands.command(name="baninfo", description="View the ban information for a user ID.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.bot_has_permissions(ban_members=True)
    async def baninfo(self, interaction: discord.Interaction, user_id: str) -> None:
        if not user_id.isdigit():
            await self._send(interaction, "❌ Please provide a valid numeric Discord user ID.")
            return
        await self._defer(interaction)

        try:
            ban_entry = await interaction.guild.fetch_ban(discord.Object(id=int(user_id)))
            embed = discord.Embed(
                title="ℹ️ Ban Information",
                color=discord.Color.blue(),
            )
            embed.set_author(
                name=str(ban_entry.user),
                icon_url=ban_entry.user.display_avatar.url,
            )
            embed.add_field(name="User", value=f"{ban_entry.user} (`{ban_entry.user.id}`)", inline=False)
            embed.add_field(name="Recorded Reason", value=ban_entry.reason or "No reason recorded.", inline=False)
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.NotFound:
            await interaction.followup.send("❌ This user is not in the server's ban list.", ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(self._role_failure_message(), ephemeral=True)
        except discord.HTTPException as error:
            logger.exception("Ban info lookup failed")
            await interaction.followup.send(f"❌ Could not retrieve ban information: {error}", ephemeral=True)

    # ========================================================
    # KICK
    # ========================================================
    @app_commands.command(name="kick", description="Kick a member from the server.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(kick_members=True)
    @app_commands.checks.bot_has_permissions(kick_members=True)
    async def kick(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Not specified",
    ) -> None:
        if not await self._check_target(interaction, member):
            return
        await self._defer(interaction)

        dm_embed = discord.Embed(
            title="👢 You have been kicked",
            description=f"You have been kicked from **{interaction.guild.name}**.\n**Reason:** {reason}",
            color=discord.Color.orange(),
        )
        dm_sent = await self._notify_user(member, dm_embed)

        try:
            await member.kick(reason=reason)
            embed = discord.Embed(
                title="👢 Member Kicked",
                description=f"**{member}** was kicked successfully.\n**Reason:** {reason}",
                color=discord.Color.orange(),
            )
            if not dm_sent:
                embed.add_field(name="Notice", value="The user's DM could not be delivered.", inline=False)
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(self._role_failure_message(), ephemeral=True)
        except discord.HTTPException as error:
            logger.exception("Kick failed")
            await interaction.followup.send(f"❌ The kick failed: {error}", ephemeral=True)

    # ========================================================
    # MUTE / TIMEOUT
    # ========================================================
    @app_commands.command(name="mute", description="Timeout a member for a number of minutes.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.bot_has_permissions(moderate_members=True)
    async def mute(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        minutes: app_commands.Range[int, 1, TIMEOUT_MAX_MINUTES],
        reason: str = "Not specified",
    ) -> None:
        if not await self._check_target(interaction, member):
            return
        await self._defer(interaction)

        dm_embed = discord.Embed(
            title="🔇 You have been timed out",
            description=(
                f"You have been timed out in **{interaction.guild.name}** for **{minutes} minute(s)**.\n"
                f"**Reason:** {reason}"
            ),
            color=discord.Color.dark_gray(),
        )
        dm_sent = await self._notify_user(member, dm_embed)

        try:
            until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
            await member.timeout(until, reason=reason)
            embed = discord.Embed(
                title="🔇 Member Timed Out",
                description=f"**{member}** was timed out for **{minutes} minute(s)**.\n**Reason:** {reason}",
                color=discord.Color.dark_gray(),
            )
            if not dm_sent:
                embed.add_field(name="Notice", value="The user's DM could not be delivered.", inline=False)
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(self._role_failure_message(), ephemeral=True)
        except discord.HTTPException as error:
            logger.exception("Timeout failed")
            await interaction.followup.send(f"❌ The timeout failed: {error}", ephemeral=True)

    # ========================================================
    # UNMUTE
    # ========================================================
    @app_commands.command(name="unmute", description="Remove a member's timeout.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.bot_has_permissions(moderate_members=True)
    async def unmute(self, interaction: discord.Interaction, member: discord.Member) -> None:
        if not await self._check_target(interaction, member):
            return
        await self._defer(interaction)
        try:
            await member.timeout(None, reason=f"Timeout removed by {interaction.user}")
            embed = discord.Embed(
                title="🔊 Timeout Removed",
                description=f"The timeout for **{member}** has been removed.",
                color=discord.Color.green(),
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(self._role_failure_message(), ephemeral=True)
        except discord.HTTPException as error:
            logger.exception("Removing timeout failed")
            await interaction.followup.send(f"❌ Could not remove the timeout: {error}", ephemeral=True)

    # ========================================================
    # WARN
    # ========================================================
    @app_commands.command(name="warn", description="Issue a formal warning to a member.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_messages=True)
    async def warn(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Not specified",
    ) -> None:
        if not await self._check_target(interaction, member):
            return
        await self._defer(interaction)

        with self._connect() as connection:
            connection.execute(
                "INSERT INTO warns (user_id, guild_id, reason) VALUES (?, ?, ?)",
                (member.id, interaction.guild.id, reason),
            )

        dm_embed = discord.Embed(
            title="⚠️ You have received a warning",
            description=f"You received a warning in **{interaction.guild.name}**.\n**Reason:** {reason}",
            color=discord.Color.yellow(),
        )
        dm_sent = await self._notify_user(member, dm_embed)

        embed = discord.Embed(
            title="⚠️ Warning Issued",
            description=f"**{member}** received a warning.\n**Reason:** {reason}",
            color=discord.Color.yellow(),
        )
        if not dm_sent:
            embed.add_field(name="Notice", value="The user's DM could not be delivered.", inline=False)
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ========================================================
    # WARNINGS
    # ========================================================
    @app_commands.command(name="warnings", description="View a member's warning history.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_messages=True)
    async def warnings(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await self._defer(interaction)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT reason FROM warns WHERE user_id = ? AND guild_id = ?",
                (member.id, interaction.guild.id),
            ).fetchall()

        if not rows:
            await interaction.followup.send(
                f"✅ **{member}** has no recorded warnings.",
                ephemeral=True,
            )
            return

        lines = [f"**Warning #{index}:** {row[0]}" for index, row in enumerate(rows, 1)]
        description = "\n".join(lines)
        if len(description) > 4000:
            description = description[:3990] + "…"
        embed = discord.Embed(
            title=f"Warning History: {member}",
            description=description,
            color=discord.Color.yellow(),
        )
        embed.set_footer(text=f"Total warnings: {len(rows)}")
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ========================================================
    # CLEAR WARNS
    # ========================================================
    @app_commands.command(name="clearwarns", description="Clear a member's warning history.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_messages=True)
    async def clearwarns(self, interaction: discord.Interaction, member: discord.Member) -> None:
        if not await self._check_target(interaction, member):
            return
        await self._defer(interaction)
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM warns WHERE user_id = ? AND guild_id = ?",
                (member.id, interaction.guild.id),
            )
            deleted = cursor.rowcount

        embed = discord.Embed(
            title="🧹 Warning History Cleared",
            description=f"Removed **{deleted}** warning(s) from **{member}**.",
            color=discord.Color.green(),
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ========================================================
    # APPLICATION COMMAND ERROR HANDLER
    # ========================================================
    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "❌ You do not have permission to use this command."
        elif isinstance(error, app_commands.BotMissingPermissions):
            message = "❌ I am missing the permissions required to perform this action."
        else:
            logger.exception("Application command error", exc_info=error)
            message = "❌ An unexpected error occurred while processing this command."
        await self._send(interaction, message)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Moderacao(bot))
