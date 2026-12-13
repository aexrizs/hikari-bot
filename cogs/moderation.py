
import asyncio
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands


# ==================================================
# DATABASE
# ==================================================

DB = sqlite3.connect("hikari_moderation.sqlite3")
LOG_DB = sqlite3.connect("hikari_logs.sqlite3")

DB.executescript("""
CREATE TABLE IF NOT EXISTS cases (
    case_id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS warnings (
    warning_id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notes (
    note_id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL
);
""")

DB.commit()

WHITE = discord.Color.from_rgb(255, 255, 255)


# ==================================================
# EMBED HELPER
# ==================================================

def make_embed(content=None, embed=None, title=None):
    if embed is None:
        embed = discord.Embed(
            title=title,
            description=str(content) if content is not None else None,
            color=WHITE
        )
    else:
        embed.color = WHITE

        if content:
            existing = embed.description or ""
            embed.description = f"{existing}\n{content}".strip()

        if title:
            embed.title = title

    embed.set_footer(text="Hikari • Moderation")
    return embed


# ==================================================
# GENERAL HELPERS
# ==================================================

def timestamp():
    return datetime.now(timezone.utc).isoformat()


def parse_duration(value):
    match = re.fullmatch(r"(\d+)(s|m|h|d)", value.lower())

    if not match:
        return None

    amount = int(match.group(1))
    unit = match.group(2)

    seconds = amount * {
        "s": 1,
        "m": 60,
        "h": 3600,
        "d": 86400
    }[unit]

    if seconds <= 0 or seconds > 28 * 86400:
        return None

    return timedelta(seconds=seconds)


