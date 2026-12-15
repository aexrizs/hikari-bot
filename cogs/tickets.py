
import sqlite3
from datetime import datetime, timezone, timedelta

import discord
from discord.ext import commands, tasks


# ==================================================
# DATABASE
# ==================================================

DB = sqlite3.connect("hikari_tickets.sqlite3")
DB.row_factory = sqlite3.Row

DB.execute("""
CREATE TABLE IF NOT EXISTS ticket_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    ping_role_id INTEGER,
    ban_role_id INTEGER
)
""")

DB.execute("""
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    username TEXT,
    display_name TEXT,
    initial_message TEXT,
    channel_id INTEGER,
    thread_id INTEGER,
    message_id INTEGER,
    status TEXT DEFAULT 'open',
    claimed_by INTEGER,
    claimed_by_name TEXT,
    member_messages INTEGER DEFAULT 1,
    staff_messages INTEGER DEFAULT 0,
    created_at TEXT,
    closed_at TEXT,
    last_member_message_at TEXT,
    closure_reason TEXT,
    issue_summary TEXT
)
""")

# Database migrations for existing installations.

def add_column(table, column, definition):
    columns = [
        row["name"]
        for row in DB.execute(f"PRAGMA table_info({table})")
    ]

    if column not in columns:
        DB.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
        )


add_column("ticket_config", "ban_role_id", "INTEGER")

add_column("tickets", "last_member_message_at", "TEXT")
add_column("tickets", "closure_reason", "TEXT")
add_column("tickets", "issue_summary", "TEXT")

# Existing open tickets receive a starting inactivity timestamp.
DB.execute("""
UPDATE tickets
SET last_member_message_at = created_at
WHERE last_member_message_at IS NULL
AND status IN ('open', 'claimed')
""")

DB.commit()


# ==================================================
# SETTINGS
# ==================================================

WHITE = discord.Color.from_rgb(255, 255, 255)

PHT = timezone(timedelta(hours=8))

TICKET_INACTIVITY_HOURS = 24


# ==================================================
# EMBEDS
# ==================================================

def ticket_embed(title, description=None):

    embed = discord.Embed(
        title=title,
        description=description,
        color=WHITE
    )

    embed.set_footer(
        text=(
            "Yunoria Tickets • "
            f"{datetime.now(PHT).strftime('%B %d, %Y | %I:%M:%S %p')} PHT"
        )
    )

    return embed


def short_text(value, limit=4000):
    return (value or "No text provided.")[:limit]


def parse_datetime(value):

    if not value:
        return None

    try:
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def ticket_duration(ticket):

    created = parse_datetime(ticket["created_at"])

    if not created:
        return "Unknown"

    closed = (
        parse_datetime(ticket["closed_at"])
        or datetime.now(timezone.utc)
    )

    seconds = max(0, int((closed - created).total_seconds()))

    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)

    parts = []

    if hours:
        parts.append(f"{hours}h")

    if minutes:
        parts.append(f"{minutes}m")

    if seconds or not parts:
        parts.append(f"{seconds}s")

    return ", ".join(parts)


def make_issue_summary(ticket):

    # Uses the member's initial issue description.
    # This does not claim to be an AI-generated conversation summary.

    original = (ticket["initial_message"] or "").strip()

    if not original:
        return "No issue description was provided."

    original = original.split("**Attachments:**")[0].strip()

    if len(original) > 450:
        original = original[:447].rsplit(" ", 1)[0] + "..."

    return original or "No issue description was provided."


def closure_embed(ticket, reason, closer):

    summary = make_issue_summary(ticket)

    embed = ticket_embed(
        f"Ticket #{ticket['ticket_id']} Closed"
    )

    embed.add_field(
        name="Member",
        value=f"<@{ticket['user_id']}>",
        inline=True
    )

    embed.add_field(
        name="Claimed By",
        value=ticket["claimed_by_name"] or "Unclaimed",
        inline=True
    )

    embed.add_field(
        name="Closed By",
        value=closer,
        inline=True
    )

    embed.add_field(
        name="Closure Reason",
        value=reason,
        inline=False
    )

    embed.add_field(
        name="Issue Summary",
        value=short_text(summary, 1000),
        inline=False
    )

    embed.add_field(
        name="Ticket Duration",
        value=ticket_duration(ticket),
        inline=True
    )

    embed.add_field(
        name="Member Messages",
        value=str(ticket["member_messages"]),
        inline=True
    )

    embed.add_field(
        name="Staff Replies",
        value=str(ticket["staff_messages"]),
        inline=True
    )

    return embed


