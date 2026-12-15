from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands


EMBED_COLOR = 0x640D14  # Stumble EXE dark red


class HelpCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="help",
        description="Display the Stumble EXE command list.",
    )
    @app_commands.guild_only()
    async def help_command(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild

        embed = discord.Embed(
            title="📜 Stumble EXE | Help Center",
            description=(
                "Here is an overview of the commands available in this server.\n"
                "Some commands require specific staff permissions."
            ),
            color=EMBED_COLOR,
        )

        if guild is not None and guild.icon is not None:
            embed.set_thumbnail(url=guild.icon.url)

        embed.add_field(
            name="🔨 Punishments",
            value=(
                "`/ban` — Ban a member from the server.\n"
                "`/softban` — Ban and unban a member to remove recent messages.\n"
                "`/tempban` — Temporarily ban a member.\n"
                "`/unban` — Remove a user's ban.\n"
                "`/baninfo` — View a member's ban information.\n"
                "`/kick` — Remove a member from the server.\n"
                "`/mute` — Apply a timeout to a member.\n"
                "`/unmute` — Remove a member's timeout."
            ),
            inline=False,
        )

        embed.add_field(
            name="⚠️ Warnings",
            value=(
                "`/warn` — Issue a warning to a member.\n"
                "`/warnings` — View a member's warning history.\n"
                "`/clearwarns` — Clear a member's warning history."
            ),
            inline=False,
        )

        embed.add_field(
            name="🧹 Channel & Message Management",
            value=(
                "`/clear` — Delete a selected number of messages.\n"
                "`/purgebots` — Delete messages sent by bots.\n"
                "`/purgeuser` — Delete messages from a selected member.\n"
                "`/nuke` — Recreate the current channel.\n"
                "`/slowmode` — Change the channel's slowmode.\n"
                "`/lock` — Lock the current channel.\n"
                "`/unlock` — Unlock the current channel."
            ),
            inline=False,
        )

        embed.add_field(
            name="👥 Members & Roles",
            value=(
                "`/nickname` — Change a member's server nickname.\n"
                "`/role` — Add or remove a role from a member."
            ),
            inline=False,
        )

        embed.add_field(
            name="🔊 Voice Moderation",
            value=(
                "`/voicekick` — Disconnect a member from voice chat.\n"
                "`/voiceban` — Prevent a member from joining voice channels.\n"
                "`/voiceunban` — Remove a voice-channel restriction."
            ),
            inline=False,
        )

        embed.add_field(
            name="⚙️ Utilities",
            value=(
                "`/ping` — Check the bot's latency.\n"
                "`/dm` — Send a direct message to a server member.\n"
                "`/help` — Display this help panel."
            ),
            inline=False,
        )

        embed.set_footer(
            text=f"Requested by {interaction.user.display_name}",
            icon_url=interaction.user.display_avatar.url,
        )

        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(HelpCog(bot))