def new_case(guild_id, user_id, moderator_id, action, reason):
    cursor = DB.execute(
        """
        INSERT INTO cases
        (guild_id, user_id, moderator_id, action, reason, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (guild_id, user_id, moderator_id, action, reason, timestamp())
    )

    DB.commit()
    return cursor.lastrowid


def get_case(guild_id, case_id):
    return DB.execute(
        "SELECT * FROM cases WHERE guild_id = ? AND case_id = ?",
        (guild_id, case_id)
    ).fetchone()


def check_hierarchy(ctx, member):
    guild = ctx.guild
    bot_member = guild.me

    if member.id in (guild.owner_id, ctx.author.id, bot_member.id):
        return False

    if ctx.author.id != guild.owner_id:
        if member.top_role >= ctx.author.top_role:
            return False

    if member.top_role >= bot_member.top_role:
        return False

    return True


async def confirm_action(ctx, description):
    await ctx.send(
        f"**Confirmation Required**\n{description}\n\n"
        "Reply `confirm` within 20 seconds to proceed."
    )

    def check(message):
        return (
            message.author.id == ctx.author.id
            and message.channel.id == ctx.channel.id
            and message.content.lower().strip() == "confirm"
        )

    try:
        await ctx.bot.wait_for(
            "message",
            check=check,
            timeout=20
        )
        return True

    except asyncio.TimeoutError:
        await ctx.send("Confirmation expired.")
        return False


async def send_modlog(guild, title, description, color=None):
    try:
        row = LOG_DB.execute(
            """
            SELECT channel_id FROM log_settings
            WHERE guild_id = ? AND category = 'mod'
            """,
            (guild.id,)
        ).fetchone()

        if not row:
            return

        channel = guild.get_channel(row[0])

        if not channel:
            return

        embed = discord.Embed(
            title=title,
            description=description,
            color=WHITE,
            timestamp=datetime.now(timezone.utc)
        )

        embed.set_footer(text="Hikari • Moderation")
        await channel.send(embed=embed)

    except (sqlite3.Error, discord.HTTPException, discord.Forbidden):
        pass


async def send_private(ctx, content=None, embed=None):
    """Send staff-only information privately."""

    embed = make_embed(content, embed)

    if ctx.interaction:
        await ctx.send(embed=embed, ephemeral=True)
        return

    try:
        await ctx.author.send(embed=embed)
        await ctx.send("I've sent you a private message.")

    except discord.Forbidden:
        await ctx.send(
            "I couldn't DM you. Please enable server DMs."
        )


# ==================================================
# MODERATION COG
# ==================================================

class Moderation(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    # ==================================================
    # MEMBER DM NOTIFICATIONS
    # ==================================================

    async def send_moderation_dm(
        self,
        member,
        action,
        reason="No reason provided",
        duration=None
    ):
        embed = discord.Embed(
            title="Hikari • Moderation Notice",
            description=(
                f"You have received a moderation action in "
                f"**{member.guild.name}**."
            ),
            color=WHITE
        )

        embed.add_field(
            name="Action",
            value=action,
            inline=False
        )

        if duration:
            embed.add_field(
                name="Duration",
                value=duration,
                inline=False
            )

        embed.add_field(
            name="Reason",
            value=reason or "No reason provided",
            inline=False
        )

        embed.set_footer(text="Hikari • Moderation")

        try:
            await member.send(embed=embed)
            return True

        except (discord.Forbidden, discord.HTTPException):
            return False

    # ==================================================
    # WHITE EMBED RESPONSES
    # ==================================================

    async def cog_before_invoke(self, ctx):
        original_send = ctx.send

        async def white_send(content=None, *, embed=None, **kwargs):
            embed = make_embed(content, embed)

            return await original_send(
                embed=embed,
                **kwargs
            )

        ctx.send = white_send

    async def cog_command_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            message = "You don't have permission to use this command."

        elif isinstance(error, commands.BotMissingPermissions):
            message = "Hikari is missing the required permissions."

        elif isinstance(error, commands.MissingRequiredArgument):
            message = "You're missing a required command argument."

        elif isinstance(error, commands.BadArgument):
            message = "One or more arguments are invalid."

        elif isinstance(error, commands.NoPrivateMessage):
            message = "This command can only be used in a server."

        elif isinstance(error, commands.CommandOnCooldown):
            message = "Please wait before using this command again."

        else:
            raise error

        await ctx.send(embed=make_embed(message))

    # ==================================================
    # BAN / KICK
    # ==================================================

    @commands.hybrid_command(name="ban")
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def ban(self, ctx, member: discord.Member, *, reason="No reason provided"):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot moderate this member.")

        await member.ban(reason=reason)

        dm_sent = await self.send_moderation_dm(
            member, "Banned", reason
        )

        case_id = new_case(
            ctx.guild.id, member.id, ctx.author.id, "Ban", reason
        )

        dm_status = "DM sent." if dm_sent else "Could not send DM."

        await ctx.send(
            f"Member banned. {dm_status} Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Member Banned",
            f"Member: {member}\nModerator: {ctx.author}\n"
            f"Reason: {reason}\nCase: `#{case_id}`"
        )

    @commands.hybrid_command(name="unban")
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def unban(self, ctx, user_id: str, *, reason="No reason provided"):
        try:
            user = await self.bot.fetch_user(int(user_id))
            await ctx.guild.unban(user, reason=reason)

        except (ValueError, discord.NotFound):
            return await ctx.send("User not found in the ban list.")

        case_id = new_case(
            ctx.guild.id, user.id, ctx.author.id, "Unban", reason
        )

        await ctx.send(f"User unbanned. Case `#{case_id}`.")

        await send_modlog(
            ctx.guild,
            "Member Unbanned",
            f"User: {user}\nModerator: {ctx.author}\n"
            f"Reason: {reason}\nCase: `#{case_id}`"
        )

    @commands.hybrid_command(name="kick")
    @commands.has_permissions(kick_members=True)
    @commands.bot_has_permissions(kick_members=True)
    async def kick(self, ctx, member: discord.Member, *, reason="No reason provided"):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot moderate this member.")

        await member.kick(reason=reason)

        dm_sent = await self.send_moderation_dm(
            member, "Kicked", reason
        )

        case_id = new_case(
            ctx.guild.id, member.id, ctx.author.id, "Kick", reason
        )

        dm_status = "DM sent." if dm_sent else "Could not send DM."

        await ctx.send(
            f"Member kicked. {dm_status} Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Member Kicked",
            f"Member: {member}\nModerator: {ctx.author}\n"
            f"Reason: {reason}\nCase: `#{case_id}`"
        )

    @commands.hybrid_command(name="softban")
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def softban(self, ctx, member: discord.Member, *, reason="No reason provided"):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot moderate this member.")

        if not await confirm_action(ctx, f"Softban {member.mention}?"):
            return

        await member.ban(
            reason=reason,
            delete_message_seconds=604800
        )

        try:
            await ctx.guild.unban(member, reason="Softban completed")

        except discord.HTTPException:
            return await ctx.send(
                "The ban succeeded, but the automatic unban failed."
            )

        dm_sent = await self.send_moderation_dm(
            member, "Softbanned", reason
        )

        case_id = new_case(
            ctx.guild.id, member.id, ctx.author.id, "Softban", reason
        )

        dm_status = "DM sent." if dm_sent else "Could not send DM."

        await ctx.send(
            f"Softban completed. {dm_status} Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Member Softbanned",
            f"Member: {member}\nModerator: {ctx.author}\n"
            f"Reason: {reason}\nCase: `#{case_id}`"
        )

    # ==================================================
    # TIMEOUT
    # ==================================================

    @commands.hybrid_command(name="timeout")
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def timeout(
        self, ctx, member: discord.Member, duration: str,
        *, reason="No reason provided"
    ):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot moderate this member.")

        delta = parse_duration(duration)

        if not delta:
            return await ctx.send(
                "Invalid duration. Examples: `10m`, `2h`, `7d`."
            )

        await member.timeout(delta, reason=reason)

        dm_sent = await self.send_moderation_dm(
            member, "Timed Out (Muted)", reason, duration
        )

        case_id = new_case(
            ctx.guild.id, member.id, ctx.author.id, "Timeout", reason
        )

        dm_status = "DM sent." if dm_sent else "Could not send DM."

        await ctx.send(
            f"Timeout applied. {dm_status} Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Member Timed Out",
            f"Member: {member.mention}\nDuration: {duration}\n"
            f"Moderator: {ctx.author.mention}\nReason: {reason}\n"
            f"Case: `#{case_id}`"
        )

    @commands.hybrid_command(name="untimeout")
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def untimeout(
        self, ctx, member: discord.Member,
        *, reason="No reason provided"
    ):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot moderate this member.")

        await member.timeout(None, reason=reason)

        dm_sent = await self.send_moderation_dm(
            member, "Timeout Removed", reason
        )

        case_id = new_case(
            ctx.guild.id, member.id, ctx.author.id, "Untimeout", reason
        )

        dm_status = "DM sent." if dm_sent else "Could not send DM."

        await ctx.send(
            f"Timeout removed. {dm_status} Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Timeout Removed",
            f"Member: {member.mention}\nModerator: {ctx.author.mention}\n"
            f"Reason: {reason}\nCase: `#{case_id}`"
        )

    # ==================================================
    # VOICE MODERATION
    # ==================================================

    @commands.hybrid_command(name="voicekick")
    @commands.has_permissions(move_members=True)
    @commands.bot_has_permissions(move_members=True)
    async def voicekick(self, ctx, member: discord.Member, *, reason="No reason provided"):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot moderate this member.")

        if not member.voice or not member.voice.channel:
            return await ctx.send("That member is not in a voice channel.")

        await member.move_to(None, reason=reason)

        case_id = new_case(
            ctx.guild.id, member.id, ctx.author.id, "Voice Kick", reason
        )

        await ctx.send(f"Member disconnected. Case `#{case_id}`.")

        await send_modlog(
            ctx.guild,
            "Voice Kick",
            f"Member: {member.mention}\nModerator: {ctx.author.mention}\n"
            f"Reason: {reason}\nCase: `#{case_id}`"
        )

    @commands.hybrid_command(name="deafen")
    @commands.has_permissions(deafen_members=True)
    @commands.bot_has_permissions(deafen_members=True)
    async def deafen(self, ctx, member: discord.Member):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot moderate this member.")

        if not member.voice:
            return await ctx.send("That member is not in voice.")

        await member.edit(deafen=True)

        await ctx.send(f"{member.mention} has been server-deafened.")

        await send_modlog(
            ctx.guild,
            "Member Deafened",
            f"Member: {member.mention}\nModerator: {ctx.author.mention}"
        )

    @commands.hybrid_command(name="undeafen")
    @commands.has_permissions(deafen_members=True)
    @commands.bot_has_permissions(deafen_members=True)
    async def undeafen(self, ctx, member: discord.Member):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot moderate this member.")

        if not member.voice:
            return await ctx.send("That member is not in voice.")

        await member.edit(deafen=False)

        await ctx.send(f"{member.mention} is no longer server-deafened.")

        await send_modlog(
            ctx.guild,
            "Member Undeafened",
            f"Member: {member.mention}\nModerator: {ctx.author.mention}"
        )

    # ==================================================
    # NICKNAMES
    # ==================================================

    @commands.hybrid_command(name="nickname")
    @commands.has_permissions(manage_nicknames=True)
    @commands.bot_has_permissions(manage_nicknames=True)
    async def nickname(
        self, ctx, member: discord.Member, *, name: str = None
    ):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot change this member's nickname.")

        await member.edit(nick=name)

        case_id = new_case(
            ctx.guild.id,
            member.id,
            ctx.author.id,
            "Nickname Change",
            name or "Nickname cleared"
        )

        await ctx.send(f"Nickname updated. Case `#{case_id}`.")

        await send_modlog(
            ctx.guild,
            "Nickname Updated",
            f"Member: {member.mention}\nNew nickname: {name or 'None'}\n"
            f"Moderator: {ctx.author.mention}\nCase: `#{case_id}`"
        )

    # ==================================================
    # ROLE MANAGEMENT
    # ==================================================

    @commands.hybrid_command(name="massrole")
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def massrole(
        self, ctx, action: str, role: discord.Role, *, members: str
    ):
        action = action.lower()

        if action not in ("add", "remove"):
            return await ctx.send("Choose `add` or `remove`.")

        if role >= ctx.guild.me.top_role:
            return await ctx.send("Hikari cannot manage that role.")

        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.send("You cannot manage that role.")

        ids = re.findall(r"\d{15,22}", members)
        targets = []

        for user_id in dict.fromkeys(ids):
            member = ctx.guild.get_member(int(user_id))

            if member and not member.bot:
                targets.append(member)

        if not targets:
            return await ctx.send("No valid members found.")

        if len(targets) > 50:
            return await ctx.send("Maximum 50 members per command.")

        if not await confirm_action(
            ctx,
            f"{action.title()} {role.mention} for {len(targets)} members?"
        ):
            return

        success = 0

        for member in targets:
            if not check_hierarchy(ctx, member):
                continue

            try:
                if action == "add":
                    await member.add_roles(role)
                else:
                    await member.remove_roles(role)

                success += 1

            except discord.HTTPException:
                continue

        case_id = new_case(
            ctx.guild.id,
            role.id,
            ctx.author.id,
            f"Mass Role {action.title()}",
            f"{success} members; role {role.name}"
        )

        await ctx.send(
            f"Updated {success}/{len(targets)} members. Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Mass Role Update",
            f"Action: {action}\nRole: {role.mention}\n"
            f"Successful: {success}\nModerator: {ctx.author.mention}\n"
            f"Case: `#{case_id}`"
        )

    @commands.hybrid_command(name="rolepurge")
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def rolepurge(self, ctx, role: discord.Role):
        if role >= ctx.guild.me.top_role:
            return await ctx.send("Hikari cannot manage that role.")

        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.send("You cannot manage that role.")

        if not await confirm_action(
            ctx,
            f"Remove {role.mention} from every member who has it?"
        ):
            return

        try:
            members = [
                member async for member in ctx.guild.fetch_members(limit=None)
            ]

        except discord.Forbidden:
            return await ctx.send(
                "I cannot fetch the full member list. "
                "Check the Server Members Intent."
            )

        except discord.HTTPException:
            return await ctx.send("I couldn't retrieve the server members.")

        targets = [
            member for member in members
            if role in member.roles and check_hierarchy(ctx, member)
        ]

        success = 0

        for member in targets:
            try:
                await member.remove_roles(
                    role,
                    reason=f"Role purge by {ctx.author}"
                )
                success += 1

            except discord.HTTPException:
                continue

        case_id = new_case(
            ctx.guild.id,
            role.id,
            ctx.author.id,
            "Role Purge",
            f"Removed from {success} members"
        )

        await ctx.send(
            f"Removed {role.mention} from {success} members. "
            f"The role itself was not deleted. Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Role Purge",
            f"Role: {role.mention}\nMembers affected: {success}\n"
            f"Moderator: {ctx.author.mention}\nCase: `#{case_id}`"
        )

    # ==================================================
    # WARNINGS
    # ==================================================

    @commands.hybrid_command(name="warn")
    @commands.has_permissions(moderate_members=True)
    async def warn(self, ctx, member: discord.Member, *, reason="No reason provided"):
        if not check_hierarchy(ctx, member):
            return await ctx.send("You cannot warn this member.")

        cursor = DB.execute(
            """
            INSERT INTO warnings
            (guild_id, user_id, moderator_id, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ctx.guild.id, member.id, ctx.author.id, reason, timestamp())
        )

        DB.commit()
        warning_id = cursor.lastrowid

        dm_sent = await self.send_moderation_dm(
            member, "Warning", reason
        )

        case_id = new_case(
            ctx.guild.id, member.id, ctx.author.id, "Warning", reason
        )

        dm_status = "DM sent." if dm_sent else "Could not send DM."

        await ctx.send(
            f"{member.mention} has been warned. "
            f"Warning `#{warning_id}` | Case `#{case_id}`. {dm_status}"
        )

        await send_modlog(
            ctx.guild,
            "Member Warned",
            f"Member: {member.mention}\nModerator: {ctx.author.mention}\n"
            f"Reason: {reason}\nWarning: `#{warning_id}`\nCase: `#{case_id}`"
        )

    @commands.hybrid_command(name="warnings")
    @commands.has_permissions(moderate_members=True)
    async def warnings(self, ctx, member: discord.Member):
        rows = DB.execute(
            """
            SELECT warning_id, moderator_id, reason, created_at
            FROM warnings
            WHERE guild_id = ? AND user_id = ?
            ORDER BY warning_id DESC LIMIT 15
            """,
            (ctx.guild.id, member.id)
        ).fetchall()

        if not rows:
            return await ctx.send("This member has no recorded warnings.")

        embed = discord.Embed(
            title=f"Warnings • {member}",
            color=WHITE
        )

        for warning_id, moderator_id, reason, created in rows:
            embed.add_field(
                name=f"Warning #{warning_id}",
                value=(
                    f"Reason: {reason or 'None'}\n"
                    f"Moderator: <@{moderator_id}>\n"
                    f"Date: {created[:10]}"
                ),
                inline=False
            )

        await ctx.send(embed=embed)

    @commands.hybrid_command(name="clearwarnings")
    @commands.has_permissions(moderate_members=True)
    async def clearwarnings(self, ctx, member: discord.Member):
        if not await confirm_action(
            ctx, f"Clear all warnings for {member.mention}?"
        ):
            return

        cursor = DB.execute(
            "DELETE FROM warnings WHERE guild_id = ? AND user_id = ?",
            (ctx.guild.id, member.id)
        )

        DB.commit()

        case_id = new_case(
            ctx.guild.id,
            member.id,
            ctx.author.id,
            "Clear Warnings",
            f"{cursor.rowcount} warnings cleared"
        )

        await ctx.send(
            f"Cleared {cursor.rowcount} warnings. Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Warnings Cleared",
            f"Member: {member.mention}\nModerator: {ctx.author.mention}\n"
            f"Case: `#{case_id}`"
        )

    @commands.hybrid_command(name="delwarn")
    @commands.has_permissions(moderate_members=True)
    async def delwarn(self, ctx, warning_id: int):
        row = DB.execute(
            """
            SELECT user_id FROM warnings
            WHERE guild_id = ? AND warning_id = ?
            """,
            (ctx.guild.id, warning_id)
        ).fetchone()

        if not row:
            return await ctx.send("Warning not found.")

        DB.execute(
            "DELETE FROM warnings WHERE guild_id = ? AND warning_id = ?",
            (ctx.guild.id, warning_id)
        )

        DB.commit()

        case_id = new_case(
            ctx.guild.id,
            row[0],
            ctx.author.id,
            "Delete Warning",
            f"Warning #{warning_id}"
        )

        await ctx.send(f"Warning deleted. Case `#{case_id}`.")

        await send_modlog(
            ctx.guild,
            "Warning Deleted",
            f"Warning: `#{warning_id}`\nModerator: {ctx.author.mention}\n"
            f"Case: `#{case_id}`"
        )

    # ==================================================
    # CASE MANAGEMENT
    # ==================================================

    @commands.hybrid_command(name="case")
    @commands.has_permissions(moderate_members=True)
    async def case(self, ctx, case_id: int):
        row = get_case(ctx.guild.id, case_id)

        if not row:
            return await ctx.send("Case not found.")

        _, _, user_id, moderator_id, action, reason, created = row

        embed = discord.Embed(
            title=f"Moderation Case #{case_id}",
            color=WHITE
        )

        embed.add_field(name="Member ID", value=str(user_id))
        embed.add_field(name="Moderator", value=f"<@{moderator_id}>")
        embed.add_field(name="Action", value=action)
        embed.add_field(
            name="Reason",
            value=reason or "None",
            inline=False
        )
        embed.add_field(name="Date", value=created, inline=False)

        await ctx.send(embed=embed)

    @commands.hybrid_command(name="cases")
    @commands.has_permissions(moderate_members=True)
    async def cases(self, ctx, member: discord.Member):
        rows = DB.execute(
            """
            SELECT case_id, action, reason, created_at
            FROM cases
            WHERE guild_id = ? AND user_id = ?
            ORDER BY case_id DESC LIMIT 15
            """,
            (ctx.guild.id, member.id)
        ).fetchall()

        if not rows:
            return await ctx.send("No moderation cases found.")

        embed = discord.Embed(
            title=f"Cases • {member}",
            color=WHITE
        )

        for case_id, action, reason, created in rows:
            embed.add_field(
                name=f"Case #{case_id} • {action}",
                value=f"{reason or 'No reason'}\n{created[:10]}",
                inline=False
            )

        await ctx.send(embed=embed)

    @commands.hybrid_command(name="reason")
    @commands.has_permissions(moderate_members=True)
    async def reason(self, ctx, case_id: int, *, new_reason: str):
        if not get_case(ctx.guild.id, case_id):
            return await ctx.send("Case not found.")

        DB.execute(
            "UPDATE cases SET reason = ? WHERE guild_id = ? AND case_id = ?",
            (new_reason, ctx.guild.id, case_id)
        )

        DB.commit()

        await ctx.send(f"Reason updated for case `#{case_id}`.")

        await send_modlog(
            ctx.guild,
            "Case Reason Updated",
            f"Case: `#{case_id}`\nNew reason: {new_reason}\n"
            f"Moderator: {ctx.author.mention}"
        )

    @commands.hybrid_command(name="history")
    @commands.has_permissions(moderate_members=True)
    async def history(self, ctx, member: discord.Member):
        rows = DB.execute(
            """
            SELECT case_id, action, reason, created_at
            FROM cases
            WHERE guild_id = ? AND user_id = ?
            ORDER BY case_id DESC LIMIT 15
            """,
            (ctx.guild.id, member.id)
        ).fetchall()

        if not rows:
            return await ctx.send("No moderation history found.")

        lines = [
            f"`#{row[0]}` • **{row[1]}** — {row[2] or 'No reason'}"
            for row in rows
        ]

        embed = discord.Embed(
            title=f"Moderation History • {member}",
            description="\n".join(lines)[:4000],
            color=WHITE
        )

        await ctx.send(embed=embed)

    @commands.hybrid_command(name="modstats")
    @commands.has_permissions(moderate_members=True)
    async def modstats(self, ctx):
        rows = DB.execute(
            """
            SELECT action, COUNT(*)
            FROM cases
            WHERE guild_id = ?
            GROUP BY action
            """,
            (ctx.guild.id,)
        ).fetchall()

        embed = discord.Embed(
            title="Hikari • Moderation Statistics",
            color=WHITE
        )

        embed.description = (
            "\n".join(f"**{action}:** {count}" for action, count in rows)
            if rows else "No moderation cases recorded."
        )

        await ctx.send(embed=embed)

    # ==================================================
    # STAFF NOTES
    # ==================================================

    @commands.hybrid_command(name="modnote")
    @commands.has_permissions(moderate_members=True)
    async def modnote(self, ctx, member: discord.Member, *, note: str):
        cursor = DB.execute(
            """
            INSERT INTO notes
            (guild_id, user_id, moderator_id, note, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ctx.guild.id, member.id, ctx.author.id, note, timestamp())
        )

        DB.commit()

        await ctx.send(
            f"Private staff note saved. Note `#{cursor.lastrowid}`."
        )

    @commands.hybrid_command(name="notes")
    @commands.has_permissions(moderate_members=True)
    async def notes(self, ctx, member: discord.Member):
        rows = DB.execute(
            """
            SELECT note_id, moderator_id, note, created_at
            FROM notes
            WHERE guild_id = ? AND user_id = ?
            ORDER BY note_id DESC LIMIT 15
            """,
            (ctx.guild.id, member.id)
        ).fetchall()

        if not rows:
            return await send_private(ctx, "No staff notes found.")

        embed = discord.Embed(
            title=f"Staff Notes • {member}",
            color=WHITE
        )

        for note_id, moderator_id, note, created in rows:
            embed.add_field(
                name=f"Note #{note_id}",
                value=(
                    f"{note}\n"
                    f"By <@{moderator_id}> • {created[:10]}"
                ),
                inline=False
            )

        await send_private(ctx, embed=embed)

    @commands.hybrid_command(name="delnote")
    @commands.has_permissions(moderate_members=True)
    async def delnote(self, ctx, note_id: int):
        row = DB.execute(
            """
            SELECT note_id FROM notes
            WHERE guild_id = ? AND note_id = ?
            """,
            (ctx.guild.id, note_id)
        ).fetchone()

        if not row:
            return await ctx.send("Note not found.")

        DB.execute(
            "DELETE FROM notes WHERE guild_id = ? AND note_id = ?",
            (ctx.guild.id, note_id)
        )

        DB.commit()

        await ctx.send(f"Staff note `#{note_id}` deleted.")

    # ==================================================
    # STAFF TOOLS
    # ==================================================

    @commands.hybrid_command(name="stafflist")
    @commands.has_guild_permissions(manage_guild=True)
    async def stafflist(self, ctx):
        try:
            members = [
                member async for member in ctx.guild.fetch_members(limit=None)
            ]

        except discord.HTTPException:
            return await ctx.send("I couldn't retrieve the server members.")

        staff = [
            member.mention
            for member in members
            if member.guild_permissions.moderate_members
            or member.guild_permissions.administrator
        ]

        embed = discord.Embed(
            title="Server Staff",
            description="\n".join(staff)[:4000] if staff else "No staff found.",
            color=WHITE
        )

        await ctx.send(embed=embed)

    @commands.hybrid_command(name="modcheck")
    @commands.has_guild_permissions(manage_guild=True)
    async def modcheck(self, ctx, member: discord.Member):
        perms = member.guild_permissions

        names = [
            "administrator",
            "manage_guild",
            "manage_roles",
            "manage_messages",
            "ban_members",
            "kick_members",
            "moderate_members",
            "manage_channels",
            "move_members",
            "deafen_members"
        ]

        enabled = [
            name for name in names if getattr(perms, name)
        ]

        await ctx.send(
            f"**Permissions for {member.mention}:**\n"
            + (
                "\n".join(f"• {name}" for name in enabled)
                if enabled else "No listed permissions."
            )
        )

    # ==================================================
    # MESSAGE MANAGEMENT
    # ==================================================

    @commands.hybrid_command(name="purge")
    @commands.has_permissions(manage_messages=True)
    @commands.bot_has_permissions(
        manage_messages=True,
        read_message_history=True
    )
    async def purge(self, ctx, amount: int):
        if amount < 1 or amount > 1000:
            return await ctx.send("Choose an amount between 1 and 1000.")

        if amount > 100 and not await confirm_action(
            ctx, f"Delete up to {amount} recent messages in this channel?"
        ):
            return

        deleted = await ctx.channel.purge(
            limit=amount,
            reason=f"Message purge by {ctx.author}"
        )

        case_id = new_case(
            ctx.guild.id,
            ctx.author.id,
            ctx.author.id,
            "Message Purge",
            f"{len(deleted)} messages"
        )

        await ctx.send(
            f"Deleted **{len(deleted)}** messages. Case `#{case_id}`.",
            delete_after=8
        )

        await send_modlog(
            ctx.guild,
            "Messages Purged",
            f"Channel: {ctx.channel.mention}\n"
            f"Deleted: {len(deleted)}\nModerator: {ctx.author.mention}\n"
            f"Case: `#{case_id}`"
        )

    @commands.hybrid_command(name="clear")
    @commands.has_permissions(manage_messages=True)
    @commands.bot_has_permissions(
        manage_messages=True,
        read_message_history=True
    )
    async def clear(
        self, ctx, amount: int, member: discord.Member = None
    ):
        if amount < 1 or amount > 1000:
            return await ctx.send("Choose an amount between 1 and 1000.")

        if amount > 100 and not await confirm_action(
            ctx, f"Delete up to {amount} messages from this channel?"
        ):
            return

        message_check = (
            (lambda message: message.author.id == member.id)
            if member else None
        )

        deleted = await ctx.channel.purge(
            limit=amount,
            check=message_check,
            reason=f"Clear command by {ctx.author}"
        )

        case_id = new_case(
            ctx.guild.id,
            member.id if member else ctx.author.id,
            ctx.author.id,
            "Clear Messages",
            f"{len(deleted)} messages"
        )

        await ctx.send(
            f"Deleted **{len(deleted)}** messages. Case `#{case_id}`.",
            delete_after=8
        )

        await send_modlog(
            ctx.guild,
            "Messages Cleared",
            f"Channel: {ctx.channel.mention}\n"
            f"Target: {member.mention if member else 'All members'}\n"
            f"Deleted: {len(deleted)}\nCase: `#{case_id}`"
        )

    @commands.hybrid_command(name="slowmode")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def slowmode(self, ctx, seconds: int):
        if seconds < 0 or seconds > 21600:
            return await ctx.send(
                "Slowmode must be between 0 and 21,600 seconds."
            )

        await ctx.channel.edit(slowmode_delay=seconds)

        await ctx.send(
            "Slowmode disabled."
            if seconds == 0
            else f"Slowmode set to **{seconds} seconds**."
        )

        await send_modlog(
            ctx.guild,
            "Slowmode Updated",
            f"Channel: {ctx.channel.mention}\n"
            f"Seconds: {seconds}\nModerator: {ctx.author.mention}"
        )

    # ==================================================
    # CHANNEL MANAGEMENT
    # ==================================================

    @commands.hybrid_command(name="lock")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def lock(self, ctx, channel: discord.TextChannel = None):
        channel = channel or ctx.channel

        if not isinstance(channel, discord.TextChannel):
            return await ctx.send("Choose a text channel.")

        overwrite = channel.overwrites_for(ctx.guild.default_role)
        overwrite.send_messages = False

        await channel.set_permissions(
            ctx.guild.default_role,
            overwrite=overwrite
        )

        case_id = new_case(
            ctx.guild.id, ctx.author.id, ctx.author.id,
            "Channel Lock", channel.name
        )

        await ctx.send(
            f"{channel.mention} has been locked. Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Channel Locked",
            f"Channel: {channel.mention}\nModerator: {ctx.author.mention}"
        )

    @commands.hybrid_command(name="unlock")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def unlock(self, ctx, channel: discord.TextChannel = None):
        channel = channel or ctx.channel

        if not isinstance(channel, discord.TextChannel):
            return await ctx.send("Choose a text channel.")

        overwrite = channel.overwrites_for(ctx.guild.default_role)
        overwrite.send_messages = None

        await channel.set_permissions(
            ctx.guild.default_role,
            overwrite=overwrite
        )

        case_id = new_case(
            ctx.guild.id, ctx.author.id, ctx.author.id,
            "Channel Unlock", channel.name
        )

        await ctx.send(
            f"{channel.mention} has been unlocked. Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Channel Unlocked",
            f"Channel: {channel.mention}\nModerator: {ctx.author.mention}"
        )

    @commands.hybrid_command(name="hide")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def hide(self, ctx, channel: discord.TextChannel = None):
        channel = channel or ctx.channel

        if not isinstance(channel, discord.TextChannel):
            return await ctx.send("Choose a text channel.")

        overwrite = channel.overwrites_for(ctx.guild.default_role)
        overwrite.view_channel = False

        await channel.set_permissions(
            ctx.guild.default_role,
            overwrite=overwrite
        )

        await ctx.send(f"{channel.mention} is now hidden from @everyone.")

        await send_modlog(
            ctx.guild,
            "Channel Hidden",
            f"Channel: {channel.mention}\nModerator: {ctx.author.mention}"
        )

    @commands.hybrid_command(name="unhide")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def unhide(self, ctx, channel: discord.TextChannel = None):
        channel = channel or ctx.channel

        if not isinstance(channel, discord.TextChannel):
            return await ctx.send("Choose a text channel.")

        overwrite = channel.overwrites_for(ctx.guild.default_role)
        overwrite.view_channel = None

        await channel.set_permissions(
            ctx.guild.default_role,
            overwrite=overwrite
        )

        await ctx.send(f"{channel.mention} is visible to @everyone again.")

        await send_modlog(
            ctx.guild,
            "Channel Unhidden",
            f"Channel: {channel.mention}\nModerator: {ctx.author.mention}"
        )

    @commands.hybrid_command(name="nuke")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def nuke(self, ctx):
        channel = ctx.channel

        if not isinstance(channel, discord.TextChannel):
            return await ctx.send("This command requires a text channel.")

        if not await confirm_action(
            ctx,
            f"Recreate {channel.mention}? The existing channel will be deleted."
        ):
            return

        new_channel = await channel.clone(
            reason=f"Channel recreated by {ctx.author}"
        )

        await new_channel.edit(position=channel.position)

        await channel.delete(
            reason=f"Channel recreated by {ctx.author}"
        )

        case_id = new_case(
            ctx.guild.id,
            ctx.author.id,
            ctx.author.id,
            "Channel Recreated",
            channel.name
        )

        await new_channel.send(
            embed=make_embed(
                f"Channel recreated by {ctx.author.mention}. "
                f"Case `#{case_id}`."
            )
        )

        await send_modlog(
            ctx.guild,
            "Channel Recreated",
            f"Channel: #{channel.name}\nModerator: {ctx.author.mention}\n"
            f"Case: `#{case_id}`"
        )

    @commands.hybrid_command(name="lockdown")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def lockdown(self, ctx):
        channel = ctx.channel

        if not isinstance(channel, discord.TextChannel):
            return await ctx.send("This command requires a text channel.")

        overwrite = channel.overwrites_for(ctx.guild.default_role)
        overwrite.send_messages = False

        await channel.set_permissions(
            ctx.guild.default_role,
            overwrite=overwrite
        )

        case_id = new_case(
            ctx.guild.id,
            ctx.author.id,
            ctx.author.id,
            "Channel Lockdown",
            channel.name
        )

        await ctx.send(
            f"**Lockdown enabled** in {channel.mention}. "
            f"Case `#{case_id}`."
        )

        await send_modlog(
            ctx.guild,
            "Channel Lockdown",
            f"Channel: {channel.mention}\nModerator: {ctx.author.mention}\n"
            f"Case: `#{case_id}`"
        )


# ==================================================
# SETUP
# ==================================================

async def setup(bot):
    await bot.add_cog(Moderation(bot))