async def get_attachments(message):

    files = []

    for attachment in message.attachments:

        try:
            files.append(await attachment.to_file())

        except discord.HTTPException:
            pass

    return files


# ==================================================
# TICKET BUTTONS
# ==================================================

class TicketControls(discord.ui.View):

    def __init__(
        self,
        cog,
        ticket_id,
        claimed=False,
        closed=False
    ):

        super().__init__(timeout=None)

        self.cog = cog
        self.ticket_id = ticket_id

        claim_button = discord.ui.Button(
            label="Claim",
            style=discord.ButtonStyle.success,
            custom_id=f"yunoria_ticket_claim:{ticket_id}",
            disabled=claimed or closed
        )

        close_button = discord.ui.Button(
            label="Close",
            style=discord.ButtonStyle.danger,
            custom_id=f"yunoria_ticket_close:{ticket_id}",
            disabled=closed
        )

        claim_button.callback = self.claim
        close_button.callback = self.close

        self.add_item(claim_button)
        self.add_item(close_button)

    async def claim(self, interaction):

        await self.cog.claim_ticket(
            interaction,
            self.ticket_id
        )

    async def close(self, interaction):

        await self.cog.close_ticket(
            interaction,
            self.ticket_id
        )


# ==================================================
# TICKETS COG
# ==================================================

