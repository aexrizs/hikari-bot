
import sqlite3
import discord
from datetime import datetime, timezone, timedelta
from discord.ext import commands


# ==================================================
# DATABASES
# ==================================================

DB = sqlite3.connect("hikari_booster.sqlite3")

DB.execute("""
CREATE TABLE IF NOT EXISTS booster_config (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    staff_role_id INTEGER
)
""")

columns = {
    row[1] for row in DB.execute(
        "PRAGMA table_info(booster_config)"
    )
}

if "staff_role_id" not in columns:
    DB.execute(
        "ALTER TABLE booster_config ADD COLUMN staff_role_id INTEGER"
    )

DB.execute("""
CREATE TABLE IF NOT EXISTS verification_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    member_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER,
    status TEXT NOT NULL DEFAULT 'pending',
    staff_id INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at TEXT
)
""")

DB.commit()

ROLE_DB = sqlite3.connect("hikari_custom_roles.sqlite3")


# ==================================================
# TIMEZONE AND EMBED HELPERS
# ==================================================

PHT = timezone(timedelta(hours=8))
WHITE = discord.Color.from_rgb(255, 255, 255)


def current_time():
    return datetime.now(PHT).strftime(
        "%B %d, %Y | %I:%M %p"
    )


def response_embed(description, title=None):
    embed = discord.Embed(
        title=title,
        description=description,
        color=WHITE
    )

    set_yunoria_footer(embed)

    return embed


def set_yunoria_footer(embed, text="Yunoria"):
    embed.set_footer(
        text=f"{text} | {current_time()}"
    )


# ==================================================
# BOOSTER VERIFICATION VIEW
# ==================================================

class VerificationView(discord.ui.View):

    def __init__(self, cog, request_id):
        super().__init__(timeout=None)

        self.cog = cog
        self.request_id = request_id

        approve = discord.ui.Button(
            label="Approve",
            style=discord.ButtonStyle.success,
            custom_id=f"hikari_boost_approve:{request_id}"
        )

        reject = discord.ui.Button(
            label="Reject",
            style=discord.ButtonStyle.danger,
            custom_id=f"hikari_boost_reject:{request_id}"
        )

        approve.callback = self.approve_callback
        reject.callback = self.reject_callback

        self.add_item(approve)
        self.add_item(reject)

    async def approve_callback(self, interaction):
        await self.cog.review_request(
            interaction,
            self.request_id,
            approved=True
        )

    async def reject_callback(self, interaction):
        await self.cog.review_request(
            interaction,
            self.request_id,
            approved=False
        )


# ==================================================
# BOOSTER COG
# ==================================================

