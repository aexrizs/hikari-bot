
import re
import sqlite3
from datetime import datetime, timezone

import discord
from discord.ext import commands


# ==================================================
# SETTINGS
# ==================================================

WHITE = discord.Color.from_rgb(255, 255, 255)


# ==================================================
# DATABASE
# ==================================================

DB = sqlite3.connect(
    "hikari_tickets.sqlite3",
    check_same_thread=False
)
DB.row_factory = sqlite3.Row

DB.execute("""
CREATE TABLE IF NOT EXISTS ticket_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL
)
""")

DB.execute("""
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    username TEXT NOT NULL,
    display_name TEXT NOT NULL,
    initial_message TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    thread_id INTEGER NOT NULL DEFAULT 0,
    message_id INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open',
    claimed_by INTEGER,
    claimed_by_name TEXT,
    member_messages INTEGER NOT NULL DEFAULT 1,
    staff_messages INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    closed_at TEXT
)
""")

DB.execute("""
CREATE INDEX IF NOT EXISTS ticket_thread_index
ON tickets(thread_id)
""")

DB.commit()


# ==================================================
# HELPERS
# ==================================================

def clean_username(username):
    name = re.sub(
        r"[^a-zA-Z0-9_-]+",
        "-",
        username.lower()
    )
    name = name.strip("-")
    return (name or "member")[:80]


def ticket_name(status, username):
    return f"{status}-{clean_username(username)}"[:100]


async def message_files(message):
    files = []

    for attachment in message.attachments[:10]:
        try:
            files.append(await attachment.to_file())
        except (discord.HTTPException, discord.Forbidden):
            pass

    return files


def make_message_embed(
    title,
    content,
    author_name,
    avatar_url,
    ticket_id
):
    embed = discord.Embed(
        title=title,
        description=content or "[Attachment or empty message]",
        color=WHITE
    )

    embed.set_author(
        name=author_name,
        icon_url=avatar_url
    )

    embed.set_footer(
        text=f"Ticket #{ticket_id}"
    )

    return embed


# ==================================================
# TICKET EMBED
# ==================================================

