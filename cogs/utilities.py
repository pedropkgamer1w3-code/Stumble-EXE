from __future__ import annotations

import discord
from discord.ext import commands


class Utilities(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.hybrid_command(name="clear", description="Delete messages from this channel.")
    @commands.has_permissions(manage_messages=True)
    async def clear(self, ctx: commands.Context, amount: int) -> None:
        if amount < 1:
            await ctx.send("Please provide an amount greater than zero.", ephemeral=True)
            return

        await ctx.defer(ephemeral=True)
        deleted = await ctx.channel.purge(limit=amount + (0 if ctx.interaction else 1))
        await ctx.send(f"🧹 `{len(deleted)}` messages deleted.", delete_after=3)

    @commands.hybrid_command(name="purgebots", description="Delete messages sent by bots.")
    @commands.has_permissions(manage_messages=True)
    async def purgebots(self, ctx: commands.Context, limit: int = 50) -> None:
        if limit < 1:
            await ctx.send("Please provide a limit greater than zero.", ephemeral=True)
            return

        await ctx.defer(ephemeral=True)
        deleted = await ctx.channel.purge(limit=limit, check=lambda message: message.author.bot)
        await ctx.send(f"🤖 Deleted `{len(deleted)}` bot messages.", delete_after=3)

    @commands.hybrid_command(name="purgeuser", description="Delete messages from a specific user.")
    @commands.has_permissions(manage_messages=True)
    async def purgeuser(
        self,
        ctx: commands.Context,
        member: discord.Member,
        limit: int = 50,
    ) -> None:
        if limit < 1:
            await ctx.send("Please provide a limit greater than zero.", ephemeral=True)
            return

        await ctx.defer(ephemeral=True)
        deleted = await ctx.channel.purge(
            limit=limit,
            check=lambda message: message.author.id == member.id,
        )
        await ctx.send(
            f"🧹 Deleted `{len(deleted)}` messages from **{member}**.",
            delete_after=3,
        )

    @commands.hybrid_command(name="nuke", description="Recreate the current channel.")
    @commands.has_permissions(manage_channels=True)
    async def nuke(self, ctx: commands.Context) -> None:
        await ctx.defer()
        channel = ctx.channel
        position = channel.position
        new_channel = await channel.clone(reason=f"Channel recreated by {ctx.author}")
        await channel.delete(reason=f"Channel recreated by {ctx.author}")
        await new_channel.edit(position=position)
        await new_channel.send(f"💥 Channel recreated by {ctx.author.mention}.")

    @commands.hybrid_command(name="slowmode", description="Change this channel's slowmode.")
    @commands.has_permissions(manage_channels=True)
    async def slowmode(self, ctx: commands.Context, seconds: int) -> None:
        if not 0 <= seconds <= 21600:
            await ctx.send("Slowmode must be between 0 and 21600 seconds.", ephemeral=True)
            return

        await ctx.defer()
        await ctx.channel.edit(slowmode_delay=seconds)
        await ctx.send(f"⏱️ Slowmode set to `{seconds}` seconds.")

    @commands.hybrid_command(name="lock", description="Lock the current channel.")
    @commands.has_permissions(manage_channels=True)
    async def lock(self, ctx: commands.Context) -> None:
        await ctx.defer()
        await ctx.channel.set_permissions(ctx.guild.default_role, send_messages=False)
        await ctx.send("🔒 Channel locked.")

    @commands.hybrid_command(name="unlock", description="Unlock the current channel.")
    @commands.has_permissions(manage_channels=True)
    async def unlock(self, ctx: commands.Context) -> None:
        await ctx.defer()
        await ctx.channel.set_permissions(ctx.guild.default_role, send_messages=True)
        await ctx.send("🔓 Channel unlocked.")

    @commands.hybrid_command(name="nickname", description="Change a member's nickname.")
    @commands.has_permissions(manage_nicknames=True)
    async def nickname(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        new_name: str,
    ) -> None:
        await ctx.defer()
        await member.edit(nick=new_name, reason=f"Nickname changed by {ctx.author}")
        await ctx.send(f"✏️ **{member}**'s nickname has been changed.")

    @commands.hybrid_command(name="role", description="Toggle a role for a member.")
    @commands.has_permissions(manage_roles=True)
    async def role(
        self,
        ctx: commands.Context,
        member: discord.Member,
        role: discord.Role,
    ) -> None:
        await ctx.defer()
        if role in member.roles:
            await member.remove_roles(role, reason=f"Role removed by {ctx.author}")
            await ctx.send(f"❌ Role **{role.name}** removed from {member.mention}.")
        else:
            await member.add_roles(role, reason=f"Role added by {ctx.author}")
            await ctx.send(f"✅ Role **{role.name}** added to {member.mention}.")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Utilities(bot))