class Booster(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    # ==================================================
    # RESTORE PENDING BUTTONS
    # ==================================================

    async def cog_load(self):

        requests = DB.execute("""
            SELECT id, message_id
            FROM verification_requests
            WHERE status = 'pending'
              AND message_id IS NOT NULL
        """).fetchall()

        for request_id, message_id in requests:
            self.bot.add_view(
                VerificationView(self, request_id),
                message_id=message_id
            )

    # ==================================================
    # DATABASE HELPERS
    # ==================================================

    def get_config(self, guild_id):
        return DB.execute("""
            SELECT channel_id, staff_role_id
            FROM booster_config
            WHERE guild_id = ?
        """, (guild_id,)).fetchone()

    def get_log_channel(self, guild_id):
        config = self.get_config(guild_id)
        return config[0] if config else None

    def get_staff_role(self, guild_id):
        config = self.get_config(guild_id)
        return config[1] if config else None

    def get_access_role(self, guild_id):
        result = ROLE_DB.execute("""
            SELECT access_role_id
            FROM role_access
            WHERE guild_id = ? AND role_type = 'br'
        """, (guild_id,)).fetchone()

        return result[0] if result else None

    def get_request(self, request_id):
        return DB.execute("""
            SELECT guild_id, member_id, channel_id,
                   message_id, status, staff_id
            FROM verification_requests
            WHERE id = ?
        """, (request_id,)).fetchone()

    # ==================================================
    # STAFF AUTHORIZATION
    # ==================================================

    def is_authorized_staff(self, member):

        if member.guild_permissions.administrator:
            return True

        if member.guild_permissions.manage_guild:
            return True

        staff_role_id = self.get_staff_role(member.guild.id)

        if not staff_role_id:
            return False

        return any(
            role.id == staff_role_id
            for role in member.roles
        )

    # ==================================================
    # BOOST EVENT LISTENER
    # ==================================================

    @commands.Cog.listener()
    async def on_member_update(self, before, after):

        if (
            before.premium_since is None
            and after.premium_since is not None
        ):
            await self.create_verification_request(after)

        elif (
            before.premium_since is not None
            and after.premium_since is None
        ):
            await self.send_boost_ended(after)

    # ==================================================
    # CREATE VERIFICATION REQUEST
    # ==================================================

    async def create_verification_request(self, member):

        channel_id = self.get_log_channel(member.guild.id)

        if not channel_id:
            return

        channel = member.guild.get_channel(channel_id)

        if not isinstance(channel, discord.TextChannel):
            return

        existing = DB.execute("""
            SELECT id
            FROM verification_requests
            WHERE guild_id = ?
              AND member_id = ?
              AND status = 'pending'
        """, (member.guild.id, member.id)).fetchone()

        if existing:
            return

        cursor = DB.execute("""
            INSERT INTO verification_requests
            (guild_id, member_id, channel_id)
            VALUES (?, ?, ?)
        """, (member.guild.id, member.id, channel.id))

        request_id = cursor.lastrowid
        DB.commit()

        embed = discord.Embed(
            title="BOOSTER VERIFICATION",
            description=(
                f"{member.mention} has started boosting "
                f"**{member.guild.name}**.\n\n"
                "Staff must manually verify whether this member "
                "meets the server's booster requirement."
            ),
            color=WHITE,
            timestamp=discord.utils.utcnow()
        )

        embed.add_field(
            name="Member",
            value=f"{member} (`{member.id}`)",
            inline=False
        )

        embed.add_field(
            name="Verification ID",
            value=f"`#{request_id}`",
            inline=True
        )

        embed.add_field(
            name="Status",
            value="Pending Verification",
            inline=True
        )

        embed.add_field(
            name="Staff Action",
            value=(
                "Approve only after checking the member's "
                "boost eligibility."
            ),
            inline=False
        )

        embed.set_thumbnail(url=member.display_avatar.url)

        set_yunoria_footer(
            embed,
            "Yunoria | Booster Verification"
        )

        view = VerificationView(self, request_id)

        try:
            staff_role_id = self.get_staff_role(member.guild.id)

            staff_ping = (
                f"<@&{staff_role_id}>"
                if staff_role_id
                else None
            )

            message = await channel.send(
                content=staff_ping,
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions(
                    roles=True
                )
            )

            DB.execute("""
                UPDATE verification_requests
                SET message_id = ?
                WHERE id = ?
            """, (message.id, request_id))

            DB.commit()

            self.bot.add_view(
                view,
                message_id=message.id
            )

        except (discord.Forbidden, discord.HTTPException) as error:

            DB.execute("""
                DELETE FROM verification_requests
                WHERE id = ?
            """, (request_id,))

            DB.commit()

            print(
                f"[YUNORIA BOOSTER] Could not create verification request: {error}"
            )

    # ==================================================
    # APPROVE / REJECT
    # ==================================================

    async def review_request(
        self,
        interaction,
        request_id,
        approved
    ):

        if not interaction.guild or not isinstance(
            interaction.user, discord.Member
        ):
            return await interaction.response.send_message(
                embed=response_embed(
                    "This action can only be used inside a server."
                ),
                ephemeral=True
            )

        staff = interaction.user

        if not self.is_authorized_staff(staff):
            return await interaction.response.send_message(
                embed=response_embed(
                    "You are not authorized to review booster requests."
                ),
                ephemeral=True
            )

        request = self.get_request(request_id)

        if not request:
            return await interaction.response.send_message(
                embed=response_embed(
                    "This verification request does not exist."
                ),
                ephemeral=True
            )

        (
            guild_id,
            member_id,
            channel_id,
            message_id,
            status,
            staff_id
        ) = request

        if guild_id != interaction.guild.id:
            return await interaction.response.send_message(
                embed=response_embed(
                    "This request belongs to another server."
                ),
                ephemeral=True
            )

        if status != "pending":
            return await interaction.response.send_message(
                embed=response_embed(
                    f"This request has already been **{status}**."
                ),
                ephemeral=True
            )

        guild = interaction.guild
        member = guild.get_member(member_id)

        if member is None:
            try:
                member = await guild.fetch_member(member_id)

            except discord.NotFound:
                return await interaction.response.send_message(
                    embed=response_embed(
                        "This member is no longer in the server."
                    ),
                    ephemeral=True
                )

            except discord.HTTPException:
                return await interaction.response.send_message(
                    embed=response_embed(
                        "Could not retrieve the member. Try again."
                    ),
                    ephemeral=True
                )

        await interaction.response.defer(ephemeral=True)

        # ==================================================
        # APPROVAL
        # ==================================================

        if approved:

            if member.premium_since is None:
                return await interaction.followup.send(
                    embed=response_embed(
                        "This member is no longer boosting. "
                        "The request cannot be approved."
                    ),
                    ephemeral=True
                )

            access_role_id = self.get_access_role(guild.id)

            if not access_role_id:
                return await interaction.followup.send(
                    embed=response_embed(
                        "No BR access role is configured. "
                        "Set one using `!br requiredrole @Role` first."
                    ),
                    ephemeral=True
                )

            access_role = guild.get_role(access_role_id)

            if access_role is None:
                return await interaction.followup.send(
                    embed=response_embed(
                        "The configured BR access role no longer exists. "
                        "Please configure it again."
                    ),
                    ephemeral=True
                )

            bot_member = guild.me

            if (
                not bot_member
                or not bot_member.guild_permissions.manage_roles
                or access_role >= bot_member.top_role
            ):
                return await interaction.followup.send(
                    embed=response_embed(
                        "Yunoria cannot assign the BR access role. "
                        "Check its Manage Roles permission and role hierarchy."
                    ),
                    ephemeral=True
                )

            try:
                if access_role not in member.roles:
                    await member.add_roles(
                        access_role,
                        reason=f"Booster verified by {staff}"
                    )

            except discord.Forbidden:
                return await interaction.followup.send(
                    embed=response_embed(
                        "Yunoria does not have permission to assign "
                        "the BR access role."
                    ),
                    ephemeral=True
                )

            except discord.HTTPException:
                return await interaction.followup.send(
                    embed=response_embed(
                        "Discord encountered an error assigning the role."
                    ),
                    ephemeral=True
                )

            new_status = "approved"

            result_text = (
                f"{member.mention} has been approved by {staff.mention}.\n"
                f"Access role granted: {access_role.mention}"
            )

            title = "BOOSTER VERIFICATION APPROVED"

        # ==================================================
        # REJECTION
        # ==================================================

        else:

            new_status = "rejected"

            result_text = (
                f"{member.mention}'s booster verification "
                f"was rejected by {staff.mention}.\n"
                "No access role was granted."
            )

            title = "BOOSTER VERIFICATION REJECTED"

        # ==================================================
        # SAVE REVIEW
        # ==================================================

        DB.execute("""
            UPDATE verification_requests
            SET status = ?,
                staff_id = ?,
                reviewed_at = CURRENT_TIMESTAMP
            WHERE id = ?
              AND status = 'pending'
        """, (new_status, staff.id, request_id))

        DB.commit()

        # ==================================================
        # UPDATE ORIGINAL EMBED
        # ==================================================

        embed = discord.Embed(
            title=title,
            description=result_text,
            color=WHITE,
            timestamp=discord.utils.utcnow()
        )

        embed.add_field(
            name="Member",
            value=f"{member} (`{member.id}`)",
            inline=False
        )

        embed.add_field(
            name="Reviewed By",
            value=staff.mention,
            inline=True
        )

        embed.add_field(
            name="Verification ID",
            value=f"`#{request_id}`",
            inline=True
        )

        embed.set_thumbnail(url=member.display_avatar.url)

        set_yunoria_footer(
            embed,
            "Yunoria | Booster Verification"
        )

        try:
            await interaction.message.edit(
                embed=embed,
                view=None
            )
        except discord.HTTPException:
            pass

        await interaction.followup.send(
            embed=response_embed(
                f"Verification #{request_id} marked as **{new_status}**."
            ),
            ephemeral=True
        )

    # ==================================================
    # BOOST ENDED
    # ==================================================

    async def send_boost_ended(self, member):

        channel_id = self.get_log_channel(member.guild.id)

        if not channel_id:
            return

        channel = member.guild.get_channel(channel_id)

        if not isinstance(channel, discord.TextChannel):
            return

        embed = discord.Embed(
            title="SERVER BOOST ENDED",
            description=(
                f"{member.mention} is no longer boosting "
                f"**{member.guild.name}**."
            ),
            color=WHITE,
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

        set_yunoria_footer(
            embed,
            "Yunoria | Booster Tracker"
        )

        try:
            await channel.send(embed=embed)

        except discord.HTTPException as error:
            print(
                f"[YUNORIA BOOSTER] Boost-ended notification failed: {error}"
            )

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
            embed=response_embed(
                "`!boostlog set #channel`\n"
                "`!boostlog staffrole @role`\n"
                "`!boostlog disable`\n"
                "`!boostlog status`\n"
                "`!boostlog test`\n"
                "`!boostlog history [member]`",
                title="YUNORIA | BOOSTER TRACKER"
            )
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
            INSERT INTO booster_config
            (guild_id, channel_id, staff_role_id)
            VALUES (?, ?, NULL)
            ON CONFLICT(guild_id)
            DO UPDATE SET channel_id = excluded.channel_id
        """, (ctx.guild.id, channel.id))

        DB.commit()

        await ctx.send(
            embed=response_embed(
                f"Booster verification notifications will be sent to "
                f"{channel.mention}."
            )
        )

    # ==================================================
    # SET STAFF ROLE
    # ==================================================

    @boostlog.command(name="staffrole")
    @commands.has_guild_permissions(manage_guild=True)
    async def boostlog_staffrole(
        self,
        ctx,
        role: discord.Role
    ):

        DB.execute("""
            UPDATE booster_config
            SET staff_role_id = ?
            WHERE guild_id = ?
        """, (role.id, ctx.guild.id))

        if DB.execute("SELECT changes()").fetchone()[0] == 0:
            return await ctx.send(
                embed=response_embed(
                    "Set the notification channel first using "
                    "`!boostlog set #channel`."
                )
            )

        DB.commit()

        await ctx.send(
            embed=response_embed(
                f"Booster verification staff role set to {role.mention}."
            )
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
            embed=response_embed(
                "Booster tracking notifications have been disabled."
            )
        )

    # ==================================================
    # STATUS
    # ==================================================

    @boostlog.command(name="status")
    @commands.has_guild_permissions(manage_guild=True)
    async def boostlog_status(self, ctx):

        config = self.get_config(ctx.guild.id)

        if not config:
            return await ctx.send(
                embed=response_embed(
                    "Booster tracking is currently disabled."
                )
            )

        channel_id, staff_role_id = config

        channel = ctx.guild.get_channel(channel_id)

        staff_role = (
            ctx.guild.get_role(staff_role_id)
            if staff_role_id else None
        )

        embed = discord.Embed(
            title="BOOSTER TRACKER CONFIGURATION",
            color=WHITE
        )

        embed.add_field(
            name="Notification Channel",
            value=channel.mention if channel else "Missing channel",
            inline=False
        )

        embed.add_field(
            name="Verification Staff",
            value=(
                staff_role.mention
                if staff_role
                else "Manage Server permission"
            ),
            inline=False
        )

        access_role_id = self.get_access_role(ctx.guild.id)

        access_role = (
            ctx.guild.get_role(access_role_id)
            if access_role_id else None
        )

        embed.add_field(
            name="BR Access Role",
            value=(
                access_role.mention
                if access_role
                else "Not configured"
            ),
            inline=False
        )

        set_yunoria_footer(embed)

        await ctx.send(embed=embed)

    # ==================================================
    # TEST NOTIFICATION
    # ==================================================

    @boostlog.command(name="test")
    @commands.has_guild_permissions(manage_guild=True)
    async def boostlog_test(self, ctx):

        channel_id = self.get_log_channel(ctx.guild.id)

        if not channel_id:
            return await ctx.send(
                embed=response_embed(
                    "Set a notification channel first using "
                    "`!boostlog set #channel`."
                )
            )

        channel = ctx.guild.get_channel(channel_id)

        if not isinstance(channel, discord.TextChannel):
            return await ctx.send(
                embed=response_embed(
                    "The configured notification channel no longer exists."
                )
            )

        embed = discord.Embed(
            title="BOOSTER TRACKER TEST",
            description=(
                "Yunoria's booster verification notification system "
                "is working!"
            ),
            color=WHITE,
            timestamp=discord.utils.utcnow()
        )

        set_yunoria_footer(
            embed,
            "Yunoria | Booster Tracker"
        )

        try:
            await channel.send(embed=embed)

            await ctx.send(
                embed=response_embed(
                    "Test notification sent successfully."
                )
            )

        except discord.Forbidden:
            await ctx.send(
                embed=response_embed(
                    "Yunoria cannot send messages in the configured channel."
                )
            )

    # ==================================================
    # VERIFICATION HISTORY
    # ==================================================

    @boostlog.command(name="history")
    @commands.has_guild_permissions(manage_guild=True)
    async def boostlog_history(
        self,
        ctx,
        member: discord.Member = None
    ):

        if member:
            records = DB.execute("""
                SELECT id, member_id, status, staff_id,
                       created_at, reviewed_at
                FROM verification_requests
                WHERE guild_id = ? AND member_id = ?
                ORDER BY id DESC
                LIMIT 10
            """, (ctx.guild.id, member.id)).fetchall()

        else:
            records = DB.execute("""
                SELECT id, member_id, status, staff_id,
                       created_at, reviewed_at
                FROM verification_requests
                WHERE guild_id = ?
                ORDER BY id DESC
                LIMIT 10
            """, (ctx.guild.id,)).fetchall()

        embed = discord.Embed(
            title="BOOSTER VERIFICATION HISTORY",
            color=WHITE
        )

        if not records:
            embed.description = "No verification records found."

        else:
            for record in records:

                (
                    request_id,
                    member_id,
                    status,
                    staff_id,
                    created_at,
                    reviewed_at
                ) = record

                embed.add_field(
                    name=f"Request #{request_id} | {status.upper()}",
                    value=(
                        f"Member: <@{member_id}>\n"
                        f"Reviewed by: "
                        f"{f'<@{staff_id}>' if staff_id else 'Not reviewed'}\n"
                        f"Created: {created_at}\n"
                        f"Reviewed: {reviewed_at or 'Pending'}"
                    ),
                    inline=False
                )

        set_yunoria_footer(
            embed,
            "Yunoria | Booster Verification"
        )

        await ctx.send(embed=embed)

    # ==================================================
    # ERROR HANDLING
    # ==================================================

    async def cog_command_error(self, ctx, error):

        if isinstance(error, commands.MissingPermissions):
            return await ctx.send(
                embed=response_embed(
                    "You need the **Manage Server** permission "
                    "to use this command."
                )
            )

        if isinstance(error, commands.MissingRequiredArgument):
            return await ctx.send(
                embed=response_embed(
                    f"Missing argument: `{error.param.name}`."
                )
            )

        if isinstance(error, commands.BadArgument):
            return await ctx.send(
                embed=response_embed(
                    "Invalid argument. Please check the command format."
                )
            )

        raise error


# ==================================================
# EXTENSION SETUP
# ==================================================

async def setup(bot):
    await bot.add_cog(Booster(bot))