def build_ticket_embed(row):

    embed = discord.Embed(
        title=f"Hikari • New DM Ticket #{row['ticket_id']}",
        description=(
            f"**Initial Message:**\n"
            f"{row['initial_message'] or '[Attachment or empty message]'}"
        )[:4096],
        color=WHITE
    )

    embed.add_field(
        name="Username",
        value=f"`{row['username']}`",
        inline=True
    )

    embed.add_field(
        name="Display Name",
        value=row["display_name"][:1024],
        inline=True
    )

    embed.add_field(
        name="User ID",
        value=f"`{row['user_id']}`",
        inline=False
    )

    embed.add_field(
        name="Status",
        value=row["status"].upper(),
        inline=True
    )

    embed.add_field(
        name="Claimed By",
        value=row["claimed_by_name"] or "Nobody",
        inline=True
    )

    embed.add_field(
        name="Message Logs",
        value=(
            f"Member messages: **{row['member_messages']}**\n"
            f"Staff replies: **{row['staff_messages']}**"
        ),
        inline=False
    )

    embed.set_footer(
        text=f"Hikari Ticket System • Ticket #{row['ticket_id']}"
    )

    return embed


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
            label="Claimed" if claimed else "Claim",
            style=discord.ButtonStyle.success,
            custom_id=f"hikari_ticket_claim:{ticket_id}",
            disabled=claimed or closed
        )

        close_button = discord.ui.Button(
            label="Closed" if closed else "Close",
            style=discord.ButtonStyle.danger,
            custom_id=f"hikari_ticket_close:{ticket_id}",
            disabled=closed
        )

        claim_button.callback = self.claim_callback
        close_button.callback = self.close_callback

        self.add_item(claim_button)
        self.add_item(close_button)

    async def claim_callback(self, interaction):
        await self.cog.claim_ticket(
            interaction,
            self.ticket_id
        )

    async def close_callback(self, interaction):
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

    async def cog_load(self):

        # Restore active ticket buttons after restart.
        rows = DB.execute("""
            SELECT ticket_id, message_id, status
            FROM tickets
            WHERE status IN ('open', 'claimed')
        """).fetchall()

        for row in rows:

            view = TicketControls(
                self,
                row["ticket_id"],
                claimed=row["status"] == "claimed"
            )

            if row["message_id"]:
                self.bot.add_view(
                    view,
                    message_id=row["message_id"]
                )

    # ==================================================
    # DATABASE HELPERS
    # ==================================================

    def get_ticket(self, ticket_id):
        return DB.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?",
            (ticket_id,)
        ).fetchone()

    def get_active_ticket(self, guild_id, user_id):
        return DB.execute("""
            SELECT *
            FROM tickets
            WHERE guild_id = ?
            AND user_id = ?
            AND status IN ('open', 'claimed')
            ORDER BY ticket_id DESC
            LIMIT 1
        """, (guild_id, user_id)).fetchone()

    def get_thread_ticket(self, thread_id):
        return DB.execute("""
            SELECT *
            FROM tickets
            WHERE thread_id = ?
            AND status IN ('open', 'claimed')
        """, (thread_id,)).fetchone()

    async def get_thread(self, guild, thread_id):

        thread = guild.get_thread(thread_id)

        if thread is None:
            try:
                thread = await guild.fetch_channel(thread_id)
            except (discord.NotFound, discord.HTTPException):
                return None

        if not isinstance(thread, discord.Thread):
            return None

        return thread

    async def get_staff_channel(self, guild, channel_id):

        channel = guild.get_channel(channel_id)

        if channel is None:
            try:
                channel = await guild.fetch_channel(channel_id)
            except discord.HTTPException:
                return None

        if not isinstance(channel, discord.TextChannel):
            return None

        return channel

    async def can_manage_ticket(self, interaction, row):

        if not interaction.guild:
            return False

        if not isinstance(interaction.user, discord.Member):
            return False

        channel = interaction.guild.get_channel(
            row["channel_id"]
        )

        if channel is None:
            return False

        permissions = channel.permissions_for(
            interaction.user
        )

        return permissions.view_channel

    # ==================================================
    # CLAIM TICKET
    # ==================================================

    async def claim_ticket(self, interaction, ticket_id):

        row = self.get_ticket(ticket_id)

        if not row or row["status"] != "open":
            await interaction.response.send_message(
                "This ticket is already claimed or closed.",
                ephemeral=True
            )
            return

        if not await self.can_manage_ticket(interaction, row):
            await interaction.response.send_message(
                "You do not have access to manage this ticket.",
                ephemeral=True
            )
            return

        staff_name = interaction.user.display_name

        result = DB.execute("""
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

        DB.commit()

        if result.rowcount == 0:
            await interaction.response.send_message(
                "Someone else has already claimed this ticket.",
                ephemeral=True
            )
            return

        row = self.get_ticket(ticket_id)

        thread = await self.get_thread(
            interaction.guild,
            row["thread_id"]
        )

        if thread:
            try:
                await thread.edit(
                    name=ticket_name(
                        "claimed",
                        row["username"]
                    )
                )

                await thread.send(
                    f"**Ticket claimed by {staff_name}.**"
                )

            except discord.HTTPException:
                pass

        view = TicketControls(
            self,
            ticket_id,
            claimed=True
        )

        await interaction.response.edit_message(
            embed=build_ticket_embed(row),
            view=view
        )

    # ==================================================
    # CLOSE TICKET
    # ==================================================

    async def close_ticket(self, interaction, ticket_id):

        row = self.get_ticket(ticket_id)

        if not row or row["status"] == "closed":
            await interaction.response.send_message(
                "This ticket is already closed.",
                ephemeral=True
            )
            return

        if not await self.can_manage_ticket(interaction, row):
            await interaction.response.send_message(
                "You do not have access to close this ticket.",
                ephemeral=True
            )
            return

        DB.execute("""
            UPDATE tickets
            SET status = 'closed',
                closed_at = ?
            WHERE ticket_id = ?
        """, (
            datetime.now(timezone.utc).isoformat(),
            ticket_id
        ))

        DB.commit()

        row = self.get_ticket(ticket_id)

        # Notify the member through DM.
        try:
            user = self.bot.get_user(row["user_id"])

            if user is None:
                user = await self.bot.fetch_user(
                    row["user_id"]
                )

            close_embed = discord.Embed(
                title="Hikari • Ticket Closed",
                description=(
                    f"Your ticket **#{ticket_id}** has been closed.\n\n"
                    f"**Closed by:** {interaction.user.display_name}\n"
                    f"**Member messages:** {row['member_messages']}\n"
                    f"**Staff replies:** {row['staff_messages']}\n"
                    f"**Total messages:** "
                    f"{row['member_messages'] + row['staff_messages']}\n\n"
                    "If you need further assistance, you may open a new ticket."
                ),
                color=WHITE
            )

            await user.send(embed=close_embed)

        except discord.Forbidden:
            pass

        except discord.HTTPException:
            pass

        # Post closing summary in the thread.
        thread = await self.get_thread(
            interaction.guild,
            row["thread_id"]
        )

        if thread:
            summary = discord.Embed(
                title="Hikari • Ticket Closed",
                description=(
                    f"**Closed by:** {interaction.user.display_name}\n\n"
                    f"**Member messages:** {row['member_messages']}\n"
                    f"**Staff replies:** {row['staff_messages']}\n"
                    f"**Total messages:** "
                    f"{row['member_messages'] + row['staff_messages']}"
                ),
                color=WHITE
            )

            try:
                await thread.send(embed=summary)
            except discord.HTTPException:
                pass

        view = TicketControls(
            self,
            ticket_id,
            closed=True
        )

        await interaction.response.edit_message(
            embed=build_ticket_embed(row),
            view=view
        )

        if thread:
            try:
                await thread.edit(
                    archived=True,
                    locked=True
                )
            except discord.HTTPException:
                pass

    # ==================================================
    # CREATE TICKET
    # ==================================================

    async def create_ticket(
        self,
        message,
        guild,
        member,
        channel
    ):

        cursor = DB.execute("""
            INSERT INTO tickets (
                guild_id,
                user_id,
                username,
                display_name,
                initial_message,
                channel_id,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            guild.id,
            member.id,
            member.name,
            member.display_name,
            message.content or "",
            channel.id,
            datetime.now(timezone.utc).isoformat()
        ))

        DB.commit()

        ticket_id = cursor.lastrowid
        row = self.get_ticket(ticket_id)

        view = TicketControls(
            self,
            ticket_id
        )

        embed = build_ticket_embed(row)
        files = await message_files(message)

        try:
            starter = await channel.send(
                embed=embed,
                view=view,
                files=files
            )

            thread = await starter.create_thread(
                name=ticket_name(
                    "open",
                    member.name
                ),
                auto_archive_duration=1440
            )

            DB.execute("""
                UPDATE tickets
                SET message_id = ?,
                    thread_id = ?
                WHERE ticket_id = ?
            """, (
                starter.id,
                thread.id,
                ticket_id
            ))

            DB.commit()

        except discord.HTTPException:

            DB.execute(
                "DELETE FROM tickets WHERE ticket_id = ?",
                (ticket_id,)
            )

            DB.commit()

            try:
                await message.channel.send(
                    "Hikari couldn't create your ticket. "
                    "Please try again later."
                )
            except discord.HTTPException:
                pass

            return

        try:
            await message.channel.send(
                f"Your ticket **#{ticket_id}** has been sent "
                "to our staff team. You can continue messaging "
                "me here."
            )
        except discord.HTTPException:
            pass

    # ==================================================
    # MEMBER DM HANDLER
    # ==================================================

    async def handle_member_dm(self, message):

        configs = DB.execute("""
            SELECT guild_id, channel_id
            FROM ticket_config
        """).fetchall()

        if not configs:
            await message.channel.send(
                "Hikari's ticket system is not configured yet."
            )
            return

        if len(configs) > 1:
            await message.channel.send(
                "Hikari's ticket system is configured for "
                "multiple servers. Please contact staff."
            )
            return

        config = configs[0]

        guild = self.bot.get_guild(
            config["guild_id"]
        )

        if guild is None:
            await message.channel.send(
                "The ticket server is currently unavailable."
            )
            return

        member = guild.get_member(
            message.author.id
        )

        if member is None:
            try:
                member = await guild.fetch_member(
                    message.author.id
                )
            except discord.HTTPException:
                await message.channel.send(
                    "You must be a member of the server "
                    "to open a ticket."
                )
                return

        channel = await self.get_staff_channel(
            guild,
            config["channel_id"]
        )

        if channel is None:
            await message.channel.send(
                "The staff inbox is unavailable. "
                "Please contact staff."
            )
            return

        row = self.get_active_ticket(
            guild.id,
            member.id
        )

        # Forward messages to an existing ticket.
        if row:

            thread = await self.get_thread(
                guild,
                row["thread_id"]
            )

            if thread is None:
                await message.channel.send(
                    "Your existing ticket could not be reached. "
                    "Please contact staff."
                )
                return

            try:
                if thread.archived:
                    await thread.edit(archived=False)

                embed = make_message_embed(
                    "Member Message",
                    message.content,
                    f"{member.display_name} (@{member.name})",
                    member.display_avatar.url,
                    row["ticket_id"]
                )

                files = await message_files(message)

                await thread.send(
                    embed=embed,
                    files=files
                )

                DB.execute("""
                    UPDATE tickets
                    SET member_messages = member_messages + 1
                    WHERE ticket_id = ?
                """, (row["ticket_id"],))

                DB.commit()

            except discord.HTTPException:
                await message.channel.send(
                    "I couldn't forward your message. "
                    "Please try again later."
                )

            return

        # Create a new ticket.
        await self.create_ticket(
            message,
            guild,
            member,
            channel
        )

    # ==================================================
    # STAFF REPLY HANDLER
    # ==================================================

    async def handle_staff_reply(self, message):

        row = self.get_thread_ticket(
            message.channel.id
        )

        if row is None:
            return

        if row["status"] != "claimed":
            try:
                await message.channel.send(
                    "Please claim this ticket before replying "
                    "to the member."
                )
            except discord.HTTPException:
                pass

            return

        try:
            user = self.bot.get_user(
                row["user_id"]
            )

            if user is None:
                user = await self.bot.fetch_user(
                    row["user_id"]
                )

            embed = make_message_embed(
                "Staff Reply",
                message.content,
                f"Reply from {message.author.display_name}",
                message.author.display_avatar.url,
                row["ticket_id"]
            )

            files = await message_files(message)

            await user.send(
                embed=embed,
                files=files
            )

            DB.execute("""
                UPDATE tickets
                SET staff_messages = staff_messages + 1
                WHERE ticket_id = ?
            """, (row["ticket_id"],))

            DB.commit()

        except discord.Forbidden:
            await message.channel.send(
                "I couldn't DM the member. "
                "They may have DMs disabled."
            )

        except discord.HTTPException:
            await message.channel.send(
                "Hikari couldn't forward that reply."
            )

    # ==================================================
    # MESSAGE LISTENER
    # ==================================================

    @commands.Cog.listener()
    async def on_message(self, message):

        if message.author.bot:
            return

        if message.webhook_id:
            return

        # Member sends Hikari a DM.
        if message.guild is None:

            if message.content or message.attachments:
                await self.handle_member_dm(message)

            return

        # Staff replies inside a ticket thread.
        if isinstance(message.channel, discord.Thread):
            await self.handle_staff_reply(message)

    # ==================================================
    # TICKET COMMANDS
    # ==================================================

    @commands.group(
        name="ticket",
        invoke_without_command=True
    )
    async def ticket(self, ctx):

        embed = discord.Embed(
            title="Hikari • Ticket System",
            description=(
                "`ticket set #channel` - Set the staff inbox\n"
                "`ticket disable` - Disable new tickets\n"
                "`ticket status` - View ticket configuration"
            ),
            color=WHITE
        )

        await ctx.send(embed=embed)

    # --------------------------------------------------
    # SET CHANNEL
    # --------------------------------------------------

    @ticket.command(name="set")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_set(
        self,
        ctx,
        channel: discord.TextChannel
    ):

        if channel.guild.id != ctx.guild.id:
            await ctx.send(
                "Please select a channel in this server."
            )
            return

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

        embed = discord.Embed(
            title="Hikari • Ticket Configuration",
            description=(
                f"Staff inbox set to {channel.mention}.\n\n"
                "Make sure this channel is only visible "
                "to staff and Hikari."
            ),
            color=WHITE
        )

        await ctx.send(embed=embed)

    # --------------------------------------------------
    # DISABLE
    # --------------------------------------------------

    @ticket.command(name="disable")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_disable(self, ctx):

        DB.execute(
            "DELETE FROM ticket_config WHERE guild_id = ?",
            (ctx.guild.id,)
        )

        DB.commit()

        await ctx.send(
            "Hikari's ticket system has been disabled "
            "for new tickets."
        )

    # --------------------------------------------------
    # STATUS
    # --------------------------------------------------

    @ticket.command(name="status")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_status(self, ctx):

        config = DB.execute("""
            SELECT channel_id
            FROM ticket_config
            WHERE guild_id = ?
        """, (ctx.guild.id,)).fetchone()

        if config is None:
            await ctx.send(
                "The ticket system is not configured."
            )
            return

        channel = ctx.guild.get_channel(
            config["channel_id"]
        )

        open_count = DB.execute("""
            SELECT COUNT(*)
            FROM tickets
            WHERE guild_id = ?
            AND status IN ('open', 'claimed')
        """, (ctx.guild.id,)).fetchone()[0]

        embed = discord.Embed(
            title="Hikari • Ticket Status",
            color=WHITE
        )

        embed.add_field(
            name="Staff Inbox",
            value=channel.mention if channel else "Unavailable",
            inline=False
        )

        embed.add_field(
            name="Active Tickets",
            value=str(open_count),
            inline=True
        )

        embed.add_field(
            name="System",
            value="Enabled",
            inline=True
        )

        await ctx.send(embed=embed)


# ==================================================
# SETUP
# ==================================================

async def setup(bot):
    await bot.add_cog(Tickets(bot))

