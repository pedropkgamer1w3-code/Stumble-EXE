from __future__ import annotations

import io
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands


# ============================================================
# CONFIGURACAO DO SISTEMA DE TORNEIOS - STUMBLE EXE
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_PATH = BASE_DIR / "tournaments.sqlite3"

# IDs dos cargos autorizados a publicar torneios.
INFLUENCER_ROLE_IDS: set[int] = {
    0,  # Troque pelo ID de um cargo de influencer.
    # 123456789012345678,
}

# ID do canal onde os anuncios de torneio serao publicados.
TOURNAMENT_CHANNEL_ID = 0  # Troque pelo ID do canal de torneios.

# True: administradores tambem podem usar /criartorneio.
ALLOW_ADMINS = True

# Cor vermelho escuro.
EMBED_COLOR = 0x640D14

# Emojis padrao. Podem ser substituidos em /criartorneio.
DEFAULT_EMOJIS = {
    "title": "🌊",
    "announcement": "📢",
    "region": "📍",
    "information": "ℹ️",
    "mode": "🎮",
    "players": "👥",
    "teams": "🤝",
    "hours": "⏰",
    "signups": "📅",
    "starts": "⏱️",
    "room": "🔑",
    "prizepool": "💎",
    "first": "🥇",
    "second": "🥈",
    "third": "🥉",
    "fourth": "🏅",
    "fifth": "🎖️",
    "breakdown": "📊",
    "phases": "🔢",
    "maps": "🗺️",
    "rounds": "🔁",
    "host": "🎥",
    "registered": "📝",
}
EMOJI_KEYS = set(DEFAULT_EMOJIS)


# ============================================================
# BANCO DE DADOS DAS INSCRICOES
# ============================================================

