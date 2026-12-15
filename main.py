import os
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
COGS_DIR = BASE_DIR / "cogs"
ENV_FILE = BASE_DIR / ".env"
load_dotenv(ENV_FILE)

TOKEN = os.getenv("TOKEN", "").strip()
PREFIX = os.getenv("PREFIX", "!").strip() or "!"

try:
    GUILD_ID = int(os.getenv("GUILD_ID", "0").strip() or "0")
except ValueError as exc:
    raise RuntimeError("GUILD_ID no .env precisa ser um numero inteiro.") from exc

# Deixe false para nao exigir intent privilegiado no Developer Portal.
# Para transcripts com o texto das mensagens, mude para true e ative
# Message Content Intent em Discord Developer Portal > Bot > Privileged Gateway Intents.
MESSAGE_CONTENT_INTENT = os.getenv("MESSAGE_CONTENT_INTENT", "false").lower() in {
    "1", "true", "yes", "sim", "on"
}


class TicketBot(commands.Bot):
    async def setup_hook(self) -> None:
        COGS_DIR.mkdir(parents=True, exist_ok=True)
        (COGS_DIR / "__init__.py").touch(exist_ok=True)

        loaded_cogs = 0
        failed_cogs = 0
        for file_path in sorted(COGS_DIR.rglob("*.py")):
            if file_path.name == "__init__.py":
                continue
            relative_path = file_path.relative_to(BASE_DIR).with_suffix("")
            if any(part.startswith("_") for part in relative_path.parts):
                continue
            extension = ".".join(relative_path.parts)
            try:
                await self.load_extension(extension)
                print(f"[COG CARREGADA] {extension}")
                loaded_cogs += 1
            except Exception as exc:
                failed_cogs += 1
                print(f"[ERRO NA COG] {extension}: {type(exc).__name__}: {exc}")

        print(f"\n[OK] {loaded_cogs} cog(s) carregada(s).")
        if failed_cogs:
            print(f"[AVISO] {failed_cogs} cog(s) falharam ao carregar.")

        try:
            if GUILD_ID:
                guild = discord.Object(id=GUILD_ID)
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
                print(
                    f"[OK] {len(synced)} comando(s) sincronizado(s) "
                    f"no servidor {GUILD_ID}."
                )
            else:
                synced = await self.tree.sync()
                print(f"[OK] {len(synced)} comando(s) global(is) sincronizado(s).")
        except Exception as exc:
            print(f"[ERRO AO SINCRONIZAR] {type(exc).__name__}: {exc}")


intents = discord.Intents.default()
intents.guilds = True
intents.message_content = MESSAGE_CONTENT_INTENT

bot = TicketBot(
    command_prefix=commands.when_mentioned_or(PREFIX),
    intents=intents,
)


@bot.event
async def on_ready() -> None:
    print("\n==============================")
    print("        TICKET BOT ONLINE")
    print("==============================")
    print(f"Bot: {bot.user}")
    print(f"ID: {bot.user.id}")
    print(f"Prefixo configurado: {PREFIX}")
    print(f"Servidor configurado: {GUILD_ID or 'sincronizacao global'}")
    print(f"Message Content Intent: {'ATIVADO' if MESSAGE_CONTENT_INTENT else 'desativado'}")
    print(f"Servidores conectados: {len(bot.guilds)}")


if __name__ == "__main__":
    if not TOKEN or TOKEN == "COLOQUE_SEU_TOKEN_AQUI":
        raise RuntimeError(
            "Token nao configurado. Abra o arquivo .env e preencha TOKEN "
            "com o token novo do bot."
        )
    try:
        bot.run(TOKEN)
    except KeyboardInterrupt:
        print("\n[INFO] Bot encerrado.")
