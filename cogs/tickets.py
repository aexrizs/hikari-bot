
import sqlite3
from datetime import datetime, timezone, timedelta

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

columns = [
    row["name"]
    for row in DB.execute("PRAGMA table_info(ticket_config)")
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
# EMBEDS
# ==================================================

WHITE = discord.Color.from_rgb(255, 255, 255)
PHT = timezone(timedelta(hours=8))


def ticket_embed(title, description=None):
    embed = discord.Embed(
        title=title,
        description=description,
        color=WHITE
    )

    embed.set_footer(
        text=f"Hikari Tickets • {datetime.now(PHT).strftime('%B %d, %Y | %I:%M:%S %p')} PHT"
    )

    return embed


def short_text(value, limit=4000):
    return (value or "No text provided.")[:limit]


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
            custom_id=f"hikari_ticket_claim:{ticket_id}",
            disabled=claimed or closed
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
    # RESTORE BUTTONS AFTER RESTART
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

    # ==================================================
    # STAFF PERMISSION CHECK
    # ==================================================

    async def can_manage_ticket(self, interaction):

        if not interaction.guild:
            return False

        if not interaction.message:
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

        if member.guild_permissions.administrator:
            return True

        if member.guild_permissions.manage_messages:
            return True

        config = DB.execute("""
            SELECT ping_role_id
            FROM ticket_config
            WHERE guild_id = ?
        """, (interaction.guild.id,)).fetchone()

        if not config or not config["ping_role_id"]:
            return False

        staff_role_id = config["ping_role_id"]

        return any(
            role.id == staff_role_id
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
            "Ticket Commands",
            "Manage your ticket system."
        )

        embed.add_field(
            name="Configuration",
            value=(
                "`!ticket set #channel`\n"
                "`!ticket pingrole @Role`\n"
                "`!ticket removepingrole`\n"
                "`!ticket disable`\n"
                "`!ticket status`"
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

        await ctx.send(embed=embed)

    # ==================================================
    # CREATE TICKET
    # ==================================================

    async def create_ticket(self, message, guild, config):

        channel = guild.get_channel(config["channel_id"])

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
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 'open', 1, 0, ?)
        """, (
            guild.id,
            message.author.id,
            username,
            display_name,
            initial_message,
            channel.id,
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
            name="Status",
            value="Unclaimed",
            inline=False
        )

        embed.set_footer(
            text=f"Ticket #{ticket_id} • {datetime.now(PHT).strftime('%B %d, %Y | %I:%M:%S %p')} PHT"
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

            # Original member message inside the staff thread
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
                    "Please wait for staff to claim your ticket."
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
    # MESSAGE HANDLER
    # ==================================================

    @commands.Cog.listener()
    async def on_message(self, message):

        if message.author.bot:
            return

        # ==============================================
        # MEMBER DM
        # ==============================================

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

            # Find configured server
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

                if found_guild:
                    config = item
                    guild = found_guild
                    break

            if not config or not guild:
                await message.channel.send(
                    "The ticket system is currently unavailable."
                )
                return

            await self.create_ticket(
                message,
                guild,
                config
            )

            return

        # ==============================================
        # STAFF THREAD REPLY
        # ==============================================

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
                text=f"Ticket #{ticket['ticket_id']} • {datetime.now(PHT).strftime('%B %d, %Y | %I:%M:%S %p')} PHT"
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
    # STAFF ROLE CHECK FOR THREAD REPLIES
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
            f"""
**Member's Original Message:**
{short_text(ticket['initial_message'])}

**Member:** <@{ticket['user_id']}>
**Username:** {ticket['username']}
**User ID:** `{ticket['user_id']}`

**Status:** Claimed
**Claimed By:** {staff_name}
"""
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
                f"This ticket has been claimed by **{staff_name}**."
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

        closer = interaction.user.display_name

        summary = (
            f"**Closed by:** {closer}\n"
            f"**Member messages:** {ticket['member_messages']}\n"
            f"**Staff replies:** {ticket['staff_messages']}"
        )

        DB.execute("""
            UPDATE tickets
            SET status = 'closed',
                closed_at = ?
            WHERE ticket_id = ?
            AND status IN ('open', 'claimed')
        """, (
            datetime.now(timezone.utc).isoformat(),
            ticket_id
        ))

        changed = DB.execute(
            "SELECT changes()"
        ).fetchone()[0]

        DB.commit()

        if not changed:
            await interaction.response.send_message(
                "This ticket has already been closed.",
                ephemeral=True
            )
            return

        await interaction.response.edit_message(
            embed=ticket_embed(
                f"Ticket #{ticket_id} Closed",
                summary
            ),
            view=TicketControls(
                self,
                ticket_id,
                closed=True
            )
        )

        # Notify member
        try:
            user = await self.bot.fetch_user(
                ticket["user_id"]
            )

            await user.send(
                embed=ticket_embed(
                    f"Ticket #{ticket_id} Closed",
                    summary
                )
            )

        except discord.HTTPException:
            pass

        # Send closing summary to thread
        try:
            thread = await interaction.guild.fetch_channel(
                ticket["thread_id"]
            )

            await thread.send(
                embed=ticket_embed(
                    "Ticket Closed",
                    summary
                )
            )

            await thread.edit(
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
