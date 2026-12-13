
import sqlite3
import re
import math

import discord
from discord.ext import commands


# ==================================================
# DATABASE
# ==================================================

DB = sqlite3.connect("hikari_custom_roles.sqlite3")
DB.execute("PRAGMA foreign_keys = ON")

DB.execute("""
CREATE TABLE IF NOT EXISTS role_registry (
    guild_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    role_id INTEGER NOT NULL,
    role_type TEXT NOT NULL,
    PRIMARY KEY (guild_id, owner_id, role_type),
    UNIQUE (guild_id, role_id)
)
""")

DB.execute("""
CREATE TABLE IF NOT EXISTS role_access (
    guild_id INTEGER NOT NULL,
    role_type TEXT NOT NULL,
    access_role_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, role_type)
)
""")

DB.execute("""
CREATE TABLE IF NOT EXISTS role_shares (
    guild_id INTEGER NOT NULL,
    role_id INTEGER NOT NULL,
    member_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, role_id, member_id)
)
""")

# --------------------------------------------------
# DATABASE MIGRATIONS
# --------------------------------------------------

tables = {
    row[0]
    for row in DB.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )
}

if "custom_roles" in tables:
    DB.execute("""
        INSERT OR IGNORE INTO role_registry
        (guild_id, owner_id, role_id, role_type)
        SELECT guild_id, owner_id, role_id, 'cr'
        FROM custom_roles
    """)

if "custom_role_access" in tables:
    DB.execute("""
        INSERT OR IGNORE INTO role_access
        (guild_id, role_type, access_role_id)
        SELECT guild_id, 'cr', access_role_id
        FROM custom_role_access
    """)

if "custom_role_shares" in tables:
    DB.execute("""
        INSERT OR IGNORE INTO role_shares
        (guild_id, role_id, member_id)
        SELECT guild_id, role_id, member_id
        FROM custom_role_shares
    """)

DB.commit()


# ==================================================
# CUSTOM ROLES COG
# ==================================================

