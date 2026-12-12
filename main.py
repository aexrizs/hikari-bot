main.py
import os
import discord
from discord.ext import commands
import sqlite3

db = sqlite3.connect("hikari_settings.sqlite3")

db.execute("""
CREATE TABLE IF NOT EXISTS prefixes (
    guild_id INTEGER PRIMARY KEY,
    prefix TEXT NOT NULL
)
""")
db.commit()


def get_prefix(bot, message):
    if message.guild is None:
        return commands.when_mentioned_or("!hk")(bot, message)

    result = db.execute(
        "SELECT prefix FROM prefixes WHERE guild_id = ?",
        (message.guild.id,)
    ).fetchone()

    prefix = result[0] if result else "!hk"

    return commands.when_mentioned_or(prefix)(bot, message)


TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

class Hikari(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix=get_prefix,
            intents=intents,
            help_command=None
        )

    async def setup_hook(self):
        if os.path.isdir("cogs"):
            for filename in os.listdir("cogs"):
                if filename.endswith(".py") and not filename.startswith("_"):
                    await self.load_extension(f"cogs.{filename[:-3]}")
        await self.tree.sync()

bot = Hikari()

@bot.event
async def on_ready():
    print(f"Hikari is online as {bot.user}")
    print(f"Connected to {len(bot.guilds)} servers.")

@bot.hybrid_command(name="ping", description="Check Hikari's response time.")
async def ping(ctx):
    latency = round(bot.latency * 1000)
    embed = discord.Embed(
        title="Hikari • Connection",
        description=f"**Pong!**\nResponse time: `{latency}ms`",
        color=discord.Color.dark_grey()
    )
    await ctx.send(embed=embed)

@bot.hybrid_command(name="help", description="View Hikari's commands.")
async def help_command(ctx):
    embed = discord.Embed(
        title="Hikari • Command Center",
        description="Welcome to Hikari.\nYour multipurpose server assistant.",
        color=discord.Color.dark_grey()
    )
    embed.add_field(
        name="Available Categories",
        value="Moderation\nUtility\nEconomy\nSocial\nServer Management\nFun & Games",
        inline=False
    )
    embed.set_footer(text="Hikari • Multipurpose Discord Bot")
    await ctx.send(embed=embed)

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing.")

bot.run(TOKEN)
