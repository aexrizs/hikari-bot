main.py
import os
import discord
from discord.ext import commands

# Hikari Configuration
TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.members = True

class Hikari(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None
        )

    async def setup_hook(self):
        # Load all command modules
        if os.path.isdir("cogs"):
            for filename in os.listdir("cogs"):
                if filename.endswith(".py") and not filename.startswith("_"):
                    await self.load_extension(f"cogs.{filename[:-3]}")

        # Register slash commands
        await self.tree.sync()

bot = Hikari()

@bot.event
async def on_ready():
    print(f"Hikari is online as {bot.user}")
    print(f"Connected to {len(bot.guilds)} servers.")

@bot.tree.command(name="ping", description="Check Hikari's response time.")
async def ping(interaction: discord.Interaction):
    latency = round(bot.latency * 1000)

    embed = discord.Embed(
        title="Hikari • Connection",
        description=f"**Pong!**\nResponse time: `{latency}ms`",
        color=discord.Color.dark_grey()
    )

    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="help", description="View Hikari's command information.")
async def help_command(interaction: discord.Interaction):
    embed = discord.Embed(
        title="Hikari • Command Center",
        description=(
            "Welcome to Hikari.\n"
            "Your multipurpose server assistant."
        ),
        color=discord.Color.dark_grey()
    )

    embed.add_field(
        name="Available Categories",
        value=(
            "Moderation\n"
            "Utility\n"
            "Economy\n"
            "Social\n"
            "Server Management\n"
            "Fun & Games"
        ),
        inline=False
    )

    embed.set_footer(text="Hikari • Multipurpose Discord Bot")

    await interaction.response.send_message(embed=embed, ephemeral=True)

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing.")

bot.run(TOKEN)
