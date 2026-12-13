import discord
from discord.ext import commands
import time

WHITE = discord.Color.from_rgb(255, 255, 255)


class AFK(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.afk_users = {}

    def format_duration(self, seconds):
        seconds = int(seconds)

        days, seconds = divmod(seconds, 86400)
        hours, seconds = divmod(seconds, 3600)
        minutes, seconds = divmod(seconds, 60)

        parts = []

        if days:
            parts.append(f"{days}d")
        if hours:
            parts.append(f"{hours}h")
        if minutes:
            parts.append(f"{minutes}m")
        if seconds:
            parts.append(f"{seconds}s")

        return " ".join(parts) if parts else "0s"

    @commands.hybrid_command(
        name="afk",
        description="Set your AFK status."
    )
    async def afk(self, ctx, *, reason="No reason provided"):
        guild_id = ctx.guild.id if ctx.guild else 0
        key = (guild_id, ctx.author.id)

        self.afk_users[key] = {
            "reason": reason,
            "time": time.time(),
            "pings": []
        }

        embed = discord.Embed(
            title="You are now AFK!",
            description=(
                "Your AFK status has been successfully enabled.\n\n"
                f"**Reason:** {reason}"
            ),
            color=WHITE
        )

        await ctx.send(embed=embed)

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot:
            return

        guild_id = message.guild.id if message.guild else 0

        # Ignore commands so !afk doesn't immediately remove AFK.
        ctx = await self.bot.get_context(message)

        if ctx.valid and ctx.command:
            if ctx.command.qualified_name == "afk":
                return

        # Check if the author is returning from AFK.
        author_key = (guild_id, message.author.id)

        if author_key in self.afk_users:
            data = self.afk_users.pop(author_key)

            duration = time.time() - data["time"]

            embed = discord.Embed(
                title="Welcome Back!",
                description=(
                    f"{message.author.mention}, you're no longer AFK.\n\n"
                    f"**Time Away:** {self.format_duration(duration)}"
                ),
                color=WHITE
            )

            # Show people who mentioned the returning member.
            pings = data["pings"]

            if pings:
                ping_text = []

                for ping in pings[:10]:
                    ping_text.append(
                        f"• {ping['author']} — "
                        f"[Jump to message]({ping['link']})"
                    )

                if len(pings) > 10:
                    ping_text.append(
                        f"\nAnd {len(pings) - 10} more mention(s)."
                    )

                embed.add_field(
                    name=f"People Who Mentioned You ({len(pings)})",
                    value="\n".join(ping_text),
                    inline=False
                )
            else:
                embed.add_field(
                    name="Mentions",
                    value="Nobody mentioned you while you were AFK.",
                    inline=False
                )

            await message.channel.send(embed=embed)

        # Check whether this message mentions any AFK members.
        if message.guild:
            for member in message.mentions:
                if member.bot:
                    continue

                key = (guild_id, member.id)

                if key not in self.afk_users:
                    continue
                    data["pings"].append({
                    "author": message.author.mention,
                    "link": message.jump_url
                })

                embed = discord.Embed(
                    title="AFK Member",
                    description=(
                        f"{member.mention} is currently AFK.\n\n"
                        f"**Reason:** {data['reason']}"
                    ),
                    color=WHITE
                )

                await message.channel.send(embed=embed)


async def setup(bot):
    await bot.add_cog(AFK(bot))

                data = self.afk_users[key]
