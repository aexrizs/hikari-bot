
import sqlite3
from datetime import datetime, timezone

import discord
from discord.ext import commands


# ==================================================
# DATABASE
# ==================================================

DB = sqlite3.connect("hikari_tickets.sqlite3")
DB.row_factory = sqlite3.Row

DB.execute("""
CREATE TABLE IF NOT EXISTS ticket_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    ping_role_id INTEGER
)
""")

# Migration for existing databases
columns = [
    row["name"]
    for row in DB.execute("PRAGMA table_info(ticket_config)").fetchall()
]

if "ping_role_id" not in columns:
    DB.execute(
        "ALTER TABLE ticket_config ADD COLUMN ping_role_id INTEGER"
    )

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
    closed_at TEXT
)
""")

DB.commit()


# ==================================================
# EMBED SETTINGS
# ==================================================

WHITE = discord.Color.from_rgb(255, 255, 255)


def ticket_embed(title, description=None):
    embed = discord.Embed(
        title=title,
        description=description,
        color=WHITE
    )
    return embed


def short_text(value, limit=4000):
    if not value:
        return "No text provided."
    return value[:limit]


# ==================================================
# TICKET BUTTONS
# ==================================================

class TicketControls(discord.ui.View):

    def __init__(self, cog, ticket_id, closed=False):
        super().__init__(timeout=None)

        self.cog = cog
        self.ticket_id = ticket_id

        claim_button = discord.ui.Button(
            label="Claim",
            style=discord.ButtonStyle.success,
            custom_id=f"hikari_ticket_claim:{ticket_id}",
            disabled=closed
        )

        close_button = discord.ui.Button(
            label="Close",
            style=discord.ButtonStyle.danger,
            custom_id=f"hikari_ticket_close:{ticket_id}",
            disabled=closed
        )

        claim_button.callback = self.claim
        close_button.callback = self.close

        self.add_item(claim_button)
        self.add_item(close_button)

    async def claim(self, interaction: discord.Interaction):
        await self.cog.claim_ticket(interaction, self.ticket_id)

    async def close(self, interaction: discord.Interaction):
        await self.cog.close_ticket(interaction, self.ticket_id)


# ==================================================
# TICKETS COG
# ==================================================

class Tickets(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        # Restore buttons after bot restarts
        rows = DB.execute("""
            SELECT ticket_id, message_id
            FROM tickets
            WHERE status IN ('open', 'claimed')
        """).fetchall()

        for row in rows:
            if row["message_id"]:
                self.bot.add_view(
                    TicketControls(self, row["ticket_id"]),
                    message_id=row["message_id"]
                )

    # ==================================================
    # PERMISSION CHECK
    # ==================================================

    def can_manage_ticket(self, interaction):
        if not interaction.guild:
            return False

        channel = interaction.channel

        if not isinstance(channel, discord.Thread):
            return False

        parent = channel.parent

        if parent is None:
            return False

        permissions = parent.permissions_for(interaction.user)

        return permissions.view_channel

    # ==================================================
    # COMMAND GROUP
    # ==================================================

    @commands.group(name="ticket", invoke_without_command=True)
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket(self, ctx):
        await ctx.send(
            "Ticket commands:\n"
            "`ticket set #channel`\n"
            "`ticket pingrole @Role`\n"
            "`ticket removepingrole`\n"
            "`ticket disable`\n"
            "`ticket status`"
        )

    # ==================================================
    # SET STAFF INBOX
    # ==================================================

    @ticket.command(name="set")
    @commands.has_guild_permissions(manage_guild=True)
    async def ticket_set(self, ctx, channel: discord.TextChannel):

        DB.execute("""
            INSERT INTO ticket_config (guild_id, channel_id)
            VALUES (?, ?)
            ON CONFLICT(guild_id)
            DO UPDATE SET channel_id = excluded.channel_id
        """, (ctx.guild.id, channel.id))

        DB.commit()

        await ctx.send(
            f"Ticket inbox set to {channel.mention}."
        )

    # ==================================================
    # SET PING ROLE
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
                "Set your staff inbox first using `ticket set #channel`."
            )
            return

        DB.execute("""
            UPDATE ticket_config
            SET ping_role_id = ?
            WHERE guild_id = ?
        """, (role.id, ctx.guild.id))

        DB.commit()

        await ctx.send(
            f"Ticket notification role set to {role.mention}."
        )

    # ==================================================
    # REMOVE PING ROLE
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

        await ctx.send("Ticket notification role removed.")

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

        await ctx.send("New ticket creation has been disabled.")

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

        channel = ctx.guild.get_channel(config["channel_id"])
        role = ctx.guild.get_role(config["ping_role_id"]) if config["ping_role_id"] else None

        embed = ticket_embed("Ticket Configuration")

        embed.add_field(
            name="Staff Inbox",
            value=channel.mention if channel else "Channel not found",
            inline=False
        )

        embed.add_field(
            name="Notification Role",
            value=role.mention if role else "None",
            inline=False
        )

        await ctx.send(embed=embed)

    # ==================================================
    # CREATE TICKET
    # ==================================================

    async def create_ticket(self, message, guild, config):

        channel = guild.get_channel(config["channel_id"])

        if channel is None:
            await message.channel.send(
                "The ticket inbox could not be found. Please contact staff."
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

        cursor = DB.execute("""
            INSERT INTO tickets (
                guild_id,
                user_id,
                username,
                display_name,
                initial_message,
                channel_id,
                thread_id,
                message_id,
                status,
                member_messages,
                staff_messages,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 0, 0, 'open', 1, 0, ?)
        """, (
            guild.id,
            message.author.id,
            username,
            display_name,
            message.content,
            channel.id,
            now
        ))

        ticket_id = cursor.lastrowid
        DB.commit()

        embed = ticket_embed(
            f"New Support Ticket #{ticket_id}",
            short_text(message.content)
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
            name="Status",
            value="Unclaimed",
            inline=True
        )

        embed.set_footer(text=f"Ticket ID: {ticket_id}")

        files = []

        for attachment in message.attachments:
            try:
                files.append(await attachment.to_file())
            except discord.HTTPException:
                pass

        view = TicketControls(self, ticket_id)

        ping_role_id = config["ping_role_id"]

        ping_content = (
            f"<@&{ping_role_id}>"
            if ping_role_id
            else None
        )

        try:
            starter = await channel.send(
                content=ping_content,
                embed=embed,
                view=view,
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

            DB.execute("""
                UPDATE tickets
                SET thread_id = ?, message_id = ?
                WHERE ticket_id = ?
            """, (thread.id, starter.id, ticket_id))

            DB.commit()

            self.bot.add_view(
                TicketControls(self, ticket_id),
                message_id=starter.id
            )

            await message.channel.send(
                f"Your ticket has been created! Ticket ID: **#{ticket_id}**\n"
                "Please wait for a staff member to claim your ticket."
            )

        except (discord.HTTPException, discord.Forbidden):
            DB.execute(
                "DELETE FROM tickets WHERE ticket_id = ?",
                (ticket_id,)
            )
            DB.commit()

            await message.channel.send(
                "I couldn't create your ticket. Please contact staff."
            )

    # ==================================================
    # MEMBER DM HANDLER
    # ==================================================

    @commands.Cog.listener()
    async def on_message(self, message):

        if message.author.bot:
            return

        # ----------------------------------------------
        # MEMBER DM
        # ----------------------------------------------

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

                guild = self.bot.get_guild(existing["guild_id"])

                if guild is None:
                    await message.channel.send(
                        "I couldn't find the server for your ticket."
                    )
                    return

                thread = guild.get_thread(existing["thread_id"])

                if thread is None:
                    try:
                        thread = await guild.fetch_channel(
                            existing["thread_id"]
                        )
                    except discord.HTTPException:
                        await message.channel.send(
                            "Your ticket thread could not be found. "
                            "Please contact staff."
                        )
                        return

                files = []

                for attachment in message.attachments:
                    try:
                        files.append(await attachment.to_file())
                    except discord.HTTPException:
                        pass

                embed = ticket_embed(
                    "Member Message",
                    short_text(message.content)
                )

                embed.add_field(
                    name="Member",
                    value=f"{message.author} (`{message.author.id}`)",
                    inline=False
                )

                try:
                    await thread.send(embed=embed, files=files)

                    DB.execute("""
                        UPDATE tickets
                        SET member_messages = member_messages + 1
                        WHERE ticket_id = ?
                    """, (existing["ticket_id"],))

                    DB.commit()

                except discord.HTTPException:
                    await message.channel.send(
                        "Your message couldn't be delivered to staff."
                    )

                return

            # No active ticket: use the first configured server
            configs = DB.execute("""
                SELECT *
                FROM ticket_config
                ORDER BY guild_id
            """).fetchall()

            config = None
            guild = None

            for item in configs:
                found_guild = self.bot.get_guild(item["guild_id"])

                if found_guild:
                    config = item
                    guild = found_guild
                    break

            if not config or not guild:
                await message.channel.send(
                    "The ticket system is currently unavailable."
                )
                return

            await self.create_ticket(message, guild, config)
            return

        # ----------------------------------------------
        # STAFF THREAD REPLY
        # ----------------------------------------------

        if isinstance(message.channel, discord.Thread):

            ticket = DB.execute("""
                SELECT *
                FROM tickets
                WHERE thread_id = ?
                AND status IN ('open', 'claimed')
            """, (message.channel.id,)).fetchone()

            if not ticket:
                return

            # Claim is required before staff replies are forwarded
            if ticket["status"] != "claimed":
                await message.reply(
                    "Please claim this ticket before replying to the member.",
                    mention_author=False
                )
                return

            member = self.bot.get_user(ticket["user_id"])

            if member is None:
                try:
                    member = await self.bot.fetch_user(ticket["user_id"])
                except discord.HTTPException:
                    await message.reply(
                        "I couldn't find the member's account.",
                        mention_author=False
                    )
                    return

            files = []

            for attachment in message.attachments:
                try:
                    files.append(await attachment.to_file())
                except discord.HTTPException:
                    pass

            embed = ticket_embed(
                f"Reply from {message.author.display_name}",
                short_text(message.content)
            )

            embed.set_footer(
                text=f"Ticket #{ticket['ticket_id']}"
            )

            try:
                await member.send(embed=embed, files=files)

                DB.execute("""
                    UPDATE tickets
                    SET staff_messages = staff_messages + 1
                    WHERE ticket_id = ?
                """, (ticket["ticket_id"],))

                DB.commit()

            except discord.Forbidden:
                await message.reply(
                    "I couldn't DM the member. They may have DMs disabled.",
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

        if not self.can_manage_ticket(interaction):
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
                "This ticket has already been claimed.",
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
        """, (
            interaction.user.id,
            staff_name,
            ticket_id
        ))

        DB.commit()

        try:
            await interaction.channel.edit(
                name=f"claimed-{ticket['username']}"[:100]
            )
        except discord.HTTPException:
            pass

        embed = ticket_embed(
            f"Ticket #{ticket_id}",
            f"**Claimed by:** {staff_name}\n"
            "Staff replies can now be sent to the member."
        )

        await interaction.response.edit_message(
            embed=embed,
            view=TicketControls(self, ticket_id)
        )

        try:
            member = self.bot.get_user(ticket["user_id"])

            if member is None:
                member = await self.bot.fetch_user(ticket["user_id"])

            await member.send(
                embed=ticket_embed(
                    "Your ticket has been claimed",
                    f"Your ticket has been claimed by **{staff_name}**.\n"
                    "A staff member will respond to you shortly."
                )
            )

        except discord.HTTPException:
            pass

        await interaction.channel.send(
            f"This ticket has been claimed by **{staff_name}**."
        )

    # ==================================================
    # CLOSE TICKET
    # ==================================================

    async def close_ticket(self, interaction, ticket_id):

        if not self.can_manage_ticket(interaction):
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

        closer = interaction.user.display_name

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

        summary = (
            f"**Closed by:** {closer}\n"
            f"**Member messages:** {ticket['member_messages']}\n"
            f"**Staff replies:** {ticket['staff_messages']}"
        )

        # Notify member
        try:
            member = self.bot.get_user(ticket["user_id"])

            if member is None:
                member = await self.bot.fetch_user(ticket["user_id"])

            await member.send(
                embed=ticket_embed(
                    f"Ticket #{ticket_id} Closed",
                    summary
                )
            )

        except discord.HTTPException:
            pass

        # Update original ticket message
        embed = ticket_embed(
            f"Ticket #{ticket_id} Closed",
            summary
        )

        await interaction.response.edit_message(
            embed=embed,
            view=TicketControls(self, ticket_id, closed=True)
        )

        # Closing summary inside thread
        await interaction.channel.send(
            embed=ticket_embed(
                "Ticket Closed",
                summary
            )
        )

        # Lock and archive thread
        try:
            await interaction.channel.edit(
                locked=True,
                archived=True
            )
        except discord.HTTPException:
            pass


# ==================================================
# SETUP
# ==================================================

async def setup(bot):
    await bot.add_cog(Tickets(bot))

