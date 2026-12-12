
import sqlite3
import re
import discord
from discord.ext import commands

DB = sqlite3.connect("hikari_custom_roles.sqlite3")
DB.execute("""
CREATE TABLE IF NOT EXISTS custom_roles (
    guild_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    role_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, owner_id),
    UNIQUE (guild_id, role_id)
)
""")

DB.execute("""
CREATE TABLE IF NOT EXISTS custom_role_access (
    guild_id INTEGER PRIMARY KEY,
    access_role_id INTEGER NOT NULL
)
""")

DB.execute("""
CREATE TABLE IF NOT EXISTS custom_role_shares (
    guild_id INTEGER NOT NULL,
    role_id INTEGER NOT NULL,
    member_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, role_id, member_id)
)
""")
DB.commit()


class CustomRoles(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def get_access_role(self, guild_id):
        result = DB.execute(
            "SELECT access_role_id FROM custom_role_access WHERE guild_id = ?",
            (guild_id,)
        ).fetchone()
        return result[0] if result else None

    def get_owned_role(self, guild_id, owner_id):
        result = DB.execute(
            "SELECT role_id FROM custom_roles WHERE guild_id = ? AND owner_id = ?",
            (guild_id, owner_id)
        ).fetchone()
        return result[0] if result else None

    def get_role_owner(self, guild_id, role_id):
        result = DB.execute(
            "SELECT owner_id FROM custom_roles WHERE guild_id = ? AND role_id = ?",
            (guild_id, role_id)
        ).fetchone()
        return result[0] if result else None

    async def get_member_role(self, guild, owner_id):
        role_id = self.get_owned_role(guild.id, owner_id)
        if not role_id:
            return None

        role = guild.get_role(role_id)
        if role is None:
            DB.execute(
                "DELETE FROM custom_roles WHERE guild_id = ? AND owner_id = ?",
                (guild.id, owner_id)
            )
            DB.execute(
                "DELETE FROM custom_role_shares WHERE guild_id = ? AND role_id = ?",
                (guild.id, role_id)
            )
            DB.commit()

        return role

    def can_manage(self, member, role):
        return self.get_role_owner(member.guild.id, role.id) == member.id

    def bot_can_manage(self, guild, role):
        me = guild.me
        return (
            me is not None
            and me.guild_permissions.manage_roles
            and role < me.top_role
        )

    async def resolve_targets(self, ctx, members):
        targets = list(members)

        if not targets and ctx.message and ctx.message.reference:
            try:
                message = await ctx.channel.fetch_message(
                    ctx.message.reference.message_id
                )
                if message.author.bot:
                    return []
                member = ctx.guild.get_member(message.author.id)
                if member:
                    targets.append(member)
            except discord.NotFound:
                pass

        unique = {}
        for member in targets:
            if member.id != ctx.author.id and not member.bot:
                unique[member.id] = member

        return list(unique.values())

    @commands.hybrid_group(name="role", invoke_without_command=True)
    @commands.guild_only()
    async def role(self, ctx):
        await ctx.send(
            "**Hikari Custom Roles**\n"
            "`role create <name>`\n"
            "`role rename <name>`\n"
            "`role color <hex>`\n"
            "`role info`\n"
            "`role delete`\n"
            "`role share @members`\n"
            "`role unshare @members`\n"
            "`role access @role` (Administrator)"
        )

    @role.command(name="create")
    async def create(self, ctx, *, name: str):
        guild = ctx.guild
        access_id = self.get_access_role(guild.id)
        access_role = guild.get_role(access_id) if access_id else None

        if not access_role or access_role not in ctx.author.roles:
            return await ctx.send("You don't have the required custom role access.")

        if self.get_owned_role(guild.id, ctx.author.id):
            return await ctx.send("You already own a custom role.")

        if not ctx.guild.me.guild_permissions.manage_roles:
            return await ctx.send("Hikari needs the Manage Roles permission.")

        role = await guild.create_role(
            name=name[:100],
            colour=discord.Colour.default(),
            permissions=discord.Permissions.none(),
            reason=f"Custom role created by {ctx.author}"
        )

        try:
            await ctx.author.add_roles(role, reason="Custom role ownership")
        except discord.Forbidden:
            await role.delete(reason="Could not assign custom role")
            return await ctx.send("Hikari cannot assign this role. Check role hierarchy.")

        DB.execute(
            "INSERT INTO custom_roles VALUES (?, ?, ?)",
            (guild.id, ctx.author.id, role.id)
        )
        DB.commit()

        await ctx.send(f"Your custom role **{role.name}** has been created!")

    @role.command(name="rename")
    async def rename(self, ctx, *, name: str):
        role = await self.get_member_role(ctx.guild, ctx.author.id)

        if not role:
            return await ctx.send("You don't own a custom role.")

        if not self.bot_can_manage(ctx.guild, role):
            return await ctx.send("Hikari cannot manage this role due to role hierarchy.")

        await role.edit(name=name[:100])
        await ctx.send(f"Your role has been renamed to **{role.name}**.")

    @role.command(name="color")
    async def color(self, ctx, hex_color: str):
        role = await self.get_member_role(ctx.guild, ctx.author.id)

        if not role:
            return await ctx.send("You don't own a custom role.")

        if not self.bot_can_manage(ctx.guild, role):
            return await ctx.send("Hikari cannot manage this role.")

        hex_color = hex_color.lstrip("#")

        if not re.fullmatch(r"[0-9A-Fa-f]{6}", hex_color):
            return await ctx.send("Use a valid HEX color, such as `#5865F2`.")

        await role.edit(
            colour=discord.Colour(int(hex_color, 16))
        )

        await ctx.send(f"Role color updated to `#{hex_color.upper()}`.")

    @role.command(name="info")
    async def info(self, ctx):
        role = await self.get_member_role(ctx.guild, ctx.author.id)

        if not role:
            return await ctx.send("You don't own a custom role.")

        owner_id = self.get_role_owner(ctx.guild.id, role.id)

        shares = DB.execute(
            "SELECT member_id FROM custom_role_shares WHERE guild_id = ? AND role_id = ?",
            (ctx.guild.id, role.id)
        ).fetchall()

        embed = discord.Embed(
            title="Custom Role Information",
            color=role.colour
        )
        embed.add_field(name="Role", value=role.mention, inline=False)
        embed.add_field(name="Owner", value=f"<@{owner_id}>", inline=True)
        embed.add_field(name="Shared Members", value=str(len(shares)), inline=True)

        await ctx.send(embed=embed)

    @role.command(name="delete")
    async def delete(self, ctx):
        role = await self.get_member_role(ctx.guild, ctx.author.id)

        if not role:
            return await ctx.send("You don't own a custom role.")

        if not self.bot_can_manage(ctx.guild, role):
            return await ctx.send("Hikari cannot delete this role.")

        await role.delete(reason=f"Deleted by owner {ctx.author}")

        DB.execute(
            "DELETE FROM custom_roles WHERE guild_id = ? AND owner_id = ?",
            (ctx.guild.id, ctx.author.id)
        )
        DB.execute(
            "DELETE FROM custom_role_shares WHERE guild_id = ? AND role_id = ?",
            (ctx.guild.id, role.id)
        )
        DB.commit()

        await ctx.send("Your custom role has been deleted.")

    @role.command(name="share")
    async def share(self, ctx, members: commands.Greedy[discord.Member]):
        targets = await self.resolve_targets(ctx, members)

        if not targets:
            return await ctx.send(
                "Mention one or more members, or reply to a member's message."
            )

        role = await self.get_member_role(ctx.guild, ctx.author.id)

        if not role:
            return await ctx.send("You don't own a custom role.")

        if not self.bot_can_manage(ctx.guild, role):
            return await ctx.send("Hikari cannot manage this role.")

        shared = []
        failed = []

        for member in targets:
            try:
                await member.add_roles(role, reason=f"Shared by {ctx.author}")
                DB.execute(
                    "INSERT OR IGNORE INTO custom_role_shares VALUES (?, ?, ?)",
                    (ctx.guild.id, role.id, member.id)
                )
                shared.append(member.mention)
            except discord.Forbidden:
                failed.append(member.mention)

        DB.commit()

        message = ""
        if shared:
            message += "**Role shared with:** " + ", ".join(shared)
        if failed:
            message += "\n**Could not share with:** " + ", ".join(failed)

        await ctx.send(message or "No roles were shared.")

    @role.command(name="unshare")
    async def unshare(self, ctx, members: commands.Greedy[discord.Member]):
        targets = await self.resolve_targets(ctx, members)

        if not targets:
            return await ctx.send(
                "Mention one or more members, or reply to a member's message."
            )

        role = await self.get_member_role(ctx.guild, ctx.author.id)

        if not role:
            return await ctx.send("You don't own a custom role.")

        removed = []
        failed = []

        for member in targets:
            try:
                await member.remove_roles(role, reason=f"Unshared by {ctx.author}")
                DB.execute(
                    "DELETE FROM custom_role_shares WHERE guild_id = ? AND role_id = ? AND member_id = ?",
                    (ctx.guild.id, role.id, member.id)
                )
                removed.append(member.mention)
            except discord.Forbidden:
                failed.append(member.mention)

        DB.commit()

        message = ""
        if removed:
            message += "**Access removed from:** " + ", ".join(removed)
        if failed:
            message += "\n**Could not remove access from:** " + ", ".join(failed)

        await ctx.send(message or "No roles were changed.")

    @role.command(name="access")
    @commands.has_guild_permissions(manage_guild=True)
    async def access(self, ctx, role: discord.Role):
        DB.execute(
            """
            INSERT INTO custom_role_access (guild_id, access_role_id)
            VALUES (?, ?)
            ON CONFLICT(guild_id)
            DO UPDATE SET access_role_id = excluded.access_role_id
            """,
            (ctx.guild.id, role.id)
        )
        DB.commit()

        await ctx.send(
            f"Custom role access requirement set to {role.mention}."
        )


async def setup(bot):
    await bot.add_cog(CustomRoles(bot))

