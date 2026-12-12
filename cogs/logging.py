
import sqlite3
from datetime import datetime, timezone, timedelta

import discord
from discord.ext import commands


DB = sqlite3.connect("hikari_logs.sqlite3")

DB.execute("""
CREATE TABLE IF NOT EXISTS log_settings (
    guild_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, category)
)
""")
DB.commit()


CATEGORIES = {
    "join": "Join Logs",
    "leave": "Leave Logs",
    "member": "Member Logs",
    "message": "Message Logs",
    "mod": "Moderation Logs"
}


class HikariLogging(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def get_channel_id(self, guild_id, category):
        result = DB.execute(
            "SELECT channel_id FROM log_settings "
            "WHERE guild_id = ? AND category = ?",
            (guild_id, category)
        ).fetchone()

        return result[0] if result else None

    async def send_log(self, guild, category, embed):
        channel_id = self.get_channel_id(guild.id, category)

        if not channel_id:
            return

        channel = guild.get_channel(channel_id)

        if channel is None:
            return

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            print(f"Hikari cannot send logs in {channel.name}.")
        except discord.HTTPException:
            pass

    def create_embed(self, title, description, color=discord.Color.dark_grey()):
        embed = discord.Embed(
            title=title,
            description=description,
            color=color,
            timestamp=datetime.now(timezone.utc)
        )
        embed.set_footer(text="Hikari • Server Logging")
        return embed

    async def configure_log(self, ctx, category, channel):
        if not channel.permissions_for(ctx.guild.me).send_messages:
            return await ctx.send(
                "Hikari cannot send messages in that channel."
            )

        DB.execute(
            """
            INSERT INTO log_settings (guild_id, category, channel_id)
            VALUES (?, ?, ?)
            ON CONFLICT(guild_id, category)
            DO UPDATE SET channel_id = excluded.channel_id
            """,
            (ctx.guild.id, category, channel.id)
        )
        DB.commit()

        await ctx.send(
            f"**{CATEGORIES[category]} configured!**\n"
            f"Channel: {channel.mention}"
        )

    async def disable_log(self, ctx, category):
        DB.execute(
            "DELETE FROM log_settings WHERE guild_id = ? AND category = ?",
            (ctx.guild.id, category)
        )
        DB.commit()

        await ctx.send(f"**{CATEGORIES[category]} disabled.**")

    # LOG CONFIGURATION COMMANDS

    @commands.hybrid_command(name="setjoinlog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def setjoinlog(self, ctx, channel: discord.TextChannel):
        await self.configure_log(ctx, "join", channel)

    @commands.hybrid_command(name="disablejoinlog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def disablejoinlog(self, ctx):
        await self.disable_log(ctx, "join")

    @commands.hybrid_command(name="setleavelog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def setleavelog(self, ctx, channel: discord.TextChannel):
        await self.configure_log(ctx, "leave", channel)

    @commands.hybrid_command(name="disableleavelog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def disableleavelog(self, ctx):
        await self.disable_log(ctx, "leave")

    @commands.hybrid_command(name="setmemberlog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def setmemberlog(self, ctx, channel: discord.TextChannel):
        await self.configure_log(ctx, "member", channel)

    @commands.hybrid_command(name="disablememberlog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def disablememberlog(self, ctx):
        await self.disable_log(ctx, "member")

    @commands.hybrid_command(name="setmessagelog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def setmessagelog(self, ctx, channel: discord.TextChannel):
        await self.configure_log(ctx, "message", channel)

    @commands.hybrid_command(name="disablemessagelog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def disablemessagelog(self, ctx):
        await self.disable_log(ctx, "message")

    @commands.hybrid_command(name="setmodlog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def setmodlog(self, ctx, channel: discord.TextChannel):
        await self.configure_log(ctx, "mod", channel)

    @commands.hybrid_command(name="disablemodlog")
    @commands.guild_only()
    @commands.has_guild_permissions(manage_guild=True)
    async def disablemodlog(self, ctx):
        await self.disable_log(ctx, "mod")

    # JOIN LOGS

    @commands.Cog.listener()
    async def on_member_join(self, member):
        embed = self.create_embed(
            "Member Joined",
            f"{member.mention} joined the server.\n"
            f"**Account:** {member}\n"
            f"**User ID:** `{member.id}`",
            discord.Color.green()
        )
        await self.send_log(member.guild, "join", embed)

    # LEAVE LOGS

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        embed = self.create_embed(
            "Member Left",
            f"**Member:** {member}\n"
            f"**User ID:** `{member.id}`",
            discord.Color.orange()
        )
        await self.send_log(member.guild, "leave", embed)

    # MEMBER LOGS

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        guild = after.guild

        if before.nick != after.nick:
            embed = self.create_embed(
                "Nickname Changed",
                f"**Member:** {after.mention}\n"
                f"**Before:** {before.nick or before.name}\n"
                f"**After:** {after.nick or after.name}"
            )
            await self.send_log(guild, "member", embed)

        if before.roles != after.roles:
            added = [r.mention for r in after.roles if r not in before.roles]
            removed = [r.mention for r in before.roles if r not in after.roles]

            if added:
                embed = self.create_embed(
                    "Roles Added",
                    f"**Member:** {after.mention}\n"
                    f"**Added:** {', '.join(added)}",
                    discord.Color.green()
                )
                await self.send_log(guild, "member", embed)

            if removed:
                embed = self.create_embed(
                    "Roles Removed",
                    f"**Member:** {after.mention}\n"
                    f"**Removed:** {', '.join(removed)}",
                    discord.Color.red()
                )
                await self.send_log(guild, "member", embed)

        if before.premium_since != after.premium_since:
            if after.premium_since:
                title = "Server Boost Started"
                color = discord.Color.pink()
            else:
                title = "Server Boost Ended"
                color = discord.Color.orange()

            embed = self.create_embed(
                title,
                f"**Member:** {after.mention}",
                color
            )
            await self.send_log(guild, "member", embed)

        if before.timed_out_until != after.timed_out_until:
            embed = self.create_embed(
                "Timeout Status Changed",
                f"**Member:** {after.mention}\n"
                f"**Previous:** {before.timed_out_until or 'None'}\n"
                f"**Current:** {after.timed_out_until or 'None'}",
                discord.Color.orange()
            )
            await self.send_log(guild, "mod", embed)

    @commands.Cog.listener()
    async def on_user_update(self, before, after):
        for guild in self.bot.guilds:
            member = guild.get_member(after.id)

            if not member:
                continue

            if before.name != after.name:
                embed = self.create_embed(
                    "Username Changed",
                    f"**Member:** {member.mention}\n"
                    f"**Before:** {before.name}\n"
                    f"**After:** {after.name}"
                )
                await self.send_log(guild, "member", embed)

            if before.avatar != after.avatar:
                embed = self.create_embed(
                    "Avatar Changed",
                    f"**Member:** {member.mention}",
                    discord.Color.blurple()
                )
                if after.display_avatar:
                    embed.set_thumbnail(url=after.display_avatar.url)

                await self.send_log(guild, "member", embed)

    # MESSAGE LOGS

    @commands.Cog.listener()
    async def on_message_delete(self, message):
        if not message.guild or message.author.bot:
            return

        content = message.content or "[No cached message content]"

        if len(content) > 3500:
            content = content[:3500] + "..."

        embed = self.create_embed(
            "Message Deleted",
            f"**Author:** {message.author.mention}\n"
            f"**Channel:** {message.channel.mention}\n"
            f"**Content:**\n{content}",
            discord.Color.red()
        )

        await self.send_log(message.guild, "message", embed)

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages):
        if not messages:
            return

        guild = messages[0].guild
        if not guild:
            return

        embed = self.create_embed(
            "Bulk Messages Deleted",
            f"**Channel:** {messages[0].channel.mention}\n"
            f"**Messages deleted:** `{len(messages)}`",
            discord.Color.red()
        )

        await self.send_log(guild, "message", embed)

    # MODERATION LOGS

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        embed = self.create_embed(
            "Member Banned",
            f"**Member:** {user}\n"
            f"**User ID:** `{user.id}`",
            discord.Color.red()
        )
        await self.send_log(guild, "mod", embed)

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        embed = self.create_embed(
            "Member Unbanned",
            f"**Member:** {user}\n"
            f"**User ID:** `{user.id}`",
            discord.Color.green()
        )
        await self.send_log(guild, "mod", embed)


async def setup(bot):
    await bot.add_cog(HikariLogging(bot))

