import discord
from discord.ext import commands
from discord import app_commands
import sqlite3
import time
import random

CURRENCY = "Hikari Coins"
SYMBOL = "HC"

db = sqlite3.connect("hikari_economy.sqlite3")
cursor = db.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS economy (
    guild_id INTEGER,
    user_id INTEGER,
    balance INTEGER DEFAULT 0,
    daily_time INTEGER DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
)
""")
db.commit()


def get_balance(guild_id, user_id):
    cursor.execute(
        "SELECT balance FROM economy WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id)
    )
    result = cursor.fetchone()

    if result is None:
        cursor.execute(
            "INSERT INTO economy (guild_id, user_id, balance) VALUES (?, ?, 0)",
            (guild_id, user_id)
        )
        db.commit()
        return 0

    return result[0]


def add_balance(guild_id, user_id, amount):
    get_balance(guild_id, user_id)
    cursor.execute(
        "UPDATE economy SET balance = balance + ? WHERE guild_id = ? AND user_id = ?",
        (amount, guild_id, user_id)
    )
    db.commit()


class Economy(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="balance", description="Check your Hikari Coins.")
    async def balance(self, interaction: discord.Interaction,
                      member: discord.Member = None):
        member = member or interaction.user
        amount = get_balance(interaction.guild_id, member.id)

        embed = discord.Embed(
            title="Hikari Economy",
            description=f"**{member.display_name}**'s balance",
            color=discord.Color.dark_grey()
        )
        embed.add_field(name="Wallet", value=f"**{amount:,} {SYMBOL}**")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="daily", description="Claim your daily Hikari Coins.")
    async def daily(self, interaction: discord.Interaction):
        guild_id = interaction.guild_id
        user_id = interaction.user.id
        now = int(time.time())

        get_balance(guild_id, user_id)

        cursor.execute(
            "SELECT daily_time FROM economy WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id)
        )
        last_claim = cursor.fetchone()[0]

        if now - last_claim < 86400:
            remaining = 86400 - (now - last_claim)
            hours = remaining // 3600
            minutes = (remaining % 3600) // 60

            await interaction.response.send_message(
                f"You can claim again in **{hours}h {minutes}m**.",
                ephemeral=True
            )
            return

        reward = 250
        add_balance(guild_id, user_id, reward)

        cursor.execute(
            "UPDATE economy SET daily_time = ? WHERE guild_id = ? AND user_id = ?",
            (now, guild_id, user_id)
        )
        db.commit()

        await interaction.response.send_message(
            f"You received **{reward:,} {SYMBOL}** as your daily reward!"
        )

    @app_commands.command(name="work", description="Work to earn Hikari Coins.")
    async def work(self, interaction: discord.Interaction):
        reward = random.randint(50, 150)
        add_balance(interaction.guild_id, interaction.user.id, reward)

        await interaction.response.send_message(
            f"You worked hard and earned **{reward:,} {SYMBOL}**!"
        )

    @app_commands.command(name="pay", description="Send Hikari Coins to another member.")
    async def pay(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        amount: app_commands.Range[int, 1]
    ):
        if member.bot or member.id == interaction.user.id:
            await interaction.response.send_message(
                "You cannot pay that member.", ephemeral=True
            )
            return

        balance = get_balance(interaction.guild_id, interaction.user.id)

        if balance < amount:
            await interaction.response.send_message(
                "You don't have enough Hikari Coins.", ephemeral=True
            )
            return
            )
            return

        add_balance(interaction.guild_id, interaction.user.id, -amount)
        add_balance(interaction.guild_id, member.id, amount)

        await interaction.response.send_message(
            f"You sent **{amount:,} {SYMBOL}** to {member.mention}."
        )

    @app_commands.command(name="leaderboard", description="View the richest members.")
    async def leaderboard(self, interaction: discord.Interaction):
        cursor.execute(
            """SELECT user_id, balance FROM economy
            WHERE guild_id = ? ORDER BY balance DESC LIMIT 10""",
            (interaction.guild_id,)
        )
        rows = cursor.fetchall()

        if not rows:
            await interaction.response.send_message(
                "No economy records yet."
            )
            return

        description = ""
        for index, (user_id, balance) in enumerate(rows, start=1):
            description += f"**{index}.** <@{user_id}> — {balance:,} {SYMBOL}\n"

        embed = discord.Embed(
            title="Hikari Coins Leaderboard",
            description=description,
            color=discord.Color.dark_grey()
        )
        await interaction.response.send_message(embed=embed)


async def setup(bot):
    await bot.add_cog(Economy(bot))