class Tickets(commands.Cog):

    def __init__(self, bot):

        self.bot = bot

    # ==================================================
    # LOAD
    # ==================================================

    async def cog_load(self):

        rows = DB.execute("""
            SELECT ticket_id, message_id, status
            FROM tickets
            WHERE status IN ('open', 'claimed')
        """).fetchall()

        for row in rows:

            if row["message_id"]:

                self.bot.add_view(
                    TicketControls(
                        self,
                        row["ticket_id"],
                        claimed=row["status"] == "claimed"
                    ),
                    message_id=row["message_id"]
                )

        self.inactivity_checker.start()

    def cog_unload(self):

        self.inactivity_checker.cancel()

    # ==================================================
    # INACTIVITY CHECKER
    # ==================================================

    @tasks.loop(minutes=1)
    async def inactivity_checker(self):

        now = datetime.now(timezone.utc)

        rows = DB.execute("""
            SELECT *
            FROM tickets
            WHERE status IN ('open', 'claimed')
        """).fetchall()

        for ticket in rows:

            last_message = parse_datetime(
                ticket["last_member_message_at"]
            )

            if not last_message:
                continue

            elapsed = now - last_message

            if elapsed >= timedelta(
                hours=TICKET_INACTIVITY_HOURS
            ):

                await self.auto_close_ticket(ticket)

    @inactivity_checker.before_loop
    async def before_inactivity_checker(self):

        await self.bot.wait_until_ready()

    # ==================================================
    # CLOSE TICKET RECORD
    # ==================================================

    async def close_record(
        self,
        ticket_id,
        reason,
        closer
    ):

        ticket = DB.execute("""
            SELECT *
            FROM tickets
            WHERE ticket_id = ?
        """, (ticket_id,)).fetchone()

        if not ticket or ticket["status"] == "closed":
            return None

        closed_at = datetime.now(timezone.utc).isoformat()

        summary = make_issue_summary(ticket)

        DB.execute("""
            UPDATE tickets
            SET status = 'closed',
                closed_at = ?,
                closure_reason = ?,
                issue_summary = ?
            WHERE ticket_id = ?
            AND status IN ('open', 'claimed')
        """, (
            closed_at,
            reason,
            summary,
            ticket_id
        ))

        changed = DB.execute(
            "SELECT changes()"
        ).fetchone()[0]

        DB.commit()

        if not changed:
            return None

        updated = DB.execute("""
            SELECT *
            FROM tickets
            WHERE ticket_id = ?
        """, (ticket_id,)).fetchone()

        return updated

    # ==================================================
    # FINISH CLOSURE
    # ==================================================

    async def finish_closure(
        self,
        ticket,
        closer,
        interaction=None
    ):

        embed = closure_embed(
            ticket,
            ticket["closure_reason"] or "Closed",
            closer
        )

        if interaction:

            await interaction.response.edit_message(
                embed=embed,
                view=TicketControls(
                    self,
                    ticket["ticket_id"],
                    closed=True
                )
            )

        else:

            try:

                channel = self.bot.get_channel(
                    ticket["channel_id"]
                )

                if channel:

                    starter = await channel.fetch_message(
                        ticket["message_id"]
                    )

                    await starter.edit(
                        embed=embed,
                        view=TicketControls(
                            self,
                            ticket["ticket_id"],
                            closed=True
                        )
                    )

            except (discord.HTTPException, TypeError):
                pass

        # Notify the member.

        try:

            user = await self.bot.fetch_user(
                ticket["user_id"]
            )

            await user.send(embed=embed)

        except discord.HTTPException:
            pass

        # Notify the ticket thread.

        try:

            guild = self.bot.get_guild(
                ticket["guild_id"]
            )

            if guild and ticket["thread_id"]:

                thread = await guild.fetch_channel(
                    ticket["thread_id"]
                )

                await thread.send(embed=embed)

                await thread.edit(
                    locked=True,
                    archived=True
                )

        except discord.HTTPException:
            pass

    # ==================================================
    # AUTOMATIC INACTIVITY CLOSURE
    # ==================================================

    async def auto_close_ticket(self, ticket):

        updated = await self.close_record(
            ticket["ticket_id"],
            "inactive ticket",
            "Yunoria Automatic System"
        )

        if not updated:
            return

        await self.finish_closure(
            updated,
            "Yunoria Automatic System"
        )

    # ==================================================
    # STAFF PERMISSION CHECK
    # ==================================================

    async def can_manage_ticket(self, interaction):

        if not interaction.guild or not interaction.message:
            return False

        ticket = DB.execute("""
            SELECT guild_id, message_id
            FROM tickets
            WHERE message_id = ?
        """, (interaction.message.id,)).fetchone()

        if not ticket:
            return False

        if ticket["guild_id"] != interaction.guild.id:
            return False

        member = interaction.user

        if not isinstance(member, discord.Member):

            try:

                member = await interaction.guild.fetch_member(
                    interaction.user.id
                )

            except discord.HTTPException:
                return False

        return self.is_staff(member, interaction.guild.id)

    # ==================================================
    # STAFF ROLE CHECK
    # ==================================================

    def is_staff(self, member, guild_id):

        if member.guild_permissions.administrator:
            return True

        if member.guild_permissions.manage_messages:
            return True

        config = DB.execute("""
            SELECT ping_role_id
            FROM ticket_config
            WHERE guild_id = ?
        """, (guild_id,)).fetchone()

        if not config or not config["ping_role_id"]:
            return False

        return any(
            role.id == config["ping_role_id"]
            for role in member.roles
        )

    # ==================================================
    # COMMAND GROUP
    # ==================================================

    @commands.group(
        name="ticket",
        invoke_without_command=True
    )
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket(self, ctx):

        embed = ticket_embed(
            "Yunoria Ticket Commands",
            "Manage your ticket system."
        )

        embed.add_field(
            name="Configuration",
            value=(
                "`!ticket set #channel`\n"
                "`!ticket pingrole @Role`\n"
                "`!ticket removepingrole`\n"
                "`!ticket banrole @Role`\n"
                "`!ticket banrole`\n"
                "`!ticket disable`\n"
                "`!ticket status`"
            ),
            inline=False
        )

        embed.add_field(
            name="Ticket Management",
            value=(
                "`!ticket ban` - Ban the member in the current ticket.\n"
                "`!ticket unban` - Remove the ticket ban."
            ),
            inline=False
        )

        await ctx.send(embed=embed)

    # ==================================================
    # SET STAFF INBOX
    # ==================================================

    @ticket.command(name="set")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_set(self, ctx, channel: discord.TextChannel):

        DB.execute("""
            INSERT INTO ticket_config (
                guild_id,
                channel_id
            )
            VALUES (?, ?)
            ON CONFLICT(guild_id)
            DO UPDATE SET channel_id = excluded.channel_id
        """, (
            ctx.guild.id,
            channel.id
        ))

        DB.commit()

        await ctx.send(
            embed=ticket_embed(
                "Ticket Inbox Updated",
                f"Staff inbox set to {channel.mention}."
            )
        )

    # ==================================================
    # SET STAFF ROLE
    # ==================================================

    @ticket.command(name="pingrole")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_pingrole(self, ctx, role: discord.Role):

        config = DB.execute("""
            SELECT guild_id
            FROM ticket_config
            WHERE guild_id = ?
        """, (ctx.guild.id,)).fetchone()

        if not config:

            await ctx.send(
                "Set your staff inbox first using `!ticket set #channel`."
            )
            return

        DB.execute("""
            UPDATE ticket_config
            SET ping_role_id = ?
            WHERE guild_id = ?
        """, (
            role.id,
            ctx.guild.id
        ))

        DB.commit()

        await ctx.send(
            embed=ticket_embed(
                "Staff Role Updated",
                f"{role.mention} can now claim and close tickets."
            )
        )

    # ==================================================
    # REMOVE STAFF ROLE
    # ==================================================

    @ticket.command(name="removepingrole")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_removepingrole(self, ctx):

        DB.execute("""
            UPDATE ticket_config
            SET ping_role_id = NULL
            WHERE guild_id = ?
        """, (ctx.guild.id,))

        DB.commit()

        await ctx.send(
            embed=ticket_embed(
                "Staff Role Removed",
                "The configured staff role has been removed."
            )
        )

    # ==================================================
    # CONFIGURE TICKET BAN ROLE
    # ==================================================

    @ticket.command(name="banrole")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_banrole(
        self,
        ctx,
        role: discord.Role = None
    ):

        config = DB.execute("""
            SELECT guild_id
            FROM ticket_config
            WHERE guild_id = ?
        """, (ctx.guild.id,)).fetchone()

        if not config:

            await ctx.send(
                "Set your ticket inbox first using `!ticket set #channel`."
            )
            return

        if role is None:

            current = DB.execute("""
                SELECT ban_role_id
                FROM ticket_config
                WHERE guild_id = ?
            """, (ctx.guild.id,)).fetchone()

            current_role = (
                ctx.guild.get_role(current["ban_role_id"])
                if current and current["ban_role_id"]
                else None
            )

            await ctx.send(
                embed=ticket_embed(
                    "Ticket Ban Role",
                    current_role.mention if current_role else
                    "No ticket ban role has been configured."
                )
            )
            return

        if role >= ctx.guild.me.top_role:

            await ctx.send(
                "My highest role must be above the ticket ban role."
            )
            return

        DB.execute("""
            UPDATE ticket_config
            SET ban_role_id = ?
            WHERE guild_id = ?
        """, (
            role.id,
            ctx.guild.id
        ))

        DB.commit()

        await ctx.send(
            embed=ticket_embed(
                "Ticket Ban Role Updated",
                f"Members banned from tickets will receive {role.mention}."
            )
        )

    # ==================================================
    # BAN MEMBER IN CURRENT TICKET
    # ==================================================

    @ticket.command(name="ban")
    @commands.guild_only()
    async def ticket_ban(self, ctx):

        if not isinstance(ctx.channel, discord.Thread):

            await ctx.send(
                "This command must be used inside a ticket thread."
            )
            return

        if not self.is_staff(ctx.author, ctx.guild.id):

            await ctx.send(
                "You don't have permission to ban ticket members."
            )
            return

        ticket = DB.execute("""
            SELECT *
            FROM tickets
            WHERE thread_id = ?
            AND status IN ('open', 'claimed')
        """, (ctx.channel.id,)).fetchone()

        if not ticket:

            await ctx.send(
                "No active ticket was found in this thread."
            )
            return

        config = DB.execute("""
            SELECT ban_role_id
            FROM ticket_config
            WHERE guild_id = ?
        """, (ctx.guild.id,)).fetchone()

        if not config or not config["ban_role_id"]:

            await ctx.send(
                "No ticket ban role is configured. Use `!ticket banrole @Role` first."
            )
            return

        role = ctx.guild.get_role(
            config["ban_role_id"]
        )

        if not role:

            await ctx.send(
                "The configured ticket ban role no longer exists."
            )
            return

        if role >= ctx.guild.me.top_role:

            await ctx.send(
                "My highest role must be above the ticket ban role."
            )
            return

        try:

            member = await ctx.guild.fetch_member(
                ticket["user_id"]
            )

            if role in member.roles:

                await ctx.send(
                    "This member is already ticket-banned."
                )
                return

            await member.add_roles(
                role,
                reason=f"Ticket ban by {ctx.author}"
            )

            await ctx.send(
                embed=ticket_embed(
                    "Member Ticket-Banned",
                    f"{member.mention} has been given {role.mention}.\n\n"
                    "They will no longer be able to create or use DM tickets "
                    "in this server."
                )
            )

        except discord.NotFound:

            await ctx.send(
                "The ticket member is no longer in this server."
            )

        except discord.Forbidden:

            await ctx.send(
                "I don't have permission to assign that role."
            )

    # ==================================================
    # UNBAN MEMBER IN CURRENT TICKET
    # ==================================================

    @ticket.command(name="unban")
    @commands.guild_only()
    async def ticket_unban(self, ctx):

        if not isinstance(ctx.channel, discord.Thread):

            await ctx.send(
                "This command must be used inside a ticket thread."
            )
            return

        if not self.is_staff(ctx.author, ctx.guild.id):

            await ctx.send(
                "You don't have permission to remove ticket bans."
            )
            return

        ticket = DB.execute("""
            SELECT *
            FROM tickets
            WHERE thread_id = ?
            ORDER BY ticket_id DESC
            LIMIT 1
        """, (ctx.channel.id,)).fetchone()

        if not ticket:

            await ctx.send(
                "No ticket was found in this thread."
            )
            return

        config = DB.execute("""
            SELECT ban_role_id
            FROM ticket_config
            WHERE guild_id = ?
        """, (ctx.guild.id,)).fetchone()

        if not config or not config["ban_role_id"]:

            await ctx.send(
                "No ticket ban role is configured."
            )
            return

        role = ctx.guild.get_role(
            config["ban_role_id"]
        )

        if not role:

            await ctx.send(
                "The configured ticket ban role could not be found."
            )
            return

        try:

            member = await ctx.guild.fetch_member(
                ticket["user_id"]
            )

            if role not in member.roles:

                await ctx.send(
                    "This member does not have the ticket ban role."
                )
                return

            await member.remove_roles(
                role,
                reason=f"Ticket ban removed by {ctx.author}"
            )

            await ctx.send(
                embed=ticket_embed(
                    "Ticket Ban Removed",
                    f"{member.mention} no longer has {role.mention}."
                )
            )

        except discord.NotFound:

            await ctx.send(
                "The ticket member is no longer in this server."
            )

        except discord.Forbidden:

            await ctx.send(
                "I don't have permission to remove that role."
            )

    # ==================================================
    # DISABLE TICKETS
    # ==================================================

    @ticket.command(name="disable")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_disable(self, ctx):

        DB.execute("""
            DELETE FROM ticket_config
            WHERE guild_id = ?
        """, (ctx.guild.id,))

        DB.commit()

        await ctx.send(
            embed=ticket_embed(
                "Tickets Disabled",
                "New ticket creation has been disabled."
            )
        )

    # ==================================================
    # TICKET STATUS
    # ==================================================

    @ticket.command(name="status")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_status(self, ctx):

        config = DB.execute("""
            SELECT *
            FROM ticket_config
            WHERE guild_id = ?
        """, (ctx.guild.id,)).fetchone()

        if not config:

            await ctx.send("Tickets are currently disabled.")
            return

        channel = ctx.guild.get_channel(
            config["channel_id"]
        )

        role = (
            ctx.guild.get_role(config["ping_role_id"])
            if config["ping_role_id"]
            else None
        )

        ban_role = (
            ctx.guild.get_role(config["ban_role_id"])
            if config["ban_role_id"]
            else None
        )

        embed = ticket_embed("Ticket Configuration")

        embed.add_field(
            name="Staff Inbox",
            value=channel.mention if channel else "Not found",
            inline=False
        )

        embed.add_field(
            name="Staff Role",
            value=role.mention if role else "None",
            inline=False
        )

        embed.add_field(
            name="Ticket Ban Role",
            value=ban_role.mention if ban_role else "None",
            inline=False
        )

        embed.add_field(
            name="Inactivity Timeout",
            value="24 hours",
            inline=False
        )

        await ctx.send(embed=embed)

    # ==================================================
    # CREATE TICKET
    # ==================================================

    async def create_ticket(self, message, guild, config):

        channel = guild.get_channel(
            config["channel_id"]
        )

        if not isinstance(channel, discord.TextChannel):

            await message.channel.send(
                "The ticket inbox could not be found. Contact staff."
            )
            return

        member = guild.get_member(message.author.id)

        display_name = (
            member.display_name
            if member
            else message.author.global_name or message.author.name
        )

        username = message.author.name

        now = datetime.now(timezone.utc).isoformat()

        initial_message = message.content or "No text provided."

        if message.attachments:

            initial_message += "\n\n**Attachments:**\n" + "\n".join(
                attachment.url for attachment in message.attachments
            )

        cursor = DB.execute("""
            INSERT INTO tickets (
                guild_id,
                user_id,
                username,
                display_name,
                initial_message,
                channel_id,
                status,
                member_messages,
                staff_messages,
                created_at,
                last_member_message_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 'open', 1, 0, ?, ?)
        """, (
            guild.id,
            message.author.id,
            username,
            display_name,
            initial_message,
            channel.id,
            now,
            now
        ))

        ticket_id = cursor.lastrowid

        DB.commit()

        embed = ticket_embed(
            f"New Support Ticket #{ticket_id}",
            short_text(initial_message)
        )

        embed.add_field(
            name="Member",
            value=f"{message.author.mention}\n{display_name}",
            inline=True
        )

        embed.add_field(
            name="Username",
            value=username,
            inline=True
        )

        embed.add_field(
            name="User ID",
            value=str(message.author.id),
            inline=False
        )

        embed.add_field(
            name="Claimed By",
            value="Unclaimed",
            inline=False
        )

        embed.add_field(
            name="Status",
            value="Open",
            inline=False
        )

        embed.add_field(
            name="Inactivity Limit",
            value="24 hours",
            inline=False
        )

        files = await get_attachments(message)

        role_id = config["ping_role_id"]

        ping_content = (
            f"<@&{role_id}>"
            if role_id
            else None
        )

        try:

            starter = await channel.send(
                content=ping_content,
                embed=embed,
                view=TicketControls(self, ticket_id),
                files=files,
                allowed_mentions=discord.AllowedMentions(
                    roles=True,
                    users=False,
                    everyone=False
                )
            )

            thread = await starter.create_thread(
                name=f"open-{username}"[:100],
                auto_archive_duration=1440
            )

            initial_embed = ticket_embed(
                "Initial Member Message",
                short_text(initial_message)
            )

            initial_embed.add_field(
                name="Member",
                value=f"{message.author} (`{message.author.id}`)",
                inline=False
            )

            initial_embed.add_field(
                name="Display Name",
                value=display_name,
                inline=False
            )

            initial_files = await get_attachments(message)

            await thread.send(
                embed=initial_embed,
                files=initial_files
            )

            DB.execute("""
                UPDATE tickets
                SET thread_id = ?,
                    message_id = ?
                WHERE ticket_id = ?
            """, (
                thread.id,
                starter.id,
                ticket_id
            ))

            DB.commit()

            self.bot.add_view(
                TicketControls(self, ticket_id),
                message_id=starter.id
            )

            await message.channel.send(
                embed=ticket_embed(
                    "Ticket Created",
                    f"Your ticket has been created!\n\n"
                    f"**Ticket ID:** #{ticket_id}\n"
                    "Please wait for staff to claim your ticket.\n\n"
                    "**Important:** Your ticket will automatically close "
                    "if you do not reply within 24 hours."
                )
            )

        except (discord.HTTPException, discord.Forbidden):

            DB.execute("""
                DELETE FROM tickets
                WHERE ticket_id = ?
            """, (ticket_id,))

            DB.commit()

            await message.channel.send(
                "I couldn't create your ticket. Please contact staff."
            )

    # ==================================================
    # CHECK TICKET BAN
    # ==================================================

    async def is_ticket_banned(self, guild, user_id):

        config = DB.execute("""
            SELECT ban_role_id
            FROM ticket_config
            WHERE guild_id = ?
        """, (guild.id,)).fetchone()

        if not config or not config["ban_role_id"]:
            return False

        role = guild.get_role(
            config["ban_role_id"]
        )

        if not role:
            return False

        member = guild.get_member(user_id)

        if member is None:

            try:

                member = await guild.fetch_member(user_id)

            except discord.NotFound:
                return False

            except discord.HTTPException:
                # Fail closed if membership cannot be verified.
                return True

        return any(
            member_role.id == role.id
            for member_role in member.roles
        )

    # ==================================================
    # MESSAGE HANDLER
    # ==================================================

    @commands.Cog.listener()
    async def on_message(self, message):

        if message.author.bot:
            return

        # --------------------------------------------------
        # MEMBER DM
        # --------------------------------------------------

        if isinstance(message.channel, discord.DMChannel):

            existing = DB.execute("""
                SELECT *
                FROM tickets
                WHERE user_id = ?
                AND status IN ('open', 'claimed')
                ORDER BY ticket_id DESC
                LIMIT 1
            """, (message.author.id,)).fetchone()

            if existing:

                guild = self.bot.get_guild(
                    existing["guild_id"]
                )

                if guild is None:

                    await message.channel.send(
                        "I couldn't find your ticket's server."
                    )
                    return

                if await self.is_ticket_banned(
                    guild,
                    message.author.id
                ):

                    await message.channel.send(
                        "You are currently restricted from using this server's ticket system."
                    )
                    return

                try:

                    thread = await guild.fetch_channel(
                        existing["thread_id"]
                    )

                except discord.HTTPException:

                    await message.channel.send(
                        "Your ticket thread could not be found."
                    )
                    return

                files = await get_attachments(message)

                content = message.content or "No text provided."

                if message.attachments:

                    content += "\n\n**Attachments:**\n" + "\n".join(
                        attachment.url for attachment in message.attachments
                    )

                embed = ticket_embed(
                    "Member Message",
                    short_text(content)
                )

                embed.add_field(
                    name="Member",
                    value=f"{message.author} (`{message.author.id}`)",
                    inline=False
                )

                try:

                    await thread.send(
                        embed=embed,
                        files=files
                    )

                    now = datetime.now(timezone.utc).isoformat()

                    DB.execute("""
                        UPDATE tickets
                        SET member_messages = member_messages + 1,
                            last_member_message_at = ?
                        WHERE ticket_id = ?
                        AND status IN ('open', 'claimed')
                    """, (
                        now,
                        existing["ticket_id"]
                    ))

                    DB.commit()

                except discord.HTTPException:

                    await message.channel.send(
                        "Your message couldn't be delivered to staff."
                    )

                return

            # --------------------------------------------------
            # FIND SERVER CONFIGURATION
            # --------------------------------------------------

            configs = DB.execute("""
                SELECT *
                FROM ticket_config
                ORDER BY guild_id
            """).fetchall()

            config = None
            guild = None

            for item in configs:

                found_guild = self.bot.get_guild(
                    item["guild_id"]
                )

                if not found_guild:
                    continue

                config = item
                guild = found_guild
                break

            if not config or not guild:

                await message.channel.send(
                    "The ticket system is currently unavailable."
                )
                return

            # Check ticket ban before creating a new ticket.

            if await self.is_ticket_banned(
                guild,
                message.author.id
            ):

                await message.channel.send(
                    "You are currently restricted from using this server's ticket system."
                )
                return

            await self.create_ticket(
                message,
                guild,
                config
            )

            return

        # --------------------------------------------------
        # STAFF THREAD REPLY
        # --------------------------------------------------

        if isinstance(message.channel, discord.Thread):

            ticket = DB.execute("""
                SELECT *
                FROM tickets
                WHERE thread_id = ?
                AND status IN ('open', 'claimed')
            """, (message.channel.id,)).fetchone()

            if not ticket:
                return

            if not message.guild:
                return

            member = message.author

            if not isinstance(member, discord.Member):
                return

            if not self.is_staff(member, ticket["guild_id"]):

                await message.reply(
                    "You don't have permission to reply to this ticket.",
                    mention_author=False
                )
                return

            if ticket["status"] != "claimed":

                await message.reply(
                    "Please claim this ticket before replying.",
                    mention_author=False
                )
                return

            try:

                user = await self.bot.fetch_user(
                    ticket["user_id"]
                )

            except discord.HTTPException:

                await message.reply(
                    "I couldn't find the member's account.",
                    mention_author=False
                )
                return

            files = await get_attachments(message)

            content = message.content or "No text provided."

            if message.attachments:

                content += "\n\n**Attachments:**\n" + "\n".join(
                    attachment.url for attachment in message.attachments
                )

            embed = ticket_embed(
                f"Reply from {message.author.display_name}",
                short_text(content)
            )

            embed.set_footer(
                text=(
                    f"Yunoria Tickets • Ticket #{ticket['ticket_id']} • "
                    f"{datetime.now(PHT).strftime('%B %d, %Y | %I:%M:%S %p')} PHT"
                )
            )

            try:

                await user.send(
                    embed=embed,
                    files=files
                )

                DB.execute("""
                    UPDATE tickets
                    SET staff_messages = staff_messages + 1
                    WHERE ticket_id = ?
                """, (ticket["ticket_id"],))

                DB.commit()

            except discord.Forbidden:

                await message.reply(
                    "I couldn't DM the member. Their DMs may be disabled.",
                    mention_author=False
                )

            except discord.HTTPException:

                await message.reply(
                    "Your reply couldn't be delivered.",
                    mention_author=False
                )

    # ==================================================
    # CLAIM TICKET
    # ==================================================

    async def claim_ticket(self, interaction, ticket_id):

        if not await self.can_manage_ticket(interaction):

            await interaction.response.send_message(
                "You don't have permission to claim this ticket.",
                ephemeral=True
            )
            return

        ticket = DB.execute("""
            SELECT *
            FROM tickets
            WHERE ticket_id = ?
        """, (ticket_id,)).fetchone()

        if not ticket or ticket["status"] == "closed":

            await interaction.response.send_message(
                "This ticket is already closed.",
                ephemeral=True
            )
            return

        if ticket["status"] == "claimed":

            await interaction.response.send_message(
                f"This ticket has already been claimed by "
                f"**{ticket['claimed_by_name']}**.",
                ephemeral=True
            )
            return

        staff_name = interaction.user.display_name

        DB.execute("""
            UPDATE tickets
            SET status = 'claimed',
                claimed_by = ?,
                claimed_by_name = ?
            WHERE ticket_id = ?
            AND status = 'open'
        """, (
            interaction.user.id,
            staff_name,
            ticket_id
        ))

        changed = DB.execute(
            "SELECT changes()"
        ).fetchone()[0]

        DB.commit()

        if not changed:

            await interaction.response.send_message(
                "This ticket has already been claimed or closed.",
                ephemeral=True
            )
            return

        embed = ticket_embed(
            f"Support Ticket #{ticket_id}",
            short_text(ticket["initial_message"])
        )

        embed.add_field(
            name="Member",
            value=f"<@{ticket['user_id']}>",
            inline=True
        )

        embed.add_field(
            name="Username",
            value=ticket["username"] or "Unknown",
            inline=True
        )

        embed.add_field(
            name="User ID",
            value=str(ticket["user_id"]),
            inline=False
        )

        embed.add_field(
            name="Claimed By",
            value=f"{interaction.user.mention}\n{staff_name}",
            inline=False
        )

        embed.add_field(
            name="Status",
            value="Claimed",
            inline=False
        )

        await interaction.response.edit_message(
            embed=embed,
            view=TicketControls(
                self,
                ticket_id,
                claimed=True
            )
        )

        try:

            thread = await interaction.guild.fetch_channel(
                ticket["thread_id"]
            )

            await thread.edit(
                name=f"claimed-{ticket['username']}"[:100]
            )

            await thread.send(
                f"This ticket has been claimed by {interaction.user.mention}."
            )

        except discord.HTTPException:
            pass

        try:

            user = await self.bot.fetch_user(
                ticket["user_id"]
            )

            await user.send(
                embed=ticket_embed(
                    "Your Ticket Has Been Claimed",
                    f"Your ticket has been claimed by **{staff_name}**.\n"
                    "A staff member will respond shortly."
                )
            )

        except discord.HTTPException:
            pass

    # ==================================================
    # CLOSE TICKET
    # ==================================================

    async def close_ticket(self, interaction, ticket_id):

        if not await self.can_manage_ticket(interaction):

            await interaction.response.send_message(
                "You don't have permission to close this ticket.",
                ephemeral=True
            )
            return

        ticket = DB.execute("""
            SELECT *
            FROM tickets
            WHERE ticket_id = ?
        """, (ticket_id,)).fetchone()

        if not ticket or ticket["status"] == "closed":

            await interaction.response.send_message(
                "This ticket is already closed.",
                ephemeral=True
            )
            return

        updated = await self.close_record(
            ticket_id,
            "Closed by staff",
            interaction.user.display_name
        )

        if not updated:

            await interaction.response.send_message(
                "This ticket has already been closed.",
                ephemeral=True
            )
            return

        await self.finish_closure(
            updated,
            interaction.user.display_name,
            interaction
        )
# ==================================================
# SETUP
# ==================================================

async def setup(bot):
    await bot.add_cog(Tickets(bot))
