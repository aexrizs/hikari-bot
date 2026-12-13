
import sqlite3
import discord
from discord.ext import commands


# ==================================================
# DATABASE
# ==================================================

DB = sqlite3.connect("hikari_booster.sqlite3")

DB.execute("""
CREATE TABLE IF NOT EXISTS booster_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL
)
""")

DB.commit()


# ==================================================
# BOOSTER TRACKER
# ==================================================

class Booster(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    # ==================================================
    # DATABASE HELPERS
    # ==================================================

    def get_log_channel(self, guild_id):
        result = DB.execute("""
            SELECT channel_id
            FROM booster_config
            WHERE guild_id = ?
        """, (guild_id,)).fetchone()

        return result[0] if result else None

    # ==================================================
    # SEND BOOST NOTIFICATION
    # ==================================================

    async def send_notification(self, member, started):
        channel_id = self.get_log_channel(member.guild.id)

        if not channel_id:
            return

        channel = member.guild.get_channel(channel_id)

        if not channel:
            return

        if started:
            embed = discord.Embed(
                title="NEW SERVER BOOST",
                description=(
                    f"{member.mention} has started boosting "
                    f"**{member.guild.name}**!"
                ),
                color=discord.Color.pink(),
                timestamp=discord.utils.utcnow()
            )

            embed.add_field(
                name="Member",
                value=f"{member} (`{member.id}`)",
                inline=False
            )

            embed.add_field(
                name="Status",
                value="Active Booster",
                inline=True
            )

        else:
            embed = discord.Embed(
                title="SERVER BOOST ENDED",
                description=(
                    f"{member.mention} is no longer boosting "
                    f"**{member.guild.name}**."
                ),
                color=discord.Color.dark_grey(),
                timestamp=discord.utils.utcnow()
            )

            embed.add_field(
                name="Member",
                value=f"{member} (`{member.id}`)",
                inline=False
            )

            embed.add_field(
                name="Status",
                value="Inactive Booster",
                inline=True
            )

        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(text="Hikari | Booster Tracker")

        try:
            await channel.send(embed=embed)

        except discord.Forbidden:
            print(
                f"[BOOSTER] Missing permission to send messages "
                f"in channel {channel_id}."
            )

        except discord.HTTPException as error:
            print(f"[BOOSTER] Notification failed: {error}")

    # ==================================================
    # BOOST EVENT LISTENER
    # ==================================================

    @commands.Cog.listener()
    async def on_member_update(self, before, after):

        # Member started boosting.
        if before.premium_since is None and after.premium_since is not None:
            await self.send_notification(after, True)

        # Member stopped boosting.
        elif before.premium_since is not None and after.premium_since is None:
            await self.send_notification(after, False)

    # ==================================================
    # CONFIGURATION COMMANDS
    # ==================================================

    @commands.group(
        name="boostlog",
        invoke_without_command=True
    )
    @commands.guild_only()
    async def boostlog(self, ctx):
        await ctx.send(
            "**HIKARI | BOOSTER TRACKER**\n\n"
            "`!boostlog set #channel`\n"
            "`!boostlog disable`\n"
            "`!boostlog status`\n"
            "`!boostlog test`"
        )

    # ==================================================
    # SET CHANNEL
    # ==================================================

    @boostlog.command(name="set")
    @commands.has_guild_permissions(manage_guild=True)
    async def boostlog_set(
        self,
        ctx,
        channel: discord.TextChannel
    ):

        DB.execute("""
            INSERT INTO booster_config (guild_id, channel_id)
            VALUES (?, ?)
            ON CONFLICT(guild_id)
            DO UPDATE SET channel_id = excluded.channel_id
        """, (ctx.guild.id, channel.id))

        DB.commit()

        await ctx.send(
            f"Booster notifications will now be sent to {channel.mention}."
        )

    # ==================================================
    # DISABLE
    # ==================================================

    @boostlog.command(name="disable")
    @commands.has_guild_permissions(manage_guild=True)
    async def boostlog_disable(self, ctx):

        DB.execute("""
            DELETE FROM booster_config
            WHERE guild_id = ?
        """, (ctx.guild.id,))

        DB.commit()

        await ctx.send(
            "Booster notifications have been disabled."
        )

    # ==================================================
    # STATUS
    # ==================================================

    @boostlog.command(name="status")
    @commands.has_guild_permissions(manage_guild=True)
    async def boostlog_status(self, ctx):

        channel_id = self.get_log_channel(ctx.guild.id)

        if not channel_id:
            return await ctx.send(
                "Booster notifications are currently disabled."
            )

        channel = ctx.guild.get_channel(channel_id)

        if not channel:
            return await ctx.send(
                "The configured channel no longer exists. "
                "Please configure a new one."
            )

        await ctx.send(
            f"Booster notifications are enabled in {channel.mention}."
        )

    # ==================================================
    # TEST NOTIFICATION
    # ==================================================

    @boostlog.command(name="test")
    @commands.has_guild_permissions(manage_guild=True)
    async def boostlog_test(self, ctx):

        channel_id = self.get_log_channel(ctx.guild.id)

        if not channel_id:
            return await ctx.send(
                "Set a notification channel first using "
                "`!boostlog set #channel`."
            )

        channel = ctx.guild.get_channel(channel_id)

        if not channel:
            return await ctx.send(
                "The configured notification channel no longer exists."
            )

        embed = discord.Embed(
            title="BOOSTER TRACKER TEST",
            description="Hikari's booster notifications are working!",
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow()
        )

        embed.set_footer(text="Hikari | Booster Tracker")

        try:
            await channel.send(embed=embed)
            await ctx.send("Test notification sent successfully.")

        except discord.Forbidden:
            await ctx.send(
                "Hikari cannot send messages in the configured channel."
            )

    # ==================================================
    # ERROR HANDLING
    # ==================================================

    async def cog_command_error(self, ctx, error):

        if isinstance(error, commands.MissingPermissions):
            return await ctx.send(
                "You need the **Manage Server** permission "
                "to use this command."
            )

        if isinstance(error, commands.MissingRequiredArgument):
            return await ctx.send(
                f"Missing argument: `{error.param.name}`."
            )

        if isinstance(error, commands.BadArgument):
            return await ctx.send(
                "Invalid channel. Please mention a text channel."
            )

        raise error


# ==================================================
# EXTENSION SETUP
# ==================================================

async def setup(bot):
    await bot.add_cog(Booster(bot))

