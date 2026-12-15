from __future__ import annotations

import io
import logging
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont, ImageOps


# ============================================================
# CONFIGURATION
# Set the ID of the channel where welcome messages should be sent.
# ============================================================
WELCOME_CHANNEL_ID = 1580696674513322075

# Custom server emoji used in the welcome message.
WELCOME_EMOJI = "<:arrow_exe:1581831166602903723>"

logger = logging.getLogger(__name__)


class BoasVindas(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @staticmethod
    def load_font(filename: str, size: int) -> ImageFont.ImageFont:
        """Load a Windows font, falling back to Pillow's default font."""
        candidates = [Path("C:/Windows/Fonts") / filename, Path(filename)]
        for path in candidates:
            try:
                return ImageFont.truetype(str(path), size)
            except (OSError, ValueError):
                continue
        return ImageFont.load_default()

    @staticmethod
    def fit_font(
        draw: ImageDraw.ImageDraw,
        text: str,
        font_path: str,
        start_size: int,
        max_width: int,
    ) -> ImageFont.ImageFont:
        """Reduce the font size so long display names fit on the card."""
        for size in range(start_size, 9, -1):
            font = BoasVindas.load_font(font_path, size)
            left, _top, right, _bottom = draw.textbbox((0, 0), text, font=font)
            if right - left <= max_width:
                return font
        return ImageFont.load_default()

    async def make_welcome_image(self, member: discord.Member) -> io.BytesIO:
        width, height = 600, 400
        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)

        # Stumble EXE palette: deep red, black and white.
        # Layered cards create a subtle red-and-black depth effect.
        draw.rounded_rectangle(
            [70, 40, 510, 360], radius=30, fill=(8, 8, 8, 255)
        )
        draw.rounded_rectangle(
            [90, 60, 530, 380], radius=30, fill=(100, 13, 20, 255)
        )
        draw.rounded_rectangle(
            [80, 80, 520, 370], radius=30, fill=(12, 12, 12, 255)
        )

        # Thin red accent near the top of the card.
        draw.rounded_rectangle(
            [175, 82, 425, 87], radius=3, fill=(145, 22, 35, 255)
        )

        # Member counter in a deep-red pill.
        draw.rounded_rectangle(
            [200, 95, 400, 125], radius=10, fill=(100, 13, 20, 255)
        )
        font_small = self.load_font("arial.ttf", 16)
        font_italic = self.load_font("ariali.ttf", 16)
        count_text = f"Member #{member.guild.member_count or '??'}"
        draw.text(
            (300, 110),
            count_text,
            fill=(200, 200, 200, 255),
            font=font_small,
            anchor="mm",
        )

        # Download and crop the member avatar. Use a placeholder if it fails.
        avatar_size = (110, 110)
        avatar_image: Image.Image | None = None
        try:
            avatar_bytes = await member.display_avatar.with_size(256).read()
            avatar_image = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
            avatar_image = ImageOps.fit(
                avatar_image,
                avatar_size,
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
        except Exception:
            logger.exception("Could not download avatar for member %s", member.id)

        mask = Image.new("L", avatar_size, 0)
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.ellipse(
            (0, 0, avatar_size[0] - 1, avatar_size[1] - 1), fill=255
        )

        if avatar_image is None:
            avatar_image = Image.new("RGBA", avatar_size, (100, 13, 20, 255))
            placeholder_draw = ImageDraw.Draw(avatar_image)
            placeholder_draw.text(
                (avatar_size[0] // 2, avatar_size[1] // 2),
                "?",
                fill=(255, 255, 255, 255),
                font=self.load_font("arialbd.ttf", 48),
                anchor="mm",
            )

        avatar_image.putalpha(mask)
        # Deep-red outer ring with a clean white inner border.
        draw.ellipse((239, 134, 361, 256), fill=(145, 22, 35, 255))
        draw.ellipse((242, 137, 358, 253), fill=(255, 255, 255, 255))
        image.paste(avatar_image, (245, 140), avatar_image)

        # Welcome text.
        welcome_text = f"Welcome! {member.display_name}"
        font_big = self.fit_font(
            draw, welcome_text, "arialbd.ttf", 24, max_width=400
        )
        draw.text(
            (300, 275),
            welcome_text,
            fill=(255, 255, 255, 255),
            font=font_big,
            anchor="mm",
        )
        draw.text(
            (300, 305),
            "to",
            fill=(210, 210, 210, 255),
            font=font_italic,
            anchor="mm",
        )
        draw.text(
            (300, 338),
            "Stumble EXE!",
            fill=(190, 35, 50, 255),
            font=self.load_font("arialbd.ttf", 24),
            anchor="mm",
        )

        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        return buffer

    async def get_welcome_channel(
        self, guild: discord.Guild
    ) -> discord.TextChannel | None:
        """Resolve the configured welcome channel from cache or Discord API."""
        channel = guild.get_channel(WELCOME_CHANNEL_ID)
        if channel is None:
            try:
                channel = await guild.fetch_channel(WELCOME_CHANNEL_ID)
            except discord.NotFound:
                logger.error(
                    "Welcome channel %s was not found in guild %s (%s).",
                    WELCOME_CHANNEL_ID,
                    guild.name,
                    guild.id,
                )
                return None
            except discord.Forbidden:
                logger.error(
                    "Bot cannot access welcome channel %s in guild %s.",
                    WELCOME_CHANNEL_ID,
                    guild.id,
                )
                return None
            except discord.HTTPException:
                logger.exception(
                    "Failed to fetch welcome channel %s.", WELCOME_CHANNEL_ID
                )
                return None

        if not isinstance(channel, discord.TextChannel):
            logger.error(
                "WELCOME_CHANNEL_ID %s is not a text channel.",
                WELCOME_CHANNEL_ID,
            )
            return None
        return channel

    async def send_welcome(self, member: discord.Member) -> bool:
        """Create and send the welcome card to the configured channel."""
        channel = await self.get_welcome_channel(member.guild)
        if channel is None:
            return False

        bot_member = member.guild.me
        if bot_member is None and self.bot.user is not None:
            try:
                bot_member = await member.guild.fetch_member(self.bot.user.id)
            except discord.HTTPException:
                logger.exception("Could not fetch the bot's member object.")
                return False

        if bot_member is None:
            logger.error("Could not identify the bot in guild %s.", member.guild.id)
            return False

        permissions = channel.permissions_for(bot_member)
        if not (
            permissions.view_channel
            and permissions.send_messages
            and permissions.attach_files
        ):
            logger.error(
                "Missing permissions in welcome channel %s. Required: View Channel, "
                "Send Messages and Attach Files.",
                channel.id,
            )
            return False

        try:
            image_buffer = await self.make_welcome_image(member)
            welcome_text = (
                f"│ **Welcome** {member.mention} "
                f"**to {WELCOME_EMOJI} Stumble EXE ✦!**"
            )
            welcome_file = discord.File(image_buffer, filename="welcome.png")
            await channel.send(
                content=welcome_text,
                file=welcome_file,
                allowed_mentions=discord.AllowedMentions(users=True),
            )
            logger.info(
                "Welcome message sent for %s (%s) in #%s (%s).",
                member,
                member.id,
                channel.name,
                channel.id,
            )
            return True
        except discord.Forbidden:
            logger.exception(
                "Discord denied sending the welcome message to channel %s.",
                channel.id,
            )
        except discord.HTTPException:
            logger.exception(
                "Discord returned an error while sending the welcome message."
            )
        except Exception:
            logger.exception("Unexpected error in the welcome system.")
        return False

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await self.send_welcome(member)

    @app_commands.command(
        name="testwelcome",
        description="Send a test welcome message to the configured channel.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def testwelcome(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(
            interaction.user, discord.Member
        ):
            await interaction.response.send_message(
                "This command can only be used inside a server.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        sent = await self.send_welcome(interaction.user)
        if sent:
            await interaction.followup.send(
                "Welcome test sent successfully! Check the configured welcome channel.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                "The welcome test could not be sent. Check the bot console, channel ID, "
                "and channel permissions.",
                ephemeral=True,
            )

    @testwelcome.error
    async def testwelcome_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need administrator permissions to use this command."
        else:
            logger.exception("Error in /testwelcome: %s", error)
            message = "An error occurred while running the welcome test."

        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(BoasVindas(bot))
