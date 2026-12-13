
import sqlite3
import re
import math
import inspect

import discord
from discord.ext import commands


# ==================================================
# DATABASE
# ==================================================

DB = sqlite3.connect("hikari_custom_roles.sqlite3")
DB.row_factory = sqlite3.Row
DB.execute("PRAGMA foreign_keys = ON")

DB.execute("""
CREATE TABLE IF NOT EXISTS role_registry (
    guild_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    role_id INTEGER NOT NULL,
    role_type TEXT NOT NULL,
    is_linked INTEGER NOT NULL DEFAULT 0,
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

DB.execute("""
CREATE TABLE IF NOT EXISTS role_settings (
    guild_id INTEGER PRIMARY KEY,
    base_role_id INTEGER
)
""")

# Migrations

columns = {
    row["name"]
    for row in DB.execute("PRAGMA table_info(role_registry)")
}

if "is_linked" not in columns:
    DB.execute("""
        ALTER TABLE role_registry
        ADD COLUMN is_linked INTEGER NOT NULL DEFAULT 0
    """)

tables = {
    row[0] for row in DB.execute(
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
    # EMBEDS
    # ==================================================

    EMBED_COLOR = discord.Color(0xFFFFFF)

    async def response(self, destination, description, title=None):
        embed = discord.Embed(
            title=title,
            description=str(description),
            color=self.EMBED_COLOR
        )

        embed.set_footer(text="Yunoria")
        await destination.send(embed=embed)

    async def success(self, ctx, description):
        await self.response(ctx, description, "SUCCESS")

    async def error(self, ctx, description):
        await self.response(ctx, description, "ERROR")

    async def information(self, ctx, description, title="INFORMATION"):
        await self.response(ctx, description, title)

    # ==================================================
    # DATABASE HELPERS
    # ==================================================

    def get_owned_record(self, guild_id, owner_id, role_type):
        return DB.execute("""
            SELECT role_id, is_linked
            FROM role_registry
            WHERE guild_id = ?
            AND owner_id = ?
            AND role_type = ?
        """, (guild_id, owner_id, role_type)).fetchone()

    def get_owned_role(self, guild_id, owner_id, role_type):
        record = self.get_owned_record(
            guild_id, owner_id, role_type
        )

        return record["role_id"] if record else None

    def is_linked_role(self, guild_id, owner_id, role_type):
        record = self.get_owned_record(
            guild_id, owner_id, role_type
        )

        return bool(record["is_linked"]) if record else False

    def get_access_role(self, guild_id, role_type):
        result = DB.execute("""
            SELECT access_role_id
            FROM role_access
            WHERE guild_id = ?
            AND role_type = ?
        """, (guild_id, role_type)).fetchone()

        return result[0] if result else None

    def get_base_role_id(self, guild_id):
        result = DB.execute("""
            SELECT base_role_id
            FROM role_settings
            WHERE guild_id = ?
        """, (guild_id,)).fetchone()

        return result[0] if result else None

    def get_base_role(self, guild):
        role_id = self.get_base_role_id(guild.id)

        return guild.get_role(role_id) if role_id else None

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
    # PERMISSIONS
    # ==================================================

    def bot_can_manage(self, guild, role):
        me = guild.me

        return (
            me is not None
            and me.guild_permissions.manage_roles
            and role < me.top_role
            and not role.is_default()
            and not role.managed
        )

    async def is_exempt(self, member):
        if member.id == member.guild.owner_id:
            return True

        if member.guild_permissions.administrator:
            return True

        return await self.bot.is_owner(member)

    async def can_create(self, ctx, role_type):
        member = ctx.author

        if self.get_owned_role(
            ctx.guild.id, member.id, role_type
        ):
            return False, (
                f"You already own a {role_type.upper()} role."
            )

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

        existing = DB.execute("""
            SELECT role_id
            FROM role_registry
            WHERE guild_id = ?
            AND owner_id = ?
        """, (ctx.guild.id, member.id)).fetchone()

        if existing:
            return False, (
                "You already own a role in the BR/CR system. "
                "Regular members can only own one role total."
            )

        return True, None

    async def check_bot_permissions(self, ctx):
        if not ctx.guild.me.guild_permissions.manage_roles:
            await self.error(
                ctx,
                "Yunoria needs the **Manage Roles** permission."
            )
            return False

        return True

    async def prepare_role(self, ctx, role_type):
        role = await self.get_member_role(
            ctx.guild, ctx.author.id, role_type
        )

        if not role:
            await self.error(
                ctx,
                "You don't own a role in this category."
            )
            return None

        if not self.bot_can_manage(ctx.guild, role):
            await self.error(
                ctx,
                "Yunoria cannot manage this role. "
                "Check the bot's role hierarchy."
            )
            return None

        return role

    # ==================================================
    # BR ALPHABETICAL ORDER
    # ==================================================

    async def organize_booster_roles(self, guild):
        base_role = self.get_base_role(guild)

        if not base_role:
            return False, (
                "No Base Role has been configured. "
                "Use `!br baserole @role` first."
            )

        me = guild.me

        if not me or not me.guild_permissions.manage_roles:
            return False, "Yunoria needs Manage Roles permission."

        if not base_role < me.top_role:
            return False, (
                "The Base Role must be below Yunoria's highest role."
            )

        records = DB.execute("""
            SELECT role_id
            FROM role_registry
            WHERE guild_id = ?
            AND role_type = 'br'
        """, (guild.id,)).fetchall()

        booster_roles = []

        for record in records:
            role = guild.get_role(record["role_id"])

            if role is None:
                self.cleanup_role(guild.id, record["role_id"])
                continue

            if not self.bot_can_manage(guild, role):
                return False, (
                    f"Yunoria cannot reposition {role.mention}. "
                    "Check its hierarchy."
                )

            booster_roles.append(role)

        booster_roles.sort(
            key=lambda role: (role.name.casefold(), role.id)
        )

        if not booster_roles:
            return True, "No Booster Roles need organizing."

        highest_position = (
            base_role.position + len(booster_roles)
        )

        if highest_position >= me.top_role.position:
            return False, (
                "There isn't enough room above the Base Role "
                "and below Yunoria's highest role to organize "
                "all Booster Roles."
            )

        # Discord positions increase upwards.
        # Reverse assignment makes A-Z appear from top to bottom.

        positions = {}

        for index, role in enumerate(booster_roles):
            positions[role] = (
                base_role.position
                + len(booster_roles)
                - index
            )

        try:
            await guild.edit_role_positions(
                positions=positions,
                reason="Yunoria automatic BR alphabetical organization"
            )

            return True, (
                f"Organized **{len(booster_roles)}** Booster Roles "
                "alphabetically."
            )

        except discord.Forbidden:
            return False, "Yunoria cannot reorganize the Booster Roles."

        except discord.HTTPException:
            return False, "Discord failed to reorganize the Booster Roles."

    # ==================================================
    # BASE ROLE CONFIGURATION
    # ==================================================

    async def set_base_role(self, ctx, role):
        if not await self.is_exempt(ctx.author):
            return await self.error(
                ctx,
                "Only the server owner and administrators "
                "can configure the Base Role."
            )

        if role.is_default() or role.managed:
            return await self.error(
                ctx,
                "This role cannot be used as the Base Role."
            )

        if not self.bot_can_manage(ctx.guild, role):
            return await self.error(
                ctx,
                "The Base Role must be below Yunoria's highest role."
            )

        DB.execute("""
            INSERT INTO role_settings
            (guild_id, base_role_id)
            VALUES (?, ?)
            ON CONFLICT(guild_id)
            DO UPDATE SET base_role_id = excluded.base_role_id
        """, (ctx.guild.id, role.id))

        DB.commit()

        organized, message = await self.organize_booster_roles(
            ctx.guild
        )

        await self.success(
            ctx,
            f"Base Role set to {role.mention}.\n\n{message}"
        )

    async def remove_base_role(self, ctx):
        if not await self.is_exempt(ctx.author):
            return await self.error(
                ctx,
                "Only the server owner and administrators "
                "can configure the Base Role."
            )

        DB.execute("""
            DELETE FROM role_settings
            WHERE guild_id = ?
        """, (ctx.guild.id,))

        DB.commit()

        await self.success(
            ctx,
            "The Base Role configuration has been removed. "
            "Existing BR positions have not been changed."
        )

    # ==================================================
    # CREATE
    # ==================================================

    async def create_owned_role(self, ctx, name, role_type):
        name = name.strip()[:100]

        if not name:
            return await self.error(
                ctx, "Please provide a role name."
            )

        if role_type == "br" and not self.get_base_role(ctx.guild):
            return await self.error(
                ctx,
                "A Base Role must be configured before creating "
                "Booster Roles. Use `!br baserole @role`."
            )

        allowed, message = await self.can_create(
            ctx, role_type
        )

        if not allowed:
            return await self.error(ctx, message)

        if not await self.check_bot_permissions(ctx):
            return

        role = None

        try:
            role = await ctx.guild.create_role(
                name=name,
                colour=discord.Colour.default(),
                permissions=discord.Permissions.none(),
                reason=f"{role_type.upper()} role created by {ctx.author}"
            )

            await ctx.author.add_roles(
                role,
                reason="Yunoria role ownership"
            )

            DB.execute("""
                INSERT INTO role_registry
                (guild_id, owner_id, role_id, role_type, is_linked)
                VALUES (?, ?, ?, ?, 0)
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
                try:
                    await role.delete(
                        reason="Role registration failed"
                    )
                except discord.HTTPException:
                    pass

            return await self.error(
                ctx,
                "This role could not be registered. Try again."
            )

        except discord.Forbidden:
            DB.rollback()

            if role:
                try:
                    await role.delete(
                        reason="Role assignment failed"
                    )
                except discord.HTTPException:
                    pass

            return await self.error(
                ctx,
                "Yunoria cannot create or assign this role. "
                "Check its permissions and role hierarchy."
            )

        except discord.HTTPException:
            DB.rollback()
            return await self.error(
                ctx,
                "Discord encountered an error while creating the role."
            )

        if role_type == "br":
            organized, message = await self.organize_booster_roles(
                ctx.guild
            )

            await self.success(
                ctx,
                f"Your **BR** {role.mention} has been created!\n\n"
                f"{message}"
            )
        else:
            await self.success(
                ctx,
                f"Your **CR** {role.mention} has been created!"
            )

    # ==================================================
    # CUSTOM ROLE LINK
    # ==================================================

    async def link_role(self, ctx, member, role):
        if not await self.is_exempt(ctx.author):
            return await self.error(
                ctx,
                "Only the server owner and administrators "
                "can link existing roles."
            )

        if role.is_default() or role.managed:
            return await self.error(
                ctx,
                "This role cannot be linked."
            )

        if not self.bot_can_manage(ctx.guild, role):
            return await self.error(
                ctx,
                "Yunoria cannot manage this role. "
                "Check its hierarchy."
            )

        if not self.get_base_role(ctx.guild):
            return await self.error(
                ctx,
                "Configure a Base Role first using `!br baserole @role`."
            )

        if self.get_owned_role(
            ctx.guild.id, member.id, "br"
        ):
            return await self.error(
                ctx,
                f"{member.mention} already has a registered BR."
            )

        existing_role = DB.execute("""
            SELECT owner_id, role_type
            FROM role_registry
            WHERE guild_id = ? AND role_id = ?
        """, (ctx.guild.id, role.id)).fetchone()

        if existing_role:
            return await self.error(
                ctx,
                "This role is already registered in the BR/CR system."
            )

        if member.bot:
            return await self.error(
                ctx,
                "Bot accounts cannot receive linked BR ownership."
            )

        try:
            if role not in member.roles:
                await member.add_roles(
                    role,
                    reason=f"BR linked by {ctx.author}"
                )

            DB.execute("""
                INSERT INTO role_registry
                (guild_id, owner_id, role_id, role_type, is_linked)
                VALUES (?, ?, ?, 'br', 1)
            """, (
                ctx.guild.id,
                member.id,
                role.id
            ))

            DB.commit()

        except sqlite3.IntegrityError:
            DB.rollback()
            return await self.error(
                ctx,
                "This role or member already has a BR registration."
            )

        except discord.Forbidden:
            DB.rollback()
            return await self.error(
                ctx,
                "Yunoria cannot assign or link this role."
            )

        except discord.HTTPException:
            DB.rollback()
            return await self.error(
                ctx,
                "Discord encountered an error while linking the role."
            )

        organized, message = await self.organize_booster_roles(
            ctx.guild
        )

        await self.success(
            ctx,
            f"Successfully linked {role.mention} to {member.mention} "
            "as their Booster Role.\n\n"
            f"{message}"
        )

    async def unlink_role(self, ctx, member):
        if not await self.is_exempt(ctx.author):
            return await self.error(
                ctx,
                "Only the server owner and administrators "
                "can unlink existing roles."
            )

        record = self.get_owned_record(
            ctx.guild.id, member.id, "br"
        )

        if not record:
            return await self.error(
                ctx,
                "This member does not have a registered BR."
            )

        if not record["is_linked"]:
            return await self.error(
                ctx,
                "This member's BR was created through the bot, "
                "not linked from an existing role."
            )

        role = ctx.guild.get_role(record["role_id"])

        if role and not self.bot_can_manage(ctx.guild, role):
            return await self.error(
                ctx,
                "Yunoria cannot manage this role."
            )

        try:
            if role and role in member.roles:
                await member.remove_roles(
                    role,
                    reason=f"BR link removed by {ctx.author}"
                )

        except discord.Forbidden:
            return await self.error(
                ctx,
                "Yunoria cannot remove this role from the member."
            )

        except discord.HTTPException:
            return await self.error(
                ctx,
                "Discord failed to remove the role."
            )

        self.cleanup_role(
            ctx.guild.id,
            record["role_id"]
        )

        organized, message = await self.organize_booster_roles(
            ctx.guild
        )

        await self.success(
            ctx,
            f"Unlinked the BR from {member.mention}.\n"
            "The original server role was preserved.\n\n"
            f"{message}"
        )

    # ==================================================
    # RENAME
    # ==================================================

    async def rename_role(self, ctx, role_type, name):
        role = await self.prepare_role(ctx, role_type)

        if not role:
            return

        name = name.strip()[:100]

        if not name:
            return await self.error(
                ctx, "Please provide a valid name."
            )

        try:
            await role.edit(
                name=name,
                reason=f"Renamed by {ctx.author}"
            )

            if role_type == "br":
                organized, message = await self.organize_booster_roles(
                    ctx.guild
                )
            else:
                message = "Your role name has been updated."

            await self.success(
                ctx,
                f"Your role has been renamed to **{name}**.\n\n"
                f"{message}"
            )

        except discord.Forbidden:
            await self.error(
                ctx, "Yunoria cannot rename this role."
            )

        except discord.HTTPException:
            await self.error(
                ctx, "Failed to rename the role."
            )

    # ==================================================
    # ICON
    # ==================================================

    async def change_icon(self, ctx, role_type, emoji):
        role = await self.prepare_role(ctx, role_type)

        if not role:
            return

        try:
            await role.edit(
                display_icon=emoji,
                reason=f"Icon changed by {ctx.author}"
            )

            await self.success(
                ctx, "Your role icon has been updated."
            )

        except discord.Forbidden:
            await self.error(
                ctx, "Yunoria cannot change this role icon."
            )

        except (discord.HTTPException, TypeError, ValueError):
            await self.error(
                ctx,
                "The icon could not be applied. "
                "Check server role-icon support and the emoji."
            )

    # ==================================================
    # GRADIENT COLORS
    # ==================================================

    def parse_hex(self, value):
        value = value.strip().lstrip("#")

        if not re.fullmatch(r"[0-9A-Fa-f]{6}", value):
            return None

        return int(value, 16)

    async def change_color(self, ctx, role_type, *colors):
        role = await self.prepare_role(ctx, role_type)

        if not role:
            return

        if len(colors) not in (1, 2):
            return await self.error(
                ctx,
                "Provide one or two HEX colors.\n\n"
                "**Examples:**\n"
                "`!br color #FF69B4`\n"
                "`!br color #FF69B4 #8A2BE2`"
            )

        parsed = [self.parse_hex(c) for c in colors]

        if any(color is None for color in parsed):
            return await self.error(
                ctx,
                "Invalid HEX color. Example: `#5865F2`."
            )

        if len(parsed) == 2:
            if "ENHANCED_ROLE_COLORS" not in ctx.guild.features:
                return await self.error(
                    ctx,
                    "This server does not have Discord's "
                    "**Enhanced Role Colors** feature. "
                    "Gradient colors cannot be applied here."
                )

            if not hasattr(role, "edit"):
                return await self.error(
                    ctx,
                    "Your Discord library does not support role editing."
                )

        try:
            edit_parameters = inspect.signature(
                role.edit
            ).parameters

            if len(parsed) == 2:
                if (
                    "secondary_colour" not in edit_parameters
                    and "secondary_color" not in edit_parameters
                ):
                    return await self.error(
                        ctx,
                        "Gradient colors require discord.py 2.6 or newer. "
                        "Please update your library."
                    )

                secondary_parameter = (
                    "secondary_colour"
                    if "secondary_colour" in edit_parameters
                    else "secondary_color"
                )

                await role.edit(
                    colour=discord.Colour(parsed[0]),
                    **{
                        secondary_parameter:
                            discord.Colour(parsed[1])
                    },
                    reason=f"Gradient changed by {ctx.author}"
                )

                result = (
                    f"**Gradient applied!**\n"
                    f"First color: `#{parsed[0]:06X}`\n"
                    f"Second color: `#{parsed[1]:06X}`"
                )

            else:
                secondary_parameter = (
                    "secondary_colour"
                    if "secondary_colour" in edit_parameters
                    else "secondary_color"
                )

                kwargs = {
                    "colour": discord.Colour(parsed[0]),
                    "reason": f"Color changed by {ctx.author}"
                }

                if secondary_parameter in edit_parameters:
                    kwargs[secondary_parameter] = None

                await role.edit(**kwargs)

                result = (
                    f"Solid role color updated to "
                    f"`#{parsed[0]:06X}`.\n"
                    "Any previous gradient has been removed."
                )

            await self.success(ctx, result)

        except discord.Forbidden:
            await self.error(
                ctx, "Yunoria cannot change this role's color."
            )

        except (discord.HTTPException, TypeError, ValueError):
            await self.error(
                ctx,
                "Failed to apply the role color. "
                "Check your Discord version and server features."
            )

    # ==================================================
    # DELETE
    # ==================================================

    async def delete_role(self, ctx, role_type):
        role = await self.prepare_role(ctx, role_type)

        if not role:
            return

        linked = self.is_linked_role(
            ctx.guild.id, ctx.author.id, role_type
        )

        try:
            if linked:
                # Preserve existing server roles.
                if role in ctx.author.roles:
                    await ctx.author.remove_roles(
                        role,
                        reason="Linked BR unregistered"
                    )
            else:
                await role.delete(
                    reason=f"Deleted by {ctx.author}"
                )

        except discord.Forbidden:
            return await self.error(
                ctx, "Yunoria cannot remove this role."
            )

        except discord.HTTPException:
            return await self.error(
                ctx, "Failed to remove this role."
            )

        self.cleanup_role(ctx.guild.id, role.id)

        if role_type == "br":
            organized, message = await self.organize_booster_roles(
                ctx.guild
            )
        else:
            message = "Your custom role registration was removed."

        await self.success(
            ctx,
            (
                "Your linked Booster Role has been unregistered. "
                "The original server role was preserved."
                if linked else
                f"Your {role_type.upper()} role has been deleted."
            )
            + f"\n\n{message}"
        )

    # ==================================================
    # ROLE DIRECTORIES
    # ==================================================

    async def send_role_list(self, ctx, role_type, page=1):
        records = DB.execute("""
            SELECT owner_id, role_id, is_linked
            FROM role_registry
            WHERE guild_id = ?
            AND role_type = ?
        """, (ctx.guild.id, role_type)).fetchall()

        valid = []

        for record in records:
            role = ctx.guild.get_role(record["role_id"])

            if role:
                valid.append((
                    record["owner_id"],
                    role,
                    bool(record["is_linked"])
                ))
            else:
                self.cleanup_role(
                    ctx.guild.id, record["role_id"]
                )

        valid.sort(
            key=lambda item: (item[1].name.casefold(), item[1].id)
        )

        per_page = 10
        total = len(valid)
        pages = max(1, math.ceil(total / per_page))

        if page < 1 or page > pages:
            return await self.error(
                ctx,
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
            title=f"YUNORIA | {title}",
            description=f"Registered {role_type.upper()} roles.",
            color=self.EMBED_COLOR
        )

        if not selected:
            embed.description = (
                "There are currently no registered roles."
            )

        for owner_id, role, linked in selected:
            embed.add_field(
                name=role.name,
                value=(
                    f"Role: {role.mention}\n"
                    f"Owner: <@{owner_id}>\n"
                    f"Color: `#{role.colour.value:06X}`\n"
                    f"Type: {'Linked' if linked else 'Created'}"
                ),
                inline=False
            )

        embed.set_footer(
            text=f"Total roles: {total} | Page {page}/{pages} | Yunoria"
        )

        await ctx.send(embed=embed)

    # ==================================================
    # PRIVATE MEMBER DIRECTORY
    # ==================================================

    async def send_role_members(self, ctx, role_type, page=1):
        role = await self.get_member_role(
            ctx.guild, ctx.author.id, role_type
        )

        if not role:
            return await self.error(
                ctx,
                "You don't own a role in this category."
            )

        members = sorted(
            role.members,
            key=lambda m: m.display_name.lower()
        )

        per_page = 10
        total = len(members)
        pages = max(1, math.ceil(total / per_page))

        if page < 1 or page > pages:
            return await self.error(
                ctx,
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
            title=f"YUNORIA | {title}",
            description=(
                f"Role: {role.mention}\n"
                f"Owner: {ctx.author.mention}\n"
                f"Total members: **{total}**"
            ),
            color=self.EMBED_COLOR
        )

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
            value=(
                "\n".join(entries)
                if entries else
                "No members currently have this role."
            ),
            inline=False
        )

        embed.set_footer(
            text=f"Page {page}/{pages} | Yunoria"
        )

        try:
            await ctx.author.send(embed=embed)

            await self.success(
                ctx,
                "Your member directory has been sent to your DMs."
            )

        except discord.Forbidden:
            await self.error(
                ctx,
                "I couldn't DM you. Please enable server DMs."
            )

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

    async def share_role(self, ctx, members):
        targets = await self.resolve_targets(ctx, members)

        if not targets:
            return await self.error(
                ctx,
                "Mention members or reply to a member's message."
            )

        role = await self.prepare_role(ctx, "br")

        if not role:
            return

        shared = []
        failed = []

        for member in targets:
            if role in member.roles:
                shared.append(
                    member.mention + " (already has role)"
                )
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

        result = []

        if shared:
            result.append(
                "**Shared with:** " + ", ".join(shared)
            )

        if failed:
            result.append(
                "**Failed:** " + ", ".join(failed)
            )

        await self.success(
            ctx,
            "\n".join(result) or "No changes made."
        )

    async def unshare_role(self, ctx, members):
        targets = await self.resolve_targets(ctx, members)

        if not targets:
            return await self.error(
                ctx,
                "Mention members or reply to a member's message."
            )

        role = await self.prepare_role(ctx, "br")

        if not role:
            return

        removed = []
        failed = []

        for member in targets:
            try:
                if role in member.roles:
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

        result = []

        if removed:
            result.append(
                "**Access removed from:** " + ", ".join(removed)
            )

        if failed:
            result.append(
                "**Failed:** " + ", ".join(failed)
            )

        await self.success(
            ctx,
            "\n".join(result) or "No changes made."
        )

    # ==================================================
    # ACCESS CONFIGURATION
    # ==================================================

    async def set_required_role(self, ctx, role_type, role):
        if not await self.is_exempt(ctx.author):
            return await self.error(
                ctx,
                "Only the server owner and administrators "
                "can configure role requirements."
            )

        if role.is_default():
            return await self.error(
                ctx,
                "You cannot use @everyone as the required role."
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

        await self.success(
            ctx,
            f"Required {role_type.upper()} access role "
            f"set to {role.mention}."
        )

    async def remove_required_role(self, ctx, role_type):
        if not await self.is_exempt(ctx.author):
            return await self.error(
                ctx,
                "Only the server owner and administrators "
                "can configure role requirements."
            )

        DB.execute("""
            DELETE FROM role_access
            WHERE guild_id = ?
            AND role_type = ?
        """, (ctx.guild.id, role_type))

        DB.commit()

        await self.success(
            ctx,
            f"The {role_type.upper()} access requirement has been removed."
        )

    # ==================================================
    # SHORT BOOSTER COMMANDS
    # ==================================================

    @commands.group(name="br", invoke_without_command=True)
    @commands.guild_only()
    async def br(self, ctx):
        await self.information(
            ctx,
            "**CREATE & MANAGE**\n"
            "`!br create <name>`\n"
            "`!br rename <name>`\n"
            "`!br icon <emoji>`\n"
            "`!br color <hex1> [hex2]`\n"
            "`!br delete`\n\n"

            "**SHARING**\n"
            "`!br share @members`\n"
            "`!br unshare @members`\n\n"

            "**DIRECTORIES**\n"
            "`!br list [page]`\n"
            "`!br members [page]`\n\n"

            "**ADMINISTRATION**\n"
            "`!br baserole @role`\n"
            "`!br removebaserole`\n"
            "`!br link @member @role`\n"
            "`!br unlink @member`\n"
            "`!br requiredrole @role`\n"
            "`!br removerequiredrole`\n"
            "`!br organize`",
            "BOOSTER ROLE COMMANDS"
        )

    @br.command(name="create")
    async def br_create(self, ctx, *, name: str):
        await self.create_owned_role(ctx, name, "br")

    @br.command(name="rename")
    async def br_rename(self, ctx, *, name: str):
        await self.rename_role(ctx, "br", name)

    @br.command(name="icon")
    async def br_icon(self, ctx, emoji: str):
        await self.change_icon(ctx, "br", emoji)

    @br.command(name="color")
    async def br_color(self, ctx, *colors: str):
        await self.change_color(ctx, "br", *colors)

    @br.command(name="delete")
    async def br_delete(self, ctx):
        await self.delete_role(ctx, "br")

    @br.command(name="list")
    async def br_list(self, ctx, page: int = 1):
        await self.send_role_list(ctx, "br", page)

    @br.command(name="members")
    async def br_members(self, ctx, page: int = 1):
        await self.send_role_members(ctx, "br", page)

    @br.command(name="share")
    async def br_share(
        self,
        ctx,
        members: commands.Greedy[discord.Member]
    ):
        await self.share_role(ctx, members)

    @br.command(name="unshare")
    async def br_unshare(
        self,
        ctx,
        members: commands.Greedy[discord.Member]
    ):
        await self.unshare_role(ctx, members)

    @br.command(name="baserole")
    async def br_baserole(self, ctx, role: discord.Role):
        await self.set_base_role(ctx, role)

    @br.command(name="removebaserole")
    async def br_removebaserole(self, ctx):
        await self.remove_base_role(ctx)

    @br.command(name="link")
    async def br_link(
        self,
        ctx,
        member: discord.Member,
        role: discord.Role
    ):
        await self.link_role(ctx, member, role)

    @br.command(name="unlink")
    async def br_unlink(
        self,
        ctx,
        member: discord.Member
    ):
        await self.unlink_role(ctx, member)

    @br.command(name="organize")
    async def br_organize(self, ctx):
        if not await self.is_exempt(ctx.author):
            return await self.error(
                ctx,
                "Only administrators can reorganize Booster Roles."
            )

        success, message = await self.organize_booster_roles(
            ctx.guild
        )

        if success:
            await self.success(ctx, message)
        else:
            await self.error(ctx, message)

    @br.command(name="requiredrole")
    async def br_requiredrole(self, ctx, role: discord.Role):
        await self.set_required_role(ctx, "br", role)

    @br.command(name="removerequiredrole")
    async def br_removerequiredrole(self, ctx):
        await self.remove_required_role(ctx, "br")

    # ==================================================
    # SHORT CUSTOM COMMANDS
    # ==================================================

    @commands.group(name="cr", invoke_without_command=True)
    @commands.guild_only()
    async def cr(self, ctx):
        await self.information(
            ctx,
            "**CREATE & MANAGE**\n"
            "`!cr create <name>`\n"
            "`!cr rename <name>`\n"
            "`!cr icon <emoji>`\n"
            "`!cr color <hex1> [hex2]`\n"
            "`!cr delete`\n\n"

            "**DIRECTORIES**\n"
            "`!cr list [page]`\n"
            "`!cr members [page]`\n\n"

            "**ADMINISTRATION**\n"
            "`!cr requiredrole @role`\n"
            "`!cr removerequiredrole`",
            "CUSTOM ROLE COMMANDS"
        )

    @cr.command(name="create")
    async def cr_create(self, ctx, *, name: str):
        await self.create_owned_role(ctx, name, "cr")

    @cr.command(name="rename")
    async def cr_rename(self, ctx, *, name: str):
        await self.rename_role(ctx, "cr", name)

    @cr.command(name="icon")
    async def cr_icon(self, ctx, emoji: str):
        await self.change_icon(ctx, "cr", emoji)

    @cr.command(name="color")
    async def cr_color(self, ctx, *colors: str):
        await self.change_color(ctx, "cr", *colors)

    @cr.command(name="delete")
    async def cr_delete(self, ctx):
        await self.delete_role(ctx, "cr")

    @cr.command(name="list")
    async def cr_list(self, ctx, page: int = 1):
        await self.send_role_list(ctx, "cr", page)

    @cr.command(name="members")
    async def cr_members(self, ctx, page: int = 1):
        await self.send_role_members(ctx, "cr", page)

    @cr.command(name="requiredrole")
    async def cr_requiredrole(self, ctx, role: discord.Role):
        await self.set_required_role(ctx, "cr", role)

    @cr.command(name="removerequiredrole")
    async def cr_removerequiredrole(self, ctx):
        await self.remove_required_role(ctx, "cr")

    # ==================================================
    # ERROR HANDLING
    # ==================================================

    async def cog_command_error(self, ctx, error):
        if isinstance(error, commands.MissingRequiredArgument):
            return await self.error(
                ctx,
                f"Missing argument: `{error.param.name}`."
            )

        if isinstance(error, commands.BadArgument):
            return await self.error(
                ctx,
                "Invalid argument. Please check the command format."
            )

        if isinstance(error, commands.NoPrivateMessage):
            return await self.error(
                ctx,
                "This command can only be used inside a server."
            )

        if isinstance(error, commands.CommandInvokeError):
            original = error.original

            if isinstance(original, discord.Forbidden):
                return await self.error(
                    ctx,
                    "Yunoria lacks the required Discord permissions."
                )

            if isinstance(original, discord.HTTPException):
                return await self.error(
                    ctx,
                    "Discord encountered an error. Please try again."
                )

            raise error

        raise error


# ==================================================
# EXTENSION SETUP
# ==================================================

async def setup(bot):
    await bot.add_cog(CustomRoles(bot))