class CustomRoles(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    # ==================================================
    # DATABASE HELPERS
    # ==================================================

    def get_access_role(self, guild_id, role_type):
        result = DB.execute("""
            SELECT access_role_id
            FROM role_access
            WHERE guild_id = ? AND role_type = ?
        """, (guild_id, role_type)).fetchone()

        return result[0] if result else None

    def get_owned_role(self, guild_id, owner_id, role_type):
        result = DB.execute("""
            SELECT role_id
            FROM role_registry
            WHERE guild_id = ?
            AND owner_id = ?
            AND role_type = ?
        """, (guild_id, owner_id, role_type)).fetchone()

        return result[0] if result else None

    def get_role_owner(self, guild_id, role_id):
        result = DB.execute("""
            SELECT owner_id
            FROM role_registry
            WHERE guild_id = ? AND role_id = ?
        """, (guild_id, role_id)).fetchone()

        return result[0] if result else None

    def cleanup_role(self, guild_id, role_id):
        DB.execute("""
            DELETE FROM role_registry
            WHERE guild_id = ? AND role_id = ?
        """, (guild_id, role_id))

        DB.execute("""
            DELETE FROM role_shares
            WHERE guild_id = ? AND role_id = ?
        """, (guild_id, role_id))

        DB.commit()

    async def get_member_role(self, guild, owner_id, role_type):
        role_id = self.get_owned_role(
            guild.id, owner_id, role_type
        )

        if not role_id:
            return None

        role = guild.get_role(role_id)

        if role is None:
            self.cleanup_role(guild.id, role_id)

        return role

    # ==================================================
    # PERMISSION HELPERS
    # ==================================================

    def bot_can_manage(self, guild, role):
        me = guild.me

        return (
            me is not None
            and me.guild_permissions.manage_roles
            and role < me.top_role
        )

    async def is_exempt(self, member):
        if member.id == member.guild.owner_id:
            return True

        if member.guild_permissions.administrator:
            return True

        return await self.bot.is_owner(member)

    async def can_create(self, ctx, role_type):
        member = ctx.author

        # Everyone can only own one role per category.
        existing_same = self.get_owned_role(
            ctx.guild.id, member.id, role_type
        )

        if existing_same:
            return False, (
                f"You already own a {role_type.upper()} role."
            )

        # Administrators, server owner and bot owner
        # can own one BR and one CR.
        if await self.is_exempt(member):
            return True, None

        access_id = self.get_access_role(
            ctx.guild.id, role_type
        )

        access_role = (
            ctx.guild.get_role(access_id)
            if access_id else None
        )

        if not access_role or access_role not in member.roles:
            return False, (
                "You don't have the required access role."
            )

        # Regular members can only own one role total.
        existing = DB.execute("""
            SELECT role_id
            FROM role_registry
            WHERE guild_id = ? AND owner_id = ?
        """, (ctx.guild.id, member.id)).fetchone()

        if existing:
            return False, (
                "You already own a role in the BR/CR system. "
                "Regular members can only own one role total."
            )

        return True, None

    async def prepare_role(self, ctx, role_type):
        role = await self.get_member_role(
            ctx.guild, ctx.author.id, role_type
        )

        if not role:
            await ctx.send(
                "You don't own a role in this category."
            )
            return None

        if not self.bot_can_manage(ctx.guild, role):
            await ctx.send(
                "Hikari cannot manage this role. "
                "Check the bot's Manage Roles permission "
                "and role hierarchy."
            )
            return None

        return role

    async def check_manage_permission(self, ctx):
        if not ctx.guild.me.guild_permissions.manage_roles:
            await ctx.send(
                "Hikari needs the Manage Roles permission."
            )
            return False

        return True

    # ==================================================
    # ROLE CREATION
    # ==================================================

    async def create_owned_role(self, ctx, name, role_type):
        name = name.strip()

        if not name:
            return await ctx.send(
                "Please provide a valid role name."
            )

        name = name[:100]

        allowed, error = await self.can_create(
            ctx, role_type
        )

        if not allowed:
            return await ctx.send(error)

        if not await self.check_manage_permission(ctx):
            return

        role = None

        try:
            role = await ctx.guild.create_role(
                name=name,
                colour=discord.Colour.default(),
                permissions=discord.Permissions.none(),
                reason=(
                    f"{role_type.upper()} role created "
                    f"by {ctx.author}"
                )
            )

            await ctx.author.add_roles(
                role,
                reason="Role ownership"
            )

            DB.execute("""
                INSERT INTO role_registry
                (guild_id, owner_id, role_id, role_type)
                VALUES (?, ?, ?, ?)
            """, (
                ctx.guild.id,
                ctx.author.id,
                role.id,
                role_type
            ))

            DB.commit()

        except sqlite3.IntegrityError:
            DB.rollback()

            if role:
                await role.delete(
                    reason="Database ownership conflict"
                )

            return await ctx.send(
                "Your role could not be registered. "
                "Please try again."
            )

        except discord.Forbidden:
            DB.rollback()

            if role:
                await role.delete(
                    reason="Role assignment failed"
                )

            return await ctx.send(
                "Hikari cannot create or assign the role. "
                "Check its permissions and role hierarchy."
            )

        except discord.HTTPException:
            DB.rollback()

            if role:
                try:
                    await role.delete(
                        reason="Role creation operation failed"
                    )
                except discord.HTTPException:
                    pass

            return await ctx.send(
                "Discord encountered an error while creating "
                "your role. Please try again."
            )

        await ctx.send(
            f"Your **{role_type.upper()}** role "
            f"{role.mention} has been created!"
        )

    # ==================================================
    # COMMON ROLE EDITING
    # ==================================================

    async def rename_owned_role(self, ctx, role_type, name):
        name = name.strip()

        if not name:
            return await ctx.send(
                "Please provide a valid role name."
            )

        role = await self.prepare_role(ctx, role_type)

        if not role:
            return

        try:
            await role.edit(
                name=name[:100],
                reason=f"Renamed by {ctx.author}"
            )

            await ctx.send(
                f"Your role has been renamed to **{name[:100]}**."
            )

        except discord.Forbidden:
            await ctx.send(
                "Hikari cannot rename this role."
            )

        except discord.HTTPException:
            await ctx.send(
                "Discord encountered an error while renaming the role."
            )

    async def change_owned_icon(self, ctx, role_type, emoji):
        role = await self.prepare_role(ctx, role_type)

        if not role:
            return

        try:
            await role.edit(
                display_icon=emoji,
                reason=f"Icon changed by {ctx.author}"
            )

            await ctx.send(
                f"Your {role_type.upper()} role icon has been updated."
            )

        except discord.Forbidden:
            await ctx.send(
                "Hikari cannot change this role icon."
            )

        except (discord.HTTPException, TypeError, ValueError):
            await ctx.send(
                "The icon could not be applied. "
                "Check whether your server supports role icons "
                "and whether the emoji is valid."
            )

    async def change_owned_color(self, ctx, role_type, *colors):
        role = await self.prepare_role(ctx, role_type)

        if not role:
            return

        if len(colors) != 1:
            return await ctx.send(
                "Discord native roles support one solid color, "
                "not two-color gradients. Provide one HEX color."
            )

        hex_color = colors[0].lstrip("#")

        if not re.fullmatch(r"[0-9A-Fa-f]{6}", hex_color):
            return await ctx.send(
                "Invalid HEX color. Example: `#5865F2`"
            )

        try:
            await role.edit(
                colour=discord.Colour(
                    int(hex_color, 16)
                ),
                reason=f"Color changed by {ctx.author}"
            )

            await ctx.send(
                f"{role_type.upper()} role color updated to "
                f"`#{hex_color.upper()}`."
            )

        except discord.Forbidden:
            await ctx.send(
                "Hikari cannot change this role's color."
            )

        except discord.HTTPException:
            await ctx.send(
                "Discord encountered an error while changing the color."
            )

    async def delete_owned_role(self, ctx, role_type):
        role = await self.prepare_role(ctx, role_type)

        if not role:
            return

        role_id = role.id

        try:
            await role.delete(
                reason=f"Deleted by {ctx.author}"
            )

        except discord.Forbidden:
            return await ctx.send(
                "Hikari cannot delete this role."
            )

        except discord.HTTPException:
            return await ctx.send(
                "Discord encountered an error while deleting the role."
            )

        self.cleanup_role(ctx.guild.id, role_id)

        await ctx.send(
            f"Your {role_type.upper()} role has been deleted."
        )

    # ==================================================
    # BOOSTER ROLE GROUP
    # ==================================================

    @commands.group(name="br", invoke_without_command=True)
    @commands.guild_only()
    async def br(self, ctx):
        await ctx.send(
            "Use `!br role` to view Booster Role commands."
        )

    @br.group(name="role", invoke_without_command=True)
    async def br_role(self, ctx):
        await ctx.send(
            "**BOOSTER ROLE COMMANDS**\n"
            "`!br role create <name>`\n"
            "`!br role rename <name>`\n"
            "`!br role icon <emoji>`\n"
            "`!br role color <hex>`\n"
            "`!br role share @members`\n"
            "`!br role unshare @members`\n"
            "`!br role delete`\n"
            "`!br role list [page]`\n"
            "`!br role members [page]`"
        )

    @br_role.command(name="create")
    async def br_create(self, ctx, *, name: str):
        await self.create_owned_role(ctx, name, "br")

    @br_role.command(name="rename")
    async def br_rename(self, ctx, *, name: str):
        await self.rename_owned_role(ctx, "br", name)

    @br_role.command(name="icon")
    async def br_icon(self, ctx, emoji: str):
        await self.change_owned_icon(ctx, "br", emoji)

    @br_role.command(name="color")
    async def br_color(self, ctx, *colors: str):
        await self.change_owned_color(ctx, "br", *colors)

    @br_role.command(name="delete")
    async def br_delete(self, ctx):
        await self.delete_owned_role(ctx, "br")

    # ==================================================
    # BOOSTER ROLE SHARING
    # ==================================================

    async def resolve_targets(self, ctx, members):
        targets = list(members)

        reference = getattr(ctx.message, "reference", None)

        if not targets and reference:
            try:
                message = await ctx.channel.fetch_message(
                    reference.message_id
                )

                member = ctx.guild.get_member(
                    message.author.id
                )

                if member and not member.bot:
                    targets.append(member)

            except (discord.NotFound, discord.Forbidden):
                pass

        unique = {}

        for member in targets:
            if member.id != ctx.author.id and not member.bot:
                unique[member.id] = member

        return list(unique.values())

    @br_role.command(name="share")
    async def br_share(
        self,
        ctx,
        members: commands.Greedy[discord.Member]
    ):
        targets = await self.resolve_targets(ctx, members)

        if not targets:
            return await ctx.send(
                "Mention members or reply to a member's message."
            )

        role = await self.prepare_role(ctx, "br")

        if not role:
            return

        shared = []
        failed = []

        for member in targets:
            if role in member.roles:
                shared.append(member.mention + " (already has role)")
                continue

            try:
                await member.add_roles(
                    role,
                    reason=f"Shared by {ctx.author}"
                )

                DB.execute("""
                    INSERT OR IGNORE INTO role_shares
                    (guild_id, role_id, member_id)
                    VALUES (?, ?, ?)
                """, (
                    ctx.guild.id,
                    role.id,
                    member.id
                ))

                DB.commit()
                shared.append(member.mention)

            except (discord.Forbidden, discord.HTTPException):
                failed.append(member.mention)

        message = []

        if shared:
            message.append(
                "**Shared with:** " + ", ".join(shared)
            )

        if failed:
            message.append(
                "**Failed:** " + ", ".join(failed)
            )

        await ctx.send(
            "\n".join(message) or "No changes made."
        )

    @br_role.command(name="unshare")
    async def br_unshare(
        self,
        ctx,
        members: commands.Greedy[discord.Member]
    ):
        targets = await self.resolve_targets(ctx, members)

        if not targets:
            return await ctx.send(
                "Mention members or reply to a member's message."
            )

        role = await self.prepare_role(ctx, "br")

        if not role:
            return

        removed = []
        failed = []

        for member in targets:
            if role not in member.roles:
                DB.execute("""
                    DELETE FROM role_shares
                    WHERE guild_id = ?
                    AND role_id = ?
                    AND member_id = ?
                """, (
                    ctx.guild.id,
                    role.id,
                    member.id
                ))
                DB.commit()

                removed.append(member.mention + " (did not have role)")
                continue

            try:
                await member.remove_roles(
                    role,
                    reason=f"Unshared by {ctx.author}"
                )

                DB.execute("""
                    DELETE FROM role_shares
                    WHERE guild_id = ?
                    AND role_id = ?
                    AND member_id = ?
                """, (
                    ctx.guild.id,
                    role.id,
                    member.id
                ))

                DB.commit()
                removed.append(member.mention)

            except (discord.Forbidden, discord.HTTPException):
                failed.append(member.mention)

        message = []

        if removed:
            message.append(
                "**Access removed from:** " + ", ".join(removed)
            )

        if failed:
            message.append(
                "**Failed:** " + ", ".join(failed)
            )

        await ctx.send(
            "\n".join(message) or "No changes made."
        )

    # ==================================================
    # CUSTOM ROLE GROUP
    # ==================================================

    @commands.group(name="cr", invoke_without_command=True)
    @commands.guild_only()
    async def cr(self, ctx):
        await ctx.send(
            "Use `!cr role` to view Custom Role commands."
        )

    @cr.group(name="role", invoke_without_command=True)
    async def cr_role(self, ctx):
        await ctx.send(
            "**CUSTOM ROLE COMMANDS**\n"
            "`!cr role create <name>`\n"
            "`!cr role rename <name>`\n"
            "`!cr role icon <emoji>`\n"
            "`!cr role color <hex>`\n"
            "`!cr role delete`\n"
            "`!cr role list [page]`\n"
            "`!cr role members [page]`"
        )

    @cr_role.command(name="create")
    async def cr_create(self, ctx, *, name: str):
        await self.create_owned_role(ctx, name, "cr")

    @cr_role.command(name="rename")
    async def cr_rename(self, ctx, *, name: str):
        await self.rename_owned_role(ctx, "cr", name)

    @cr_role.command(name="icon")
    async def cr_icon(self, ctx, emoji: str):
        await self.change_owned_icon(ctx, "cr", emoji)

    @cr_role.command(name="color")
    async def cr_color(self, ctx, *colors: str):
        await self.change_owned_color(ctx, "cr", *colors)

    @cr_role.command(name="delete")
    async def cr_delete(self, ctx):
        await self.delete_owned_role(ctx, "cr")

    # ==================================================
    # ROLE DIRECTORIES
    # ==================================================

    async def send_role_list(self, ctx, role_type, page=1):
        records = DB.execute("""
            SELECT owner_id, role_id
            FROM role_registry
            WHERE guild_id = ? AND role_type = ?
            ORDER BY role_id
        """, (
            ctx.guild.id,
            role_type
        )).fetchall()

        valid = []

        for owner_id, role_id in records:
            role = ctx.guild.get_role(role_id)

            if role:
                valid.append((owner_id, role))
            else:
                self.cleanup_role(ctx.guild.id, role_id)

        per_page = 10
        total = len(valid)
        pages = max(1, math.ceil(total / per_page))

        if page < 1 or page > pages:
            return await ctx.send(
                f"Invalid page. Available pages: 1-{pages}."
            )

        selected = valid[
            (page - 1) * per_page:page * per_page
        ]

        title = (
            "BOOSTER ROLE DIRECTORY"
            if role_type == "br"
            else "CUSTOM ROLE DIRECTORY"
        )

        embed = discord.Embed(
            title=f"HIKARI | {title}",
            description=f"Registered {role_type.upper()} roles.",
            color=discord.Color.blurple()
        )

        if not selected:
            embed.description = (
                "There are currently no registered roles."
            )

        for owner_id, role in selected:
            embed.add_field(
                name=role.name,
                value=(
                    f"Role: {role.mention}\n"
                    f"Created by: <@{owner_id}>\n"
                    f"Color: `#{role.colour.value:06X}`"
                ),
                inline=False
            )

        embed.set_footer(
            text=f"Total roles: {total} | Page {page}/{pages}"
        )

        await ctx.send(embed=embed)

    @br_role.command(name="list")
    async def br_list(self, ctx, page: int = 1):
        await self.send_role_list(ctx, "br", page)

    @cr_role.command(name="list")
    async def cr_list(self, ctx, page: int = 1):
        await self.send_role_list(ctx, "cr", page)

    # ==================================================
    # OWNER MEMBER DIRECTORY
    # ==================================================

    async def send_role_members(self, ctx, role_type, page=1):
        role = await self.get_member_role(
            ctx.guild,
            ctx.author.id,
            role_type
        )

        if not role:
            return await ctx.send(
                "You don't own a role in this category."
            )

        if not self.bot_can_manage(ctx.guild, role):
            return await ctx.send(
                "Hikari cannot access this role due to role hierarchy."
            )

        members = sorted(
            role.members,
            key=lambda member: member.display_name.lower()
        )

        per_page = 10
        total = len(members)
        pages = max(1, math.ceil(total / per_page))

        if page < 1 or page > pages:
            return await ctx.send(
                f"Invalid page. Available pages: 1-{pages}."
            )

        selected = members[
            (page - 1) * per_page:page * per_page
        ]

        title = (
            "BOOSTER ROLE MEMBERS"
            if role_type == "br"
            else "CUSTOM ROLE MEMBERS"
        )

        embed = discord.Embed(
            title=f"HIKARI | {title}",
            description=(
                f"Role: {role.mention}\n"
                f"Owner: {ctx.author.mention}\n"
                f"Total members: **{total}**"
            ),
            color=role.colour
        )

        if selected:
            entries = []

            for index, member in enumerate(
                selected,
                start=(page - 1) * per_page + 1
            ):
                entries.append(
                    f"**{index}.** {member.display_name} "
                    f"({member.mention})"
                )

            embed.add_field(
                name="Members",
                value="\n".join(entries),
                inline=False
            )
        else:
            embed.add_field(
                name="Members",
                value="No members currently have this role.",
                inline=False
            )

        embed.set_footer(
            text=f"Page {page}/{pages}"
        )

        # Send the member directory privately to its owner.
        try:
            await ctx.author.send(embed=embed)

            await ctx.send(
                "Your member directory has been sent to your DMs."
            )

        except discord.Forbidden:
            await ctx.send(
                "I couldn't DM you. Please enable direct messages "
                "from server members and try again."
            )

    @br_role.command(name="members")
    async def br_members(self, ctx, page: int = 1):
        await self.send_role_members(ctx, "br", page)

    @cr_role.command(name="members")
    async def cr_members(self, ctx, page: int = 1):
        await self.send_role_members(ctx, "cr", page)

    # ==================================================
    # ACCESS CONFIGURATION
    # ==================================================

    async def set_required_role(self, ctx, role_type, role):
        if not await self.is_exempt(ctx.author):
            return await ctx.send(
                "Only the server owner and administrators "
                "can configure role requirements."
            )

        if role.is_default():
            return await ctx.send(
                "You cannot use @everyone as the required access role."
            )

        DB.execute("""
            INSERT INTO role_access
            (guild_id, role_type, access_role_id)
            VALUES (?, ?, ?)
            ON CONFLICT(guild_id, role_type)
            DO UPDATE SET access_role_id = excluded.access_role_id
        """, (
            ctx.guild.id,
            role_type,
            role.id
        ))

        DB.commit()

        await ctx.send(
            f"Required {role_type.upper()} access role "
            f"set to {role.mention}."
        )

    async def remove_required_role(self, ctx, role_type):
        if not await self.is_exempt(ctx.author):
            return await ctx.send(
                "Only the server owner and administrators "
                "can configure role requirements."
            )

        DB.execute("""
            DELETE FROM role_access
            WHERE guild_id = ? AND role_type = ?
        """, (
            ctx.guild.id,
            role_type
        ))

        DB.commit()

        await ctx.send(
            f"The {role_type.upper()} access requirement "
            f"has been removed."
        )

    @br.command(name="requiredrole")
    async def br_requiredrole(
        self,
        ctx,
        role: discord.Role
    ):
        await self.set_required_role(ctx, "br", role)

    @br.command(name="removerequiredrole")
    async def br_removerequiredrole(self, ctx):
        await self.remove_required_role(ctx, "br")

    @cr.command(name="requiredrole")
    async def cr_requiredrole(
        self,
        ctx,
        role: discord.Role
    ):
        await self.set_required_role(ctx, "cr", role)

    @cr.command(name="removerequiredrole")
    async def cr_removerequiredrole(self, ctx):
        await self.remove_required_role(ctx, "cr")

    # ==================================================
    # ERROR HANDLING
    # ==================================================

    async def cog_command_error(self, ctx, error):
        if isinstance(error, commands.MissingRequiredArgument):
            return await ctx.send(
                f"Missing argument: `{error.param.name}`."
            )

        if isinstance(error, commands.BadArgument):
            return await ctx.send(
                "Invalid argument. Please check the command format."
            )

        if isinstance(error, commands.MissingPermissions):
            return await ctx.send(
                "You don't have permission to use this command."
            )

        if isinstance(error, commands.NoPrivateMessage):
            return await ctx.send(
                "This command can only be used inside a server."
            )

        if isinstance(error, commands.CommandOnCooldown):
            return await ctx.send(
                "Please wait before using this command again."
            )

        if isinstance(error, commands.CommandInvokeError):
            original = error.original

            if isinstance(original, discord.Forbidden):
                return await ctx.send(
                    "Hikari lacks the required Discord permissions."
                )

            if isinstance(original, discord.HTTPException):
                return await ctx.send(
                    "Discord encountered an error. Please try again."
                )

            raise error

        raise error


# ==================================================
# EXTENSION SETUP
# ==================================================

async def setup(bot):
    await bot.add_cog(CustomRoles(bot))

