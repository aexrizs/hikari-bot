import sqlite3
import discord
from discord.ext import commands

DB = sqlite3.connect("hikari_settings.sqlite3")
DB.execute("""
CREATE TABLE IF NOT EXISTS prefixes (
    guild_id INTEGER PRIMARY KEY,
    prefix TEXT NOT NULL
)
""")
DB.commit()

DEFAULT_PREFIX = "!hk"
MAX_PREFIX_LENGTH = 10


class Prefix(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(
        name="prefix",
        description="Display this server's command prefix."
    )
    @commands.guild_only()
    async def prefix(self, ctx):
        result = DB.execute(
            "SELECT prefix FROM prefixes WHERE guild_id = ?",
            (ctx.guild.id,)
        ).fetchone()

        current = result[0] if result else DEFAULT_PREFIX

        await ctx.send(
            f"**Hikari's current prefix:** `{current}`"
        )

    @commands.hybrid_command(
        name="setprefix",
        description="Change this server's command prefix."
    )
    @commands.guild_only()
    @commands.has_guild_permissions(administrator=True)
    async def setprefix(self, ctx, new_prefix: str):
        if len(new_prefix) > MAX_PREFIX_LENGTH:
            return await ctx.send(
                "Prefixes must be 10 characters or fewer."
            )

        if new_prefix.isspace() or any(char.isspace() for char in new_prefix):
            return await ctx.send(
                "Prefixes cannot contain spaces."
            )

        if new_prefix.startswith("@") or new_prefix.startswith("<@"):
            return await ctx.send(
                "That prefix is not allowed."
            )

        DB.execute(
            """
            INSERT INTO prefixes (guild_id, prefix)
            VALUES (?, ?)
            ON CONFLICT(guild_id)
            DO UPDATE SET prefix = excluded.prefix
            """,
            (ctx.guild.id, new_prefix)
        )
        DB.commit()

        await ctx.send(
            f"**Prefix updated successfully!**\n"
            f"Your new prefix is `{new_prefix}`."
        )

    @commands.hybrid_command(
        name="resetprefix",
        description="Restore Hikari's default prefix."
    )
    @commands.guild_only()
    @commands.has_guild_permissions(administrator=True)
    async def resetprefix(self, ctx):
        DB.execute(
            "DELETE FROM prefixes WHERE guild_id = ?",
            (ctx.guild.id,)
        )
        DB.commit()

        await ctx.send(
            f"**Prefix reset!** Hikari's default prefix is `{DEFAULT_PREFIX}`."
        )


async def setup(bot):
    await bot.add_cog(Prefix(bot))