def init_database() -> None:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tournaments (
                message_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                host_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tournament_participants (
                message_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                added_by INTEGER NOT NULL,
                joined_at TEXT NOT NULL,
                PRIMARY KEY (message_id, user_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tournament_settings (
                message_id INTEGER PRIMARY KEY,
                map_name TEXT NOT NULL,
                player_limit INTEGER NOT NULL,
                team_size INTEGER NOT NULL,
                region TEXT,
                starts_at TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tournament_team_members (
                message_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                captain_id INTEGER NOT NULL,
                PRIMARY KEY (message_id, user_id)
            )
            """
        )


def save_tournament(
    message_id: int,
    guild_id: int,
    channel_id: int,
    host_id: int,
    title: str,
) -> None:
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO tournaments
                (message_id, guild_id, channel_id, host_id, title, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                message_id,
                guild_id,
                channel_id,
                host_id,
                title,
                datetime.now(timezone.utc).isoformat(),
            ),
        )


def get_tournament(message_id: int) -> Optional[dict[str, int | str]]:
    with sqlite3.connect(DATABASE_PATH) as connection:
        row = connection.execute(
            """
            SELECT message_id, guild_id, channel_id, host_id, title
            FROM tournaments WHERE message_id = ?
            """,
            (message_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "message_id": int(row[0]),
        "guild_id": int(row[1]),
        "channel_id": int(row[2]),
        "host_id": int(row[3]),
        "title": str(row[4]),
    }


def get_participant_ids(message_id: int) -> list[int]:
    with sqlite3.connect(DATABASE_PATH) as connection:
        rows = connection.execute(
            "SELECT user_id FROM tournament_participants WHERE message_id = ? ORDER BY joined_at ASC",
            (message_id,),
        ).fetchall()
    return [int(row[0]) for row in rows]


def add_participant(message_id: int, user_id: int, added_by: int) -> bool:
    with sqlite3.connect(DATABASE_PATH) as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO tournament_participants
                (message_id, user_id, added_by, joined_at)
            VALUES (?, ?, ?, ?)
            """,
            (message_id, user_id, added_by, datetime.now(timezone.utc).isoformat()),
        )
        return cursor.rowcount > 0


def remove_participant(message_id: int, user_id: int) -> bool:
    with sqlite3.connect(DATABASE_PATH) as connection:
        cursor = connection.execute(
            "DELETE FROM tournament_participants WHERE message_id = ? AND user_id = ?",
            (message_id, user_id),
        )
        return cursor.rowcount > 0


def participant_count(message_id: int) -> int:
    with sqlite3.connect(DATABASE_PATH) as connection:
        row = connection.execute(
            "SELECT COUNT(*) FROM tournament_participants WHERE message_id = ?",
            (message_id,),
        ).fetchone()
    return int(row[0]) if row else 0


def get_tournament_settings(message_id: int) -> Optional[dict[str, int | str | None]]:
    with sqlite3.connect(DATABASE_PATH) as connection:
        row = connection.execute(
            """SELECT map_name, player_limit, team_size, region, starts_at
               FROM tournament_settings WHERE message_id = ?""",
            (message_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "map_name": str(row[0]),
        "player_limit": int(row[1]),
        "team_size": int(row[2]),
        "region": row[3],
        "starts_at": row[4],
    }


def save_tournament_settings(
    message_id: int,
    *,
    map_name: str,
    player_limit: int,
    team_size: int,
    region: Optional[str],
    starts_at: str,
) -> None:
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute(
            """INSERT OR REPLACE INTO tournament_settings
               (message_id, map_name, player_limit, team_size, region, starts_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (message_id, map_name, player_limit, team_size, region, starts_at),
        )


def register_team(
    message_id: int,
    member_ids: list[int],
    captain_id: int,
    player_limit: int,
) -> tuple[bool, str]:
    """Registers a complete team atomically; returns (success, reason)."""
    unique_ids = list(dict.fromkeys(int(user_id) for user_id in member_ids))
    if len(unique_ids) != len(member_ids) or captain_id not in unique_ids:
        return False, "invalid_team"

    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute("BEGIN IMMEDIATE")
        current_count = connection.execute(
            "SELECT COUNT(*) FROM tournament_participants WHERE message_id = ?",
            (message_id,),
        ).fetchone()[0]
        if int(current_count) + len(unique_ids) > player_limit:
            return False, "full"

        placeholders = ",".join("?" for _ in unique_ids)
        existing = connection.execute(
            f"SELECT user_id FROM tournament_participants "
            f"WHERE message_id = ? AND user_id IN ({placeholders})",
            (message_id, *unique_ids),
        ).fetchall()
        if existing:
            return False, "already_registered"

        now = datetime.now(timezone.utc).isoformat()
        for user_id in unique_ids:
            connection.execute(
                """INSERT INTO tournament_participants
                   (message_id, user_id, added_by, joined_at) VALUES (?, ?, ?, ?)""",
                (message_id, user_id, captain_id, now),
            )
            connection.execute(
                """INSERT INTO tournament_team_members
                   (message_id, user_id, captain_id) VALUES (?, ?, ?)""",
                (message_id, user_id, captain_id),
            )
    return True, "ok"


def get_team_membership(message_id: int, user_id: int) -> tuple[Optional[int], list[int]]:
    with sqlite3.connect(DATABASE_PATH) as connection:
        row = connection.execute(
            "SELECT captain_id FROM tournament_team_members WHERE message_id = ? AND user_id = ?",
            (message_id, user_id),
        ).fetchone()
        if row is None:
            return None, []
        captain_id = int(row[0])
        rows = connection.execute(
            "SELECT user_id FROM tournament_team_members WHERE message_id = ? AND captain_id = ? ORDER BY user_id",
            (message_id, captain_id),
        ).fetchall()
    return captain_id, [int(item[0]) for item in rows]


def remove_registration_or_team(message_id: int, user_id: int) -> list[int]:
    """Removes a complete registered team, or one manually-added solo participant."""
    captain_id, team_ids = get_team_membership(message_id, user_id)
    if captain_id is not None and team_ids:
        with sqlite3.connect(DATABASE_PATH) as connection:
            connection.executemany(
                "DELETE FROM tournament_participants WHERE message_id = ? AND user_id = ?",
                [(message_id, member_id) for member_id in team_ids],
            )
            connection.execute(
                "DELETE FROM tournament_team_members WHERE message_id = ? AND captain_id = ?",
                (message_id, captain_id),
            )
        return team_ids

    return [user_id] if remove_participant(message_id, user_id) else []


# ============================================================
# FUNCOES AUXILIARES
# ============================================================

def clean_text(value: Optional[str], limit: int = 1024) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    return value[:limit]


def parse_custom_emojis(raw: Optional[str]) -> dict[str, str]:
    """Formato: region=🌎;mode=🎮;players=<:players:123...>"""
    result = dict(DEFAULT_EMOJIS)
    if not raw:
        return result

    for part in raw.split(";"):
        key, separator, emoji = part.partition("=")
        if not separator:
            continue
        key = key.strip().lower()
        emoji = emoji.strip()
        if key in EMOJI_KEYS and emoji and len(emoji) <= 100 and "\n" not in emoji:
            result[key] = emoji
    return result


def add_section(embed: discord.Embed, title: str, emoji: str) -> None:
    embed.add_field(name=f"{emoji} {title}"[:256], value="\u200b", inline=False)


def add_value_field(
    embed: discord.Embed,
    title: str,
    value: Optional[str],
    emoji: str,
    *,
    inline: bool = False,
) -> None:
    value = clean_text(value)
    if value is not None:
        embed.add_field(name=f"{emoji} {title}"[:256], value=value, inline=inline)


async def update_registration_counter(
    bot: commands.Bot, message_id: int
) -> bool:
    """Atualiza no anuncio a quantidade atual de participantes inscritos."""
    tournament = get_tournament(message_id)
    if tournament is None:
        return False

    channel = bot.get_channel(int(tournament["channel_id"]))
    if channel is None:
        try:
            channel = await bot.fetch_channel(int(tournament["channel_id"]))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return False
    if not isinstance(channel, discord.TextChannel):
        return False

    try:
        message = await channel.fetch_message(message_id)
        if not message.embeds:
            return False
        embed = message.embeds[0].copy()
        count = participant_count(message_id)
        settings = get_tournament_settings(message_id)
        limit_text = f"/{settings['player_limit']}" if settings else ""
        count_text = f"**{count}{limit_text}** registered"
        field_index = next(
            (i for i, field in enumerate(embed.fields) if "REGISTERED PLAYERS" in field.name),
            None,
        )
        if field_index is None:
            field_name = f"{DEFAULT_EMOJIS['registered']} REGISTERED PLAYERS"
            embed.add_field(name=field_name, value=count_text, inline=False)
        else:
            # Preserva o emoji personalizado que o influencer usou no anuncio.
            field_name = embed.fields[field_index].name
            embed.set_field_at(
                field_index,
                name=field_name,
                value=count_text,
                inline=False,
            )
        await message.edit(embed=embed)
        return True
    except (discord.NotFound, discord.Forbidden, discord.HTTPException) as error:
        print(f"[ERRO CONTADOR TORNEIO] {type(error).__name__}: {error}")
        return False


# ============================================================
# INSCRICAO DE EQUIPES (2v2 / 3v3 / 4v4)
# ============================================================
class TeamMemberSelect(discord.ui.UserSelect):
    def __init__(self, required_members: int) -> None:
        super().__init__(
            placeholder=f"Selecione {required_members} companheiro(s) de equipe...",
            min_values=required_members,
            max_values=required_members,
            custom_id="stumble_exe:tournament:team_members",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if isinstance(self.view, TeamSignupView):
            self.view.selected_members = list(self.values)
        await interaction.response.defer()


class TeamSignupView(discord.ui.View):
    def __init__(
        self,
        cog: "Torneios",
        message_id: int,
        team_size: int,
    ) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.message_id = message_id
        self.team_size = team_size
        self.selected_members: list[discord.User] = []
        self.add_item(TeamMemberSelect(team_size - 1))

    @discord.ui.button(
        label="Confirm Team Registration",
        emoji="✅",
        style=discord.ButtonStyle.success,
    )
    async def confirm_team(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "Team registration is only available inside the tournament server.",
                ephemeral=True,
            )
            return

        tournament = get_tournament(self.message_id)
        settings = get_tournament_settings(self.message_id)
        if tournament is None or settings is None:
            await interaction.response.send_message(
                "This tournament could not be found. Please contact the organizer.",
                ephemeral=True,
            )
            return

        if len(self.selected_members) != self.team_size - 1:
            await interaction.response.send_message(
                f"Select exactly {self.team_size - 1} teammate(s) before confirming.",
                ephemeral=True,
            )
            return

        member_ids = [interaction.user.id]
        active_teammates: list[discord.Member] = []
        for selected in self.selected_members:
            if selected.id == interaction.user.id:
                await interaction.response.send_message(
                    "You are already included as the team captain. Select other members.",
                    ephemeral=True,
                )
                return
            # UserSelect fornece um objeto User, mas ele pode nao estar no cache
            # local do bot. Isso acontece especialmente quando o Members Intent
            # esta desativado. Consulte a API do Discord antes de concluir que
            # a pessoa saiu do servidor.
            member = interaction.guild.get_member(selected.id)
            if member is None:
                try:
                    member = await interaction.guild.fetch_member(selected.id)
                except discord.NotFound:
                    await interaction.response.send_message(
                        f"{selected} nao foi encontrado neste servidor. Atualize a selecao e tente novamente.",
                        ephemeral=True,
                    )
                    return
                except discord.Forbidden:
                    await interaction.response.send_message(
                        "Nao consegui verificar esse membro. Confira as permissoes do bot e tente novamente.",
                        ephemeral=True,
                    )
                    return
                except discord.HTTPException as error:
                    print(f"[ERRO AO VALIDAR MEMBRO] {type(error).__name__}: {error}")
                    await interaction.response.send_message(
                        "O Discord nao conseguiu validar esse membro agora. Tente novamente em alguns instantes.",
                        ephemeral=True,
                    )
                    return
            if member.bot:
                await interaction.response.send_message(
                    "Bots cannot be registered as tournament players. Please select human members only.",
                    ephemeral=True,
                )
                return
            active_teammates.append(member)
            member_ids.append(member.id)
        self.selected_members = active_teammates

        success, reason = register_team(
            self.message_id,
            member_ids,
            interaction.user.id,
            int(settings["player_limit"]),
        )
        if not success:
            if reason == "full":
                message = "This tournament is full. There are no complete team slots left."
            elif reason == "already_registered":
                message = "At least one selected player is already registered in this tournament."
            else:
                message = "The selected team is invalid. Please try again."
            await interaction.response.send_message(message, ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        await update_registration_counter(self.cog.bot, self.message_id)

        dm_sent = 0
        dm_failed = 0
        users: list[discord.abc.User] = [interaction.user, *self.selected_members]
        for user in users:
            sent = await self.cog.send_registration_dm(
                user,
                str(tournament["title"]),
                interaction.guild,
                registered=True,
                added_by=interaction.user if user.id != interaction.user.id else None,
                details=settings,
            )
            if sent:
                dm_sent += 1
            else:
                dm_failed += 1

        for child in self.children:
            child.disabled = True
        await interaction.edit_original_response(
            content=(
                f"Your team has been registered successfully! **{len(member_ids)}** players added.\n"
                f"Confirmation DMs sent: **{dm_sent}**. Failed: **{dm_failed}**."
            ),
            view=self,
        )

    @discord.ui.button(
        label="Cancel",
        emoji="✖️",
        style=discord.ButtonStyle.secondary,
    )
    async def cancel_team(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content="Team registration cancelled.", view=self
        )


# ============================================================
# BOTAO PUBLICO: INSCREVER / CANCELAR / GERENCIAR
# ============================================================
class TournamentSignupView(discord.ui.View):
    def __init__(self, cog: "Torneios") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="Sign Up",
        emoji="✅",
        style=discord.ButtonStyle.success,
        custom_id="stumble_exe:tournament:signup:v1",
    )
    async def signup(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if interaction.message is None:
            await interaction.response.send_message("Nao consegui identificar este torneio.", ephemeral=True)
            return

        tournament = get_tournament(interaction.message.id)
        if tournament is None:
            await interaction.response.send_message(
                "Este anuncio nao esta registrado no sistema de inscricoes.", ephemeral=True
            )
            return

        settings = get_tournament_settings(interaction.message.id)
        if settings is not None and int(settings["team_size"]) > 1:
            await interaction.response.send_message(
                f"**Team registration — {settings['team_size']}v{settings['team_size']}**\n"
                f"You are the team captain. Select **{int(settings['team_size']) - 1}** other server member(s), "
                "then confirm your registration. Every player will receive a DM.",
                view=TeamSignupView(
                    self.cog,
                    interaction.message.id,
                    int(settings["team_size"]),
                ),
                ephemeral=True,
            )
            return

        added = add_participant(interaction.message.id, interaction.user.id, interaction.user.id)
        if not added:
            await interaction.response.send_message(
                "Voce ja esta inscrito neste torneio.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        await update_registration_counter(self.cog.bot, interaction.message.id)

        dm_sent = await self.cog.send_registration_dm(
            interaction.user,
            str(tournament["title"]),
            interaction.guild,
            registered=True,
        )
        message = "Sua inscricao foi confirmada!"
        message += " Enviamos uma confirmacao na sua DM." if dm_sent else (
            " Nao consegui enviar DM. Verifique se suas mensagens diretas estao abertas."
        )
        await interaction.followup.send(message, ephemeral=True)

    @discord.ui.button(
        label="Cancel Registration",
        emoji="❌",
        style=discord.ButtonStyle.secondary,
        custom_id="stumble_exe:tournament:cancel:v1",
    )
    async def cancel(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if interaction.message is None:
            await interaction.response.send_message("Nao consegui identificar este torneio.", ephemeral=True)
            return

        tournament = get_tournament(interaction.message.id)
        if tournament is None:
            await interaction.response.send_message(
                "Este anuncio nao esta registrado no sistema de inscricoes.", ephemeral=True
            )
            return

        captain_id, team_ids = get_team_membership(interaction.message.id, interaction.user.id)
        if captain_id is not None and team_ids and captain_id != interaction.user.id:
            await interaction.response.send_message(
                f"Only your team captain (<@{captain_id}>) can cancel the team's registration.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        removed_ids = remove_registration_or_team(interaction.message.id, interaction.user.id)
        if not removed_ids:
            await interaction.response.send_message(
                "Voce nao esta inscrito neste torneio.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        await update_registration_counter(self.cog.bot, interaction.message.id)
        dm_sent = 0
        for user_id in removed_ids:
            try:
                user = self.cog.bot.get_user(user_id) or await self.cog.bot.fetch_user(user_id)
                if await self.cog.send_registration_dm(
                    user,
                    str(tournament["title"]),
                    interaction.guild,
                    registered=False,
                ):
                    dm_sent += 1
            except (discord.NotFound, discord.HTTPException):
                pass
        message = (
            "The team registration has been cancelled. "
            if len(removed_ids) > 1 else "Sua inscricao foi cancelada. "
        )
        message += f"Confirmation DMs sent: {dm_sent}/{len(removed_ids)}."
        await interaction.followup.send(message, ephemeral=True)

    @discord.ui.button(
        label="Manage Participants",
        emoji="👥",
        style=discord.ButtonStyle.primary,
        custom_id="stumble_exe:tournament:manage:v1",
    )
    async def manage(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if interaction.message is None:
            await interaction.response.send_message("Nao consegui identificar este torneio.", ephemeral=True)
            return
        tournament = get_tournament(interaction.message.id)
        if tournament is None:
            await interaction.response.send_message(
                "Este anuncio nao esta registrado no sistema de inscricoes.", ephemeral=True
            )
            return
        if not self.cog.can_manage_tournament(interaction.user, tournament):
            await interaction.response.send_message(
                "Somente quem criou este torneio pode gerenciar os inscritos.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"**Participant management — {tournament['title']}**\n"
            "Selecione membros no menu e escolha adicionar ou remover. "
            "Voce tambem pode listar os inscritos ou enviar uma mensagem por DM.",
            view=ManageParticipantsView(self.cog, interaction.message.id),
            ephemeral=True,
        )


# ============================================================
# PAINEL PRIVADO DO ORGANIZADOR
# ============================================================
class ParticipantUserSelect(discord.ui.UserSelect):
    def __init__(self) -> None:
        super().__init__(
            placeholder="Selecione os membros...",
            min_values=1,
            max_values=25,
            custom_id="stumble_exe:tournament:select_users",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if isinstance(view, ManageParticipantsView):
            view.selected_users = list(self.values)
        await interaction.response.defer()


class ManageParticipantsView(discord.ui.View):
    def __init__(self, cog: "Torneios", message_id: int) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.message_id = message_id
        self.selected_users: list[discord.User] = []
        self.add_item(ParticipantUserSelect())

    async def _validate_manager(self, interaction: discord.Interaction) -> bool:
        tournament = get_tournament(self.message_id)
        if tournament is None:
            await interaction.response.send_message("Este torneio nao foi encontrado.", ephemeral=True)
            return False
        if not self.cog.can_manage_tournament(interaction.user, tournament):
            await interaction.response.send_message("Voce nao pode gerenciar este torneio.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Add selected", emoji="➕", style=discord.ButtonStyle.success)
    async def add_selected(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._validate_manager(interaction):
            return
        if not self.selected_users:
            await interaction.response.send_message("Selecione pelo menos um membro primeiro.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)

        added = 0
        already_registered = 0
        settings = get_tournament_settings(self.message_id)
        for user in self.selected_users:
            if settings and participant_count(self.message_id) >= int(settings["player_limit"]):
                already_registered += 1
                continue
            if add_participant(self.message_id, user.id, interaction.user.id):
                added += 1
                tournament = get_tournament(self.message_id)
                if tournament:
                    await self.cog.send_registration_dm(
                        user,
                        str(tournament["title"]),
                        interaction.guild,
                        registered=True,
                        added_by=interaction.user,
                        details=settings,
                    )
            else:
                already_registered += 1

        await update_registration_counter(self.cog.bot, self.message_id)
        self.selected_users.clear()
        await interaction.followup.send(
            f"Adicionados: **{added}**. Ja inscritos: **{already_registered}**.",
            ephemeral=True,
        )

    @discord.ui.button(label="Remove selected", emoji="➖", style=discord.ButtonStyle.danger)
    async def remove_selected(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._validate_manager(interaction):
            return
        if not self.selected_users:
            await interaction.response.send_message("Selecione pelo menos um membro primeiro.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)

        removed_ids: set[int] = set()
        not_registered = 0
        tournament = get_tournament(self.message_id)
        for selected_user in self.selected_users:
            if selected_user.id in removed_ids:
                continue
            removed = remove_registration_or_team(self.message_id, selected_user.id)
            if removed:
                removed_ids.update(removed)
                if tournament:
                    for user_id in removed:
                        try:
                            user = self.cog.bot.get_user(user_id) or await self.cog.bot.fetch_user(user_id)
                            await self.cog.send_registration_dm(
                                user,
                                str(tournament["title"]),
                                interaction.guild,
                                registered=False,
                                removed_by=interaction.user,
                            )
                        except (discord.NotFound, discord.HTTPException):
                            pass
            else:
                not_registered += 1

        await update_registration_counter(self.cog.bot, self.message_id)
        self.selected_users.clear()
        await interaction.followup.send(
            f"Removed: **{len(removed_ids)}**. Already absent or capacity reached: **{not_registered}**.",
            ephemeral=True,
        )

    @discord.ui.button(label="List participants", emoji="📋", style=discord.ButtonStyle.secondary)
    async def list_participants(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._validate_manager(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        ids = get_participant_ids(self.message_id)
        if not ids:
            await interaction.followup.send("Ainda nao ha participantes inscritos.", ephemeral=True)
            return
        mentions = [f"<@{user_id}> (`{user_id}`)" for user_id in ids]
        chunks: list[str] = []
        current = ""
        for entry in mentions:
            if len(current) + len(entry) + 1 > 1800:
                chunks.append(current)
                current = ""
            current += entry + "\n"
        if current:
            chunks.append(current)
        await interaction.followup.send(
            f"**Inscritos ({len(ids)}):**\n" + chunks[0],
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        for chunk in chunks[1:]:
            await interaction.followup.send(chunk, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="DM participants", emoji="✉️", style=discord.ButtonStyle.primary)
    async def dm_participants(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._validate_manager(interaction):
            return
        tournament = get_tournament(self.message_id)
        if tournament is None:
            await interaction.response.send_message("Este torneio nao foi encontrado.", ephemeral=True)
            return
        await interaction.response.send_modal(
            ParticipantsBroadcastModal(self.cog, self.message_id, str(tournament["title"]))
        )


class ParticipantsBroadcastModal(discord.ui.Modal):
    def __init__(self, cog: "Torneios", message_id: int, tournament_title: str) -> None:
        super().__init__(title="Enviar DM aos inscritos", timeout=300)
        self.cog = cog
        self.message_id = message_id
        self.tournament_title = tournament_title
        self.message_input = discord.ui.TextInput(
            label="Mensagem para os participantes",
            placeholder="Digite o aviso que todos os inscritos receberao...",
            style=discord.TextStyle.paragraph,
            min_length=1,
            max_length=1500,
            required=True,
        )
        self.add_item(self.message_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        tournament = get_tournament(self.message_id)
        if tournament is None or not self.cog.can_manage_tournament(interaction.user, tournament):
            await interaction.response.send_message("Voce nao pode enviar mensagens por este torneio.", ephemeral=True)
            return

        participant_ids = get_participant_ids(self.message_id)
        if not participant_ids:
            await interaction.response.send_message("Nao ha inscritos para receber a mensagem.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        delivered = 0
        failed = 0
        content = self.message_input.value.strip()
        for user_id in participant_ids:
            try:
                user = self.cog.bot.get_user(user_id) or await self.cog.bot.fetch_user(user_id)
                dm_embed = discord.Embed(
                    title=f"Tournament Update — {self.tournament_title}"[:256],
                    description=content[:4000],
                    color=EMBED_COLOR,
                    timestamp=datetime.now(timezone.utc),
                )
                await user.send(embed=dm_embed)
                delivered += 1
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                failed += 1

        await interaction.followup.send(
            f"DMs enviadas: **{delivered}**. Nao foi possivel enviar: **{failed}**.",
            ephemeral=True,
        )


# ============================================================
# PAINEL INTERATIVO PARA INFLUENCERS CRIAREM TORNEIOS
# ============================================================
TOURNAMENT_MAPS = [
    "Block Dash",
    "Laser Tracer",
    "Block Dash Legendary",
    "Rush Hour",
    "Honey Drop",
    "Lava Land",
    "Cannon Climb",
    "Floor Flip",
    "Space Race",
    "Super Slide",
    "Bot Bash",
    "Pivot Push",
    "Spin Go Round",
    "Tile Fall",
    "Stumble Soccer",
    "Jungle Roll",
    "Paint Splash",
]


class TournamentMapSelect(discord.ui.Select):
    def __init__(self) -> None:
        super().__init__(
            placeholder="Choose the tournament map...",
            min_values=1,
            max_values=1,
            options=[discord.SelectOption(label=name, value=name) for name in TOURNAMENT_MAPS],
            custom_id="stumble_exe:tournament_builder:map",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if isinstance(self.view, TournamentBuilderView):
            self.view.map_name = self.values[0]
        await interaction.response.defer()


class TournamentPlayerLimitSelect(discord.ui.Select):
    def __init__(self) -> None:
        super().__init__(
            placeholder="Choose total player slots (16–32)...",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(label=f"{count} players", value=str(count))
                for count in range(16, 33)
            ],
            custom_id="stumble_exe:tournament_builder:player_limit",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if isinstance(self.view, TournamentBuilderView):
            self.view.player_limit = int(self.values[0])
        await interaction.response.defer()


class TournamentFormatSelect(discord.ui.Select):
    def __init__(self) -> None:
        super().__init__(
            placeholder="Choose team format...",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(label="2v2 — 2 players per team", value="2"),
                discord.SelectOption(label="3v3 — 3 players per team", value="3"),
                discord.SelectOption(label="4v4 — 4 players per team", value="4"),
            ],
            custom_id="stumble_exe:tournament_builder:format",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if isinstance(self.view, TournamentBuilderView):
            self.view.team_size = int(self.values[0])
        await interaction.response.defer()


class TournamentBuilderView(discord.ui.View):
    def __init__(self, cog: "Torneios") -> None:
        super().__init__(timeout=600)
        self.cog = cog
        self.map_name: Optional[str] = None
        self.player_limit: Optional[int] = None
        self.team_size: Optional[int] = None
        self.add_item(TournamentMapSelect())
        self.add_item(TournamentPlayerLimitSelect())
        self.add_item(TournamentFormatSelect())

    @discord.ui.button(
        label="Continue",
        emoji="➡️",
        style=discord.ButtonStyle.primary,
    )
    async def continue_builder(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not self.map_name or not self.player_limit or not self.team_size:
            await interaction.response.send_message(
                "Choose a map, player limit, and team format first.", ephemeral=True
            )
            return
        if self.player_limit % self.team_size != 0:
            valid_limits = [
                str(value) for value in range(16, 33)
                if value % self.team_size == 0
            ]
            await interaction.response.send_message(
                f"For **{self.team_size}v{self.team_size}**, the player limit must fit complete teams. "
                f"Choose one of: **{', '.join(valid_limits)}**.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            TournamentDetailsModal(
                self.cog,
                map_name=self.map_name,
                player_limit=self.player_limit,
                team_size=self.team_size,
            )
        )


class TournamentCreationPanelView(discord.ui.View):
    def __init__(self, cog: "Torneios") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="Create Tournament",
        emoji="🏆",
        style=discord.ButtonStyle.success,
        custom_id="stumble_exe:tournament_builder:open:v1",
    )
    async def create_tournament(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not isinstance(interaction.user, discord.Member) or not self.cog.member_can_create(interaction.user):
            await interaction.response.send_message(
                "This tournament builder is reserved for authorized Stumble EXE influencers.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            "## Tournament Setup\nChoose the map, total player slots, and team format. "
            "You will enter the event details in the next step.",
            view=TournamentBuilderView(self.cog),
            ephemeral=True,
        )


class TournamentDetailsModal(discord.ui.Modal):
    def __init__(
        self,
        cog: "Torneios",
        *,
        map_name: str,
        player_limit: int,
        team_size: int,
    ) -> None:
        super().__init__(title="Tournament Details", timeout=300)
        self.cog = cog
        self.map_name = map_name
        self.player_limit = player_limit
        self.team_size = team_size

        self.name_input = discord.ui.TextInput(
            label="Tournament name",
            placeholder="Example: STUMBLE EXE WEEKLY CUP",
            min_length=2,
            max_length=100,
            required=True,
        )
        self.start_input = discord.ui.TextInput(
            label="Start date and time",
            placeholder="Example: 20/12/2026 at 18:00 BRT",
            min_length=2,
            max_length=100,
            required=True,
        )
        self.region_input = discord.ui.TextInput(
            label="Region",
            placeholder="Example: South America (SA)",
            max_length=100,
            required=False,
        )
        self.room_input = discord.ui.TextInput(
            label="Room code (optional)",
            placeholder="Leave blank if the room is not available yet",
            max_length=50,
            required=False,
        )
        self.thumbnail_input = discord.ui.TextInput(
            label="Thumbnail image URL (optional)",
            placeholder="https://...",
            max_length=500,
            required=False,
        )
        for item in (
            self.name_input,
            self.start_input,
            self.region_input,
            self.room_input,
            self.thumbnail_input,
        ):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "This action can only be used inside the server.", ephemeral=True
            )
            return
        if not self.cog.member_can_create(interaction.user):
            await interaction.response.send_message(
                "You are no longer authorized to create tournaments.", ephemeral=True
            )
            return

        announcement_channel = await self.cog.get_tournament_channel(interaction.guild)
        if announcement_channel is None:
            await interaction.response.send_message(
                "The announcement channel is not configured. Set TOURNAMENT_CHANNEL_ID in torneios.py.",
                ephemeral=True,
            )
            return

        thumbnail_url = self.thumbnail_input.value.strip()
        if thumbnail_url and not thumbnail_url.lower().startswith("https://"):
            await interaction.response.send_message(
                "The thumbnail URL must start with https://. You can upload the image to Discord and paste its link.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        title = self.name_input.value.strip()
        starts_at = self.start_input.value.strip()
        region = self.region_input.value.strip() or None
        room_code = self.room_input.value.strip() or None
        team_format = f"{self.team_size}v{self.team_size}"

        embed = discord.Embed(
            title=f"{DEFAULT_EMOJIS['title']} {title}"[:256],
            description=(
                f"**{DEFAULT_EMOJIS['announcement']} NEW TOURNAMENT SCHEDULED**\n\n"
                "A new tournament has been scheduled. Build your team and sign up below."
            ),
            color=EMBED_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        if region:
            embed.add_field(
                name=f"{DEFAULT_EMOJIS['region']} REGION",
                value=region[:1024],
                inline=False,
            )
        embed.add_field(name=f"{DEFAULT_EMOJIS['information']} INFORMATION", value="​", inline=False)
        embed.add_field(name=f"{DEFAULT_EMOJIS['maps']} MAP", value=self.map_name, inline=True)
        embed.add_field(name=f"{DEFAULT_EMOJIS['mode']} TEAM FORMAT", value=team_format, inline=True)
        embed.add_field(
            name=f"{DEFAULT_EMOJIS['players']} PLAYERS",
            value=f"0/{self.player_limit}",
            inline=True,
        )
        embed.add_field(name=f"{DEFAULT_EMOJIS['hours']} HOURS", value="​", inline=False)
        embed.add_field(name=f"{DEFAULT_EMOJIS['starts']} STARTS", value=starts_at[:1024], inline=False)
        if room_code:
            embed.add_field(name=f"{DEFAULT_EMOJIS['room']} ROOM CODE", value=room_code[:1024], inline=False)
        embed.add_field(
            name=f"{DEFAULT_EMOJIS['registered']} REGISTERED PLAYERS",
            value=f"**0/{self.player_limit}** registered",
            inline=False,
        )
        embed.add_field(
            name=f"{DEFAULT_EMOJIS['host']} HOSTED BY",
            value=interaction.user.mention,
            inline=False,
        )
        embed.set_footer(text="STUMBLE EXE • Official Tournament Announcement")
        if thumbnail_url:
            embed.set_thumbnail(url=thumbnail_url)

        try:
            message = await announcement_channel.send(
                embed=embed,
                view=TournamentSignupView(self.cog),
                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
            )
            save_tournament(
                message.id,
                interaction.guild.id,
                announcement_channel.id,
                interaction.user.id,
                title,
            )
            save_tournament_settings(
                message.id,
                map_name=self.map_name,
                player_limit=self.player_limit,
                team_size=self.team_size,
                region=region,
                starts_at=starts_at,
            )
            await interaction.followup.send(
                f"Tournament published in {announcement_channel.mention}!\n"
                f"Map: **{self.map_name}** • Format: **{team_format}** • Slots: **{self.player_limit}**",
                ephemeral=True,
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "I do not have permission to send messages or embeds in the tournament announcement channel.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            print(f"[TOURNAMENT BUILDER ERROR] {type(error).__name__}: {error}")
            await interaction.followup.send(
                "Discord returned an error while publishing the tournament. Please try again.",
                ephemeral=True,
            )


# ============================================================
# COG PRINCIPAL
# ============================================================
class Torneios(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        init_database()
        # Views persistentes continuam funcionando apos reiniciar o bot.
        self.bot.add_view(TournamentSignupView(self))
        self.bot.add_view(TournamentCreationPanelView(self))

    def member_can_create(self, member: discord.Member) -> bool:
        if ALLOW_ADMINS and member.guild_permissions.administrator:
            return True
        allowed_role_ids = {role_id for role_id in INFLUENCER_ROLE_IDS if role_id > 0}
        return any(role.id in allowed_role_ids for role in member.roles)

    @staticmethod
    def can_manage_tournament(
        user: discord.abc.User, tournament: dict[str, int | str]
    ) -> bool:
        # O criador do torneio pode gerenciar; administradores sao suporte de emergencia.
        if user.id == int(tournament["host_id"]):
            return True
        return isinstance(user, discord.Member) and user.guild_permissions.administrator

    async def send_registration_dm(
        self,
        user: discord.abc.User,
        tournament_title: str,
        guild: Optional[discord.Guild],
        *,
        registered: bool,
        added_by: Optional[discord.abc.User] = None,
        removed_by: Optional[discord.abc.User] = None,
        details: Optional[dict[str, int | str | None]] = None,
    ) -> bool:
        if registered:
            description = f"Sua inscricao em **{tournament_title}** foi confirmada."
            if added_by is not None and added_by.id != user.id:
                description = (
                    f"You were added as a participant in **{tournament_title}** "
                    f"by {added_by} ({added_by.id})."
                )
            if details:
                description += (
                    f"\n\n**Map:** {details.get('map_name', 'N/A')}"
                    f"\n**Team format:** {details.get('team_size', 'N/A')}v{details.get('team_size', 'N/A')}"
                    f"\n**Players:** {details.get('player_limit', 'N/A')}"
                    f"\n**Region:** {details.get('region') or 'Not specified'}"
                    f"\n**Starts:** {details.get('starts_at') or 'Not specified'}"
                )
            title = "Tournament Registration Confirmed"
        else:
            description = f"Sua inscricao em **{tournament_title}** foi cancelada."
            if removed_by is not None:
                description += f"\nAcao realizada por: {removed_by}."
            title = "Tournament Registration Removed"

        embed = discord.Embed(
            title=title,
            description=description,
            color=EMBED_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        if guild is not None:
            embed.set_footer(text=guild.name)
        try:
            await user.send(embed=embed)
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    async def get_tournament_channel(
        self, guild: discord.Guild
    ) -> discord.TextChannel | None:
        if not TOURNAMENT_CHANNEL_ID:
            return None
        channel = guild.get_channel(TOURNAMENT_CHANNEL_ID)
        if channel is None:
            try:
                channel = await guild.fetch_channel(TOURNAMENT_CHANNEL_ID)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return None
        return channel if isinstance(channel, discord.TextChannel) else None

    @app_commands.command(
        name="painel_torneios",
        description="Publica o painel de criacao de torneios para influencers em um canal.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(canal="Canal onde os influencers poderao abrir o criador de torneios.")
    async def painel_torneios(
        self,
        interaction: discord.Interaction,
        canal: discord.TextChannel,
    ) -> None:
        embed = discord.Embed(
            title="🏆 STUMBLE EXE | TOURNAMENT CREATOR",
            description=(
                "Authorized influencers can use the button below to publish a tournament.\n\n"
                "**Available settings**\n"
                "• Select a map from the list.\n"
                "• Choose between 16 and 32 total player slots.\n"
                "• Select 2v2, 3v3, or 4v4 team format.\n"
                "• Add the tournament name, region, start time, room code, and thumbnail.\n\n"
                "The tournament will be published in the configured announcement channel."
            ),
            color=EMBED_COLOR,
        )
        embed.set_footer(text="STUMBLE EXE • Influencer Tools")
        try:
            await canal.send(embed=embed, view=TournamentCreationPanelView(self))
            await interaction.response.send_message(
                f"Tournament creation panel published in {canal.mention}.",
                ephemeral=True,
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "I do not have permission to send messages and embeds in that channel.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            print(f"[TOURNAMENT PANEL ERROR] {type(error).__name__}: {error}")
            await interaction.response.send_message(
                "Discord returned an error while publishing the panel.",
                ephemeral=True,
            )

    @app_commands.command(
        name="criartorneio",
        description="Cria um anuncio completo e personalizado de torneio.",
    )
    @app_commands.guild_only()
    @app_commands.describe(
        nome="Nome do torneio ou confronto. Ex.: STUMBLE BEAST X STUMBLE WAVE.",
        horario_inicio="Horario/data de inicio. Ex.: 11/11/2026 14:15.",
        modo="Modo do torneio. Ex.: 2v2, Solo, Squad.",
        jogadores="Quantidade de jogadores. Ex.: 64/64 ou 32.",
        codigo_sala="Codigo da sala. Pode deixar vazio se ainda nao estiver disponivel.",
        anuncio="Texto curto do anuncio. Ex.: NEW TOURNAMENT SCHEDULED.",
        descricao="Descricao ou mensagem para os participantes.",
        regiao="Regiao do torneio. Ex.: South America (SA).",
        equipes_formadas="Equipes formadas. Ex.: 20/32.",
        horario_inscricoes="Data/horario das inscricoes. Ex.: 11/11/2026 13:18.",
        premio_primeiro="Premio do 1st place. Ex.: 15,000 Gems.",
        premio_segundo="Premio do 2nd place. Ex.: 10,000 Gems.",
        premio_terceiro="Premio do 3rd place. Ex.: 5,000 Gems.",
        premio_4_8="Premio do 4th-8th place.",
        premio_9_10="Premio do 9th-10th place.",
        fases="Quantidade de fases. Ex.: 1.",
        mapas="Mapas do torneio. Ex.: Rush Hour.",
        rodadas="Quantidade de rodadas. Ex.: 5.",
        thumbnail="Anexe uma imagem para aparecer como thumbnail do anuncio.",
        emojis="Personalize emojis: region=🌎;mode=🎮;players=👥. Veja todas as chaves no codigo.",
    )
    async def criartorneio(
        self,
        interaction: discord.Interaction,
        nome: app_commands.Range[str, 1, 100],
        horario_inicio: app_commands.Range[str, 1, 100],
        modo: app_commands.Range[str, 1, 50],
        jogadores: app_commands.Range[str, 1, 50],
        codigo_sala: Optional[app_commands.Range[str, 1, 50]] = None,
        anuncio: Optional[app_commands.Range[str, 1, 150]] = None,
        descricao: Optional[app_commands.Range[str, 1, 1000]] = None,
        regiao: Optional[app_commands.Range[str, 1, 100]] = None,
        equipes_formadas: Optional[app_commands.Range[str, 1, 50]] = None,
        horario_inscricoes: Optional[app_commands.Range[str, 1, 100]] = None,
        premio_primeiro: Optional[app_commands.Range[str, 1, 100]] = None,
        premio_segundo: Optional[app_commands.Range[str, 1, 100]] = None,
        premio_terceiro: Optional[app_commands.Range[str, 1, 100]] = None,
        premio_4_8: Optional[app_commands.Range[str, 1, 100]] = None,
        premio_9_10: Optional[app_commands.Range[str, 1, 100]] = None,
        fases: Optional[app_commands.Range[str, 1, 100]] = None,
        mapas: Optional[app_commands.Range[str, 1, 200]] = None,
        rodadas: Optional[app_commands.Range[str, 1, 100]] = None,
        thumbnail: Optional[discord.Attachment] = None,
        emojis: Optional[app_commands.Range[str, 1, 1000]] = None,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "Este comando so pode ser usado dentro de um servidor.", ephemeral=True
            )
            return
        if not self.member_can_create(interaction.user):
            await interaction.response.send_message(
                "Voce nao tem permissao para criar torneios. Este comando e exclusivo para influencers autorizados.",
                ephemeral=True,
            )
            return

        channel = await self.get_tournament_channel(interaction.guild)
        if channel is None:
            await interaction.response.send_message(
                "O canal de torneios nao foi configurado ou nao foi encontrado. "
                "Defina TOURNAMENT_CHANNEL_ID no inicio de torneios.py.",
                ephemeral=True,
            )
            return

        if thumbnail is not None:
            content_type = (thumbnail.content_type or "").lower()
            if not content_type.startswith("image/"):
                await interaction.response.send_message(
                    "A thumbnail precisa ser um arquivo de imagem (PNG, JPG, WEBP, GIF etc.).",
                    ephemeral=True,
                )
                return
            if thumbnail.size > 8 * 1024 * 1024:
                await interaction.response.send_message(
                    "A thumbnail precisa ter no maximo 8 MB.", ephemeral=True
                )
                return

        await interaction.response.defer(ephemeral=True, thinking=True)

        emoji_map = parse_custom_emojis(emojis)
        tournament_title = clean_text(nome, 100) or "Tournament"
        announcement = clean_text(anuncio, 150) or "NEW TOURNAMENT SCHEDULED"
        description = clean_text(descricao, 1000) or "A new tournament has been scheduled. Get ready to compete!"

        embed = discord.Embed(
            title=f"{emoji_map['title']} {tournament_title}"[:256],
            description=f"**{emoji_map['announcement']} {announcement}**\n\n{description}"[:4096],
            color=EMBED_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        add_value_field(embed, "REGION", regiao, emoji_map["region"])

        add_section(embed, "INFORMATION", emoji_map["information"])
        add_value_field(embed, "MODE", modo, emoji_map["mode"], inline=True)
        add_value_field(embed, "PLAYERS", jogadores, emoji_map["players"], inline=True)
        add_value_field(embed, "FORMED TEAMS", equipes_formadas, emoji_map["teams"], inline=True)
        add_value_field(embed, "ROOM CODE", codigo_sala, emoji_map["room"])

        add_section(embed, "HOURS", emoji_map["hours"])
        add_value_field(embed, "SIGN-UPS", horario_inscricoes, emoji_map["signups"])
        add_value_field(embed, "STARTS", horario_inicio, emoji_map["starts"])

        prize_values = [
            ("1ST PLACE", premio_primeiro, "first"),
            ("2ND PLACE", premio_segundo, "second"),
            ("3RD PLACE", premio_terceiro, "third"),
            ("4TH-8TH PLACE", premio_4_8, "fourth"),
            ("9TH-10TH PLACE", premio_9_10, "fifth"),
        ]
        if any(clean_text(value) for _, value, _ in prize_values):
            add_section(embed, "PRIZEPOOL", emoji_map["prizepool"])
            for label, value, emoji_key in prize_values:
                add_value_field(embed, label, value, emoji_map[emoji_key])

        if any(clean_text(value) for value in (fases, mapas, rodadas)):
            add_section(embed, "TOURNAMENT BREAKDOWN", emoji_map["breakdown"])
            add_value_field(embed, "PHASES", fases, emoji_map["phases"], inline=True)
            add_value_field(embed, "MAPS", mapas, emoji_map["maps"], inline=True)
            add_value_field(embed, "ROUNDS", rodadas, emoji_map["rounds"], inline=True)

        add_value_field(embed, "HOSTED BY", interaction.user.mention, emoji_map["host"])
        embed.add_field(
            name=f"{emoji_map['registered']} REGISTERED PLAYERS",
            value="**0** registered",
            inline=False,
        )
        embed.set_footer(text="STUMBLE EXE • Official Tournament Announcement")

        thumbnail_file: discord.File | None = None
        if thumbnail is not None:
            try:
                image_bytes = await thumbnail.read()
                filename = re.sub(r"[^A-Za-z0-9_.-]", "_", thumbnail.filename) or "tournament_thumbnail.png"
                thumbnail_file = discord.File(io.BytesIO(image_bytes), filename=filename)
                embed.set_thumbnail(url=f"attachment://{filename}")
            except (discord.HTTPException, OSError) as error:
                print(f"[ERRO THUMBNAIL] {type(error).__name__}: {error}")
                await interaction.followup.send(
                    "Nao consegui ler a imagem enviada como thumbnail. Tente outro arquivo.",
                    ephemeral=True,
                )
                return

        try:
            send_kwargs = {
                "embed": embed,
                "view": TournamentSignupView(self),
                "allowed_mentions": discord.AllowedMentions.none(),
            }
            if thumbnail_file is not None:
                send_kwargs["file"] = thumbnail_file
            message = await channel.send(**send_kwargs)
            save_tournament(
                message.id,
                interaction.guild.id,
                channel.id,
                interaction.user.id,
                tournament_title,
            )
            await interaction.followup.send(
                f"Torneio publicado com sucesso em {channel.mention}.\n"
                f"Mensagem: ` {message.id} `",
                ephemeral=True,
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "Nao tenho permissao para enviar mensagens, embeds ou anexos no canal de torneios.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            print(f"[ERRO TORNEIO] {type(error).__name__}: {error}")
            await interaction.followup.send(
                "O Discord retornou um erro ao publicar o torneio. Confira os campos e tente novamente.",
                ephemeral=True,
            )

    @painel_torneios.error
    async def painel_torneios_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "Only server administrators can publish the tournament creation panel."
        else:
            print(f"[ERRO /painel_torneios] {type(error).__name__}: {error}")
            message = "An error occurred while publishing the tournament panel. Check the bot console."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    @criartorneio.error
    async def criartorneio_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        print(f"[ERRO /criartorneio] {type(error).__name__}: {error}")
        message = "Ocorreu um erro ao criar o torneio. Confira o terminal do bot."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Torneios(bot))
