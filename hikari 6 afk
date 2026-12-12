import discord
from discord.ext import commands
import time


class AFK(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.afk_users = {}

    @commands.hybrid_command(
        name="afk",
        description="Set your AFK status."
    )
    async def afk(self, ctx, *, reason="No reason provided"):
        key = (ctx.guild.id, ctx.author.id)

        self.afk_users[key] = {
            "reason": reason,
            "time": time.time()
        }

        await ctx.send(
            f"**{ctx.author.display_name}** is now AFK.\n"
            f"Reason: {reason}"
        )

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or message.guild is None:
            return

        key = (message.guild.id, message.author.id)

        if key in self.afk_users:
            del self.afk_users[key]
            await message.channel.send(
                f"Welcome back, {message.author.mention}! "
                "Your AFK status has been removed."
            )

        for mentioned in message.mentions:
            mentioned_key = (message.guild.id, mentioned.id)

            if mentioned_key in self.afk_users:
                data = self.afk_users[mentioned_key]
                elapsed = int(time.time() - data["time"])

                await message.channel.send(
                    f"**{mentioned.display_name}** is currently AFK.\n"
                    f"Reason: {data['reason']}\n"
                    f"AFK for: {elapsed // 60} minutes."
                )


async def setup(bot):
    await bot.add_cog(AFK(bot))
