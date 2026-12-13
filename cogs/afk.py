import discord
from discord.ext import commands
import time


WHITE = discord.Color.from_rgb(255, 255, 255)


class AFK(commands.Cog):

    def __init__(self, bot):
        self.bot = bot
        self.afk_users = {}

    # ==================================================
    # AFK COMMAND
    # ==================================================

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

        embed = discord.Embed(
            title="You are now AFK!",
            description=(
                "Your AFK status has been successfully enabled.\n\n"
                f"**Reason:** {reason}"
            ),
            color=WHITE
        )

        embed.set_footer(
            text=f"AFK Status • {ctx.author.display_name}"
        )

        await ctx.send(embed=embed)

    # ==================================================
    # AFK LISTENER
    # ==================================================

    @commands.Cog.listener()
    async def on_message(self, message):

        if message.author.bot or message.guild is None:
            return

        key = (message.guild.id, message.author.id)

        # ----------------------------------------------
        # REMOVE AFK WHEN USER RETURNS
        # ----------------------------------------------

        if key in self.afk_users:

            del self.afk_users[key]

            embed = discord.Embed(
                title="Welcome Back!",
                description=(
                    f"Welcome back, {message.author.mention}!\n"
                    "Your AFK status has been removed."
                ),
                color=WHITE
            )

            await message.channel.send(embed=embed)

        # ----------------------------------------------
        # NOTIFY WHEN MENTIONING AN AFK USER
        # ----------------------------------------------

        for mentioned in message.mentions:

            mentioned_key = (
                message.guild.id,
                mentioned.id
            )

            if mentioned_key in self.afk_users:

                data = self.afk_users[mentioned_key]

                elapsed = int(time.time() - data["time"])

                minutes = elapsed // 60
                seconds = elapsed % 60

                embed = discord.Embed(
                    title=f"{mentioned.display_name} is AFK",
                    description=(
                        f"**Reason:** {data['reason']}\n"
                        f"**AFK Duration:** {minutes}m {seconds}s"
                    ),
                    color=WHITE
                )

                await message.channel.send(embed=embed)


# ==================================================
# SETUP
# ==================================================

async def setup(bot):
    await bot.add_cog(AFK(bot))
