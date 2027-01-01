
import os
import sqlite3
import discord

from datetime import datetime, timezone, timedelta
from discord.ext import commands


# ==================================================
# DATABASES
# ==================================================

db = sqlite3.connect("hikari_settings.sqlite3")
db.row_factory = sqlite3.Row

db.execute("""
CREATE TABLE IF NOT EXISTS prefixes (
    guild_id INTEGER PRIMARY KEY,
    prefix TEXT NOT NULL
)
""")
db.commit()


stats_db = sqlite3.connect("hikari_messages.sqlite3")
stats_db.row_factory = sqlite3.Row

stats_db.execute("""
CREATE TABLE IF NOT EXISTS message_stats (
    message_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    created_at REAL NOT NULL
)
""")
stats_db.commit()


# ==================================================
# WHITE EMBED SYSTEM
# ==================================================

WHITE = discord.Color.from_rgb(255, 255, 255)

DEFAULT_COLOR = WHITE


def make_embed(title=None, description=None):
    return discord.Embed(
        title=title,
        description=description,
        color=WHITE
    )


async def send_white(ctx, title, description, ephemeral=False):
    embed = make_embed(title, description)

    if isinstance(ctx, discord.Interaction):
        if ctx.response.is_done():
            await ctx.followup.send(
                embed=embed,
                ephemeral=ephemeral
            )
        else:
            await ctx.response.send_message(
                embed=embed,
                ephemeral=ephemeral
            )
    else:
        await ctx.send(embed=embed)


# ==================================================
# TIMEZONE
# ==================================================

PHT = timezone(timedelta(hours=8))


def current_periods():

    now = datetime.now(PHT)

    today = now.replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0
    )

    week = today - timedelta(days=today.weekday())
    month = today.replace(day=1)

    return {
        "today": today.timestamp(),
        "week": week.timestamp(),
        "month": month.timestamp()
    }


# ==================================================
# PREFIX
# ==================================================

def get_prefix(bot, message):

    if message.guild is None:
        return commands.when_mentioned_or("!hk")(bot, message)

    result = db.execute(
        "SELECT prefix FROM prefixes WHERE guild_id = ?",
        (message.guild.id,)
    ).fetchone()

    prefix = result["prefix"] if result else "!hk"

    return commands.when_mentioned_or(prefix)(bot, message)


# ==================================================
# BOT CONFIGURATION
# ==================================================

TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True


class YunoriaBot(commands.Bot):

    def __init__(self):
        super().__init__(
            command_prefix=get_prefix,
            intents=intents,
            help_command=None
        )

    async def setup_hook(self):

        if os.path.isdir("cogs"):

            for filename in os.listdir("cogs"):

                if filename.endswith(".py") and not filename.startswith("_"):

                    try:
                        await self.load_extension(
                            f"cogs.{filename[:-3]}"
                        )
                        print(f"Loaded: {filename}")

                    except Exception as error:
                        print(f"Failed to load {filename}: {error}")

        await self.tree.sync()


bot = YunoriaBot()


# ==================================================
# BOT STATUS
# ==================================================

@bot.event
async def on_ready():

    activity = discord.CustomActivity(
        name="⌗.    Watching over Hikari ~ "
    )

    await bot.change_presence(
        status=discord.Status.online,
        activity=activity
    )

    print(f"Yunoria is online as {bot.user}")
    print(f"Connected to {len(bot.guilds)} servers.")


# ==================================================
# MESSAGE TRACKING
# ==================================================

@bot.listen("on_message")
async def track_messages(message):

    if message.author.bot:
        return

    if not message.guild:
        return

    stats_db.execute("""
        INSERT OR IGNORE INTO message_stats (
            message_id,
            guild_id,
            user_id,
            created_at
        )
        VALUES (?, ?, ?, ?)
    """, (
        message.id,
        message.guild.id,
        message.author.id,
        message.created_at.timestamp()
    ))

    stats_db.commit()


def get_message_count(guild_id, user_id, since=None):

    query = """
        SELECT COUNT(*) AS total
        FROM message_stats
        WHERE guild_id = ?
        AND user_id = ?
    """

    params = [guild_id, user_id]

    if since is not None:
        query += " AND created_at >= ?"
        params.append(since)

    result = stats_db.execute(
        query, params
    ).fetchone()

    return result["total"]


# ==================================================
# PING
# ==================================================

@bot.hybrid_command(
    name="ping",
    description="Check Yunoria's response time."
)
async def ping(ctx):

    latency = round(bot.latency * 1000)

    embed = make_embed(
        title="Yunoria • Connection",
        description=f"**Pong!**\nResponse time: `{latency}ms`"
    )

    await ctx.send(embed=embed)


# ==================================================
# MESSAGE STATISTICS
# ==================================================

@bot.command(name="messages")
async def messages(ctx, member: discord.Member = None):

    if not ctx.guild:
        return

    member = member or ctx.author
    periods = current_periods()

    today = get_message_count(
        ctx.guild.id, member.id, periods["today"]
    )

    week = get_message_count(
        ctx.guild.id, member.id, periods["week"]
    )

    month = get_message_count(
        ctx.guild.id, member.id, periods["month"]
    )

    total = get_message_count(
        ctx.guild.id, member.id
    )

    embed = make_embed(
        title="Message Statistics",
        description=f"Statistics for {member.mention}"
    )

    embed.add_field(
        name="Today",
        value=f"`{today:,}` messages",
        inline=True
    )

    embed.add_field(
        name="This Week",
        value=f"`{week:,}` messages",
        inline=True
    )

    embed.add_field(
        name="This Month",
        value=f"`{month:,}` messages",
        inline=True
    )

    embed.add_field(
        name="All Time",
        value=f"`{total:,}` messages",
        inline=False
    )

    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text="Yunoria • Message Statistics")

    await ctx.send(embed=embed)


# ==================================================
# MESSAGE LEADERBOARD
# ==================================================

@bot.command(name="leaderboard", aliases=["lb"])
async def leaderboard(ctx, period="all"):

    if not ctx.guild:
        return

    periods = current_periods()
    period = period.lower()

    period_names = {
        "today": "Today",
        "week": "This Week",
        "month": "This Month",
        "all": "All Time"
    }

    if period not in period_names:

        await send_white(
            ctx,
            "Invalid Period",
            "Use: `!leaderboard today/week/month/all`"
        )
        return

    since = periods.get(period)

    query = """
        SELECT user_id, COUNT(*) AS total
        FROM message_stats
        WHERE guild_id = ?
    """

    params = [ctx.guild.id]

    if since is not None:
        query += " AND created_at >= ?"
        params.append(since)

    query += """
        GROUP BY user_id
        ORDER BY total DESC
        LIMIT 10
    """

    rows = stats_db.execute(
        query, params
    ).fetchall()

    embed = make_embed(
        title="Message Leaderboard",
        description=f"**Ranking:** {period_names[period]}"
    )

    if not rows:

        embed.description += "\n\nNo messages recorded yet."

    else:

        lines = []
        medals = ["🥇", "🥈", "🥉"]

        for index, row in enumerate(rows):

            member = ctx.guild.get_member(row["user_id"])

            name = (
                member.display_name
                if member
                else f"User {row['user_id']}"
            )

            medal = (
                medals[index]
                if index < 3
                else f"`#{index + 1}`"
            )

            lines.append(
                f"{medal} **{name}** — `{row['total']:,}` messages"
            )

        embed.description += "\n\n" + "\n".join(lines)

    embed.set_footer(text="Yunoria • Message Leaderboard")

    await ctx.send(embed=embed)


# ==================================================
# EMBED BUILDER MODAL
# ==================================================

class EmbedEditModal(discord.ui.Modal):

    def __init__(self, view, setting):

        super().__init__(title=f"Edit {setting.title()}")

        self.builder = view
        self.setting = setting

        placeholders = {
            "color": "#FFFFFF",
            "title": "Enter an embed title",
            "description": "Enter an embed description",
            "footer": "Enter footer text",
            "author": "Name | optional icon URL",
            "image": "Enter an image URL",
            "thumbnail": "Enter a thumbnail URL",
            "url": "Enter a clickable title URL",
            "field": "Field name | Field value"
        }

        self.value_input = discord.ui.TextInput(
            label=setting.title(),
            placeholder=placeholders.get(setting, "Enter a value"),
            style=(
                discord.TextStyle.paragraph
                if setting in ("description", "field")
                else discord.TextStyle.short
            ),
            required=setting not in ("image", "thumbnail", "url"),
            max_length=4000
        )

        self.add_item(self.value_input)

    async def on_submit(self, interaction):

        value = self.value_input.value.strip()
        embed = self.builder.embed

        try:

            if self.setting == "color":

                color = value.replace("#", "")

                if len(color) != 6:
                    raise ValueError("Use a six-digit HEX color.")

                embed.color = discord.Color(int(color, 16))

            elif self.setting == "title":
                embed.title = value or None

            elif self.setting == "description":
                embed.description = value or None

            elif self.setting == "footer":
                embed.set_footer(text=value or None)

            elif self.setting == "author":

                parts = value.split("|", 1)

                name = parts[0].strip()

                icon = (
                    parts[1].strip()
                    if len(parts) > 1
                    else None
                )

                embed.set_author(
                    name=name,
                    icon_url=icon
                )

            elif self.setting == "image":
                embed.set_image(url=value or None)

            elif self.setting == "thumbnail":
                embed.set_thumbnail(url=value or None)

            elif self.setting == "url":
                embed.url = value or None

            elif self.setting == "field":

                parts = value.split("|", 1)

                if len(parts) != 2:
                    raise ValueError(
                        "Use the format: Field name | Field value"
                    )

                embed.add_field(
                    name=parts[0].strip(),
                    value=parts[1].strip(),
                    inline=False
                )

            if self.builder.message:
                await self.builder.message.edit(
                    embed=embed,
                    view=self.builder
                )

            await interaction.response.send_message(
                embed=make_embed(
                    "Embed Builder",
                    f"Updated **{self.setting}** successfully."
                ),
                ephemeral=True
            )

        except (ValueError, discord.HTTPException) as error:

            await interaction.response.send_message(
                embed=make_embed(
                    "Update Failed",
                    f"Couldn't update that setting:\n`{error}`"
                ),
                ephemeral=True
            )


# ==================================================
# EMBED BUILDER DROPDOWN
# ==================================================

class EmbedBuilderView(discord.ui.View):

    def __init__(self, channel, target_message=None):

        super().__init__(timeout=600)

        self.channel = channel
        self.target_message = target_message
        self.message = None

        if target_message and target_message.embeds:
            self.embed = target_message.embeds[0].copy()
        else:
            self.embed = discord.Embed(color=DEFAULT_COLOR)

        options = [
            discord.SelectOption(
                label="Color",
                value="color",
                description="Change the embed color"
            ),
            discord.SelectOption(
                label="Title",
                value="title",
                description="Edit the embed title"
            ),
            discord.SelectOption(
                label="Description",
                value="description",
                description="Edit the description"
            ),
            discord.SelectOption(
                label="Footer",
                value="footer",
                description="Edit the footer"
            ),
            discord.SelectOption(
                label="Profile / Author",
                value="author",
                description="Set author name and icon"
            ),
            discord.SelectOption(
                label="Timestamp",
                value="timestamp",
                description="Turn timestamp on or off"
            ),
            discord.SelectOption(
                label="Image",
                value="image",
                description="Add or remove an image"
            ),
            discord.SelectOption(
                label="Thumbnail",
                value="thumbnail",
                description="Add or remove a thumbnail"
            ),
            discord.SelectOption(
                label="URL",
                value="url",
                description="Set a clickable title URL"
            ),
            discord.SelectOption(
                label="Add Field",
                value="field",
                description="Add a custom embed field"
            ),
            discord.SelectOption(
                label="Send / Save",
                value="finish",
                description="Send a new embed or save changes"
            )
        ]

        self.dropdown = discord.ui.Select(
            placeholder="Select an embed setting...",
            options=options,
            min_values=1,
            max_values=1
        )

        self.dropdown.callback = self.dropdown_callback

        self.add_item(self.dropdown)

    async def dropdown_callback(self, interaction):

        setting = self.dropdown.values[0]

        if setting == "timestamp":

            if self.embed.timestamp:
                self.embed.timestamp = None
                status = "disabled"
            else:
                self.embed.timestamp = datetime.now(timezone.utc)
                status = "enabled"

            if self.message:
                await self.message.edit(
                    embed=self.embed,
                    view=self
                )

            await interaction.response.send_message(
                embed=make_embed(
                    "Embed Builder",
                    f"Timestamp {status}."
                ),
                ephemeral=True
            )

            return

        if setting == "finish":

            try:

                if self.target_message:

                    await self.target_message.edit(
                        embed=self.embed
                    )

                    response = "Embed successfully updated."

                else:

                    await self.channel.send(
                        embed=self.embed
                    )

                    response = "Embed successfully created."

                self.stop()

                if self.message:
                    await self.message.edit(view=None)

                await interaction.response.send_message(
                    embed=make_embed("Embed Builder", response),
                    ephemeral=True
                )

            except discord.HTTPException as error:

                await interaction.response.send_message(
                    embed=make_embed(
                        "Save Failed",
                        f"Couldn't save the embed:\n`{error}`"
                    ),
                    ephemeral=True
                )

            return

        await interaction.response.send_modal(
            EmbedEditModal(self, setting)
        )


# ==================================================
# EMBED COMMAND GROUP
# ==================================================

@bot.group(name="embed", invoke_without_command=True)
async def embed_command(ctx):

    embed = make_embed(
        title="Yunoria • Embed Builder",
        description=(
            "`!embed create` — Create an embed\n"
            "`!embed edit MESSAGE_ID` — Edit a Yunoria embed"
        )
    )

    await ctx.send(embed=embed)


@embed_command.command(name="create")
@commands.has_guild_permissions(manage_messages=True)
async def embed_create(ctx):

    view = EmbedBuilderView(ctx.channel)

    view.message = await ctx.send(
        embed=view.embed,
        view=view
    )


@embed_command.command(name="edit")
@commands.has_guild_permissions(manage_messages=True)
async def embed_edit(ctx, message_id: int):

    try:
        message = await ctx.channel.fetch_message(message_id)

    except discord.NotFound:

        await send_white(
            ctx,
            "Message Not Found",
            "I couldn't find that message."
        )
        return

    except discord.HTTPException:

        await send_white(
            ctx,
            "Access Error",
            "I couldn't access that message."
        )
        return

    if message.author.id != bot.user.id:

        await send_white(
            ctx,
            "Cannot Edit Message",
            "I can only edit embeds sent by Yunoria."
        )
        return

    if not message.embeds:

        await send_white(
            ctx,
            "No Embed Found",
            "That message doesn't contain an embed."
        )
        return

    view = EmbedBuilderView(
        ctx.channel,
        target_message=message
    )

    view.message = await ctx.send(
        embed=view.embed,
        view=view
    )


# ==================================================
# HELP COMMAND
# ==================================================

def get_command_category(command):

    cog_name = (
        command.cog.qualified_name.lower()
        if command.cog
        else ""
    )

    name = command.qualified_name.lower()

    if "moderation" in cog_name:
        return "Moderation"

    if "hikarilogging" in cog_name or "logging" in cog_name:
        return "Logging"

    if "ticket" in cog_name or "ticket" in name:
        return "Tickets"

    if "booster" in cog_name or "booster" in name:
        return "Booster"

    if "afk" in cog_name or "afk" in name:
        return "AFK"

    if "economy" in cog_name or "economy" in name:
        return "Economy"

    if "utility" in cog_name:
        return "Utility"

    if "fun" in cog_name:
        return "Fun & Games"

    if "social" in cog_name:
        return "Social"

    if "server" in cog_name:
        return "Server Management"

    if not command.cog:
        return "General"

    return cog_name.replace("_", " ").title()


def get_command_description(command):

    return (
        command.help
        or command.brief
        or getattr(command, "description", None)
        or command.short_doc
        or "No description provided."
    )


def split_help_text(text, limit=1024):

    chunks = []
    current = ""

    for line in text.split("\n"):

        if len(line) > limit:
            if current:
                chunks.append(current)
                current = ""

            while len(line) > limit:
                chunks.append(line[:limit])
                line = line[limit:]

        if len(current) + len(line) + 1 > limit:

            if current:
                chunks.append(current)

            current = line

        else:

            current += ("\n" if current else "") + line

    if current:
        chunks.append(current)

    return chunks


def is_hidden_help_command(command):

    # Exclude BR and CR commands.

    root_name = command.qualified_name.lower().split()[0]

    if root_name in ("br", "cr"):
        return True

    # Exclude the custom role cog from help.

    cog_name = (
        command.cog.qualified_name.lower()
        if command.cog
        else ""
    )

    if "custom_roles" in cog_name or "custom roles" in cog_name:
        return True

    return False


@bot.command(name="help", aliases=["commands", "cmds"])
async def help_command(ctx, *, query=None):

    prefix = ctx.clean_prefix

    # ==================================================
    # DETAILED COMMAND HELP
    # ==================================================

    if query:

        query = query.strip()

        if query.startswith(prefix):
            query = query[len(prefix):]

        command = bot.get_command(query)

        if (
            command is None
            or command.hidden
            or is_hidden_help_command(command)
        ):

            await send_white(
                ctx,
                "Command Not Found",
                f"No command named `{query}` was found."
            )
            return

        embed = make_embed(
            title=f"Yunoria • {command.qualified_name}",
            description=get_command_description(command)
        )

        # USAGE

        usage = f"{prefix}{command.qualified_name}"

        if command.signature:
            usage += f" {command.signature}"

        embed.add_field(
            name="Usage",
            value=f"`{usage}`",
            inline=False
        )

        # ALIASES

        aliases = (
            ", ".join(f"`{alias}`" for alias in command.aliases)
            if command.aliases
            else "None"
        )

        embed.add_field(
            name="Aliases",
            value=aliases,
            inline=False
        )

        # SUBCOMMANDS

        if isinstance(command, commands.Group):

            lines = []

            for subcommand in sorted(
                command.commands,
                key=lambda cmd: cmd.name.lower()
            ):

                if (
                    subcommand.hidden
                    or is_hidden_help_command(subcommand)
                ):
                    continue

                sub_usage = (
                    f"`{prefix}{subcommand.qualified_name}`"
                )

                if subcommand.signature:
                    sub_usage += f" `{subcommand.signature}`"

                lines.append(
                    f"{sub_usage}\n"
                    f"↳ {get_command_description(subcommand)}"
                )

            if lines:

                chunks = split_help_text(
                    "\n\n".join(lines)
                )

                for index, chunk in enumerate(chunks):

                    embed.add_field(
                        name=(
                            "Subcommands"
                            if index == 0
                            else "Subcommands • Continued"
                        ),
                        value=chunk,
                        inline=False
                    )

        embed.set_footer(
            text="Yunoria • Command Information"
        )

        await ctx.send(embed=embed)
        return

    # ==================================================
    # COMPLETE COMMAND DIRECTORY
    # ==================================================

    categories = {}

    for command in bot.walk_commands():

        if command.hidden:
            continue

        if command.name.lower() == "help":
            continue

        if command.parent is not None:
            continue

        if is_hidden_help_command(command):
            continue

        category = get_command_category(command)

        usage = f"`{prefix}{command.qualified_name}`"

        if command.signature:
            usage += f" `{command.signature}`"

        description = get_command_description(command)

        categories.setdefault(category, []).append(
            f"{usage}\n"
            f"↳ {description}"
        )

    if not categories:

        await send_white(
            ctx,
            "Yunoria • Command Center",
            "No commands are currently loaded."
        )
        return

    # ==================================================
    # CATEGORY DESCRIPTIONS
    # ==================================================

    category_descriptions = {
        "General": "General bot commands and information.",
        "Moderation": "Tools for server moderation and management.",
        "Logging": "Server activity and event logging.",
        "Tickets": "Member support and ticket management.",
        "Booster": "Booster role management and utilities.",
        "AFK": "Away-from-keyboard status management.",
        "Economy": "Economy commands and features.",
        "Utility": "Useful server utilities.",
        "Fun & Games": "Entertainment and interactive commands.",
        "Social": "Social features and interactions.",
        "Server Management": "Server configuration and management."
    }

    total_commands = sum(
        len(command_list)
        for command_list in categories.values()
    )

    # ==================================================
    # INTRODUCTION EMBED
    # ==================================================

    intro = make_embed(
        title="Yunoria • Command Center",
        description=(
            "Welcome to **Yunoria**.\n"
            "Your multipurpose Discord assistant.\n\n"
            "Explore the available commands below "
            "and find the tools you need."
        )
    )

    intro.add_field(
        name="Command Directory",
        value=(
            f"**{total_commands}** available commands\n"
            f"**{len(categories)}** command categories"
        ),
        inline=False
    )

    intro.add_field(
        name="How to Use",
        value=(
            f"`{prefix}help` — View all commands\n"
            f"`{prefix}help <command>` — View command details"
        ),
        inline=False
    )

    intro.set_footer(
        text="Yunoria • Help & Documentation"
    )

    await ctx.send(embed=intro)

    # ==================================================
    # CATEGORY EMBEDS
    # ==================================================

    for category, command_list in sorted(categories.items()):

        description = category_descriptions.get(
            category,
            f"Available {category.lower()} commands."
        )

        chunks = split_help_text(
            "\n\n".join(command_list)
        )

        for index, chunk in enumerate(chunks):

            embed = make_embed(
                title=f"Yunoria • {category}",
                description=description
            )

            embed.add_field(
                name="Available Commands",
                value=chunk,
                inline=False
            )

            embed.set_footer(
                text=(
                    f"Yunoria • {category}"
                    if index == 0
                    else f"Yunoria • {category} • Continued"
                )
            )

            await ctx.send(embed=embed)


# ==================================================
# ERROR HANDLING
# ==================================================

@bot.event
async def on_command_error(ctx, error):

    if isinstance(error, commands.CommandNotFound):
        return

    if isinstance(error, commands.MissingPermissions):

        await send_white(
            ctx,
            "Missing Permissions",
            "You don't have permission to use this command."
        )
        return

    if isinstance(error, commands.MissingRequiredArgument):

        await send_white(
            ctx,
            "Missing Argument",
            f"Missing argument: `{error.param.name}`."
        )
        return

    if isinstance(error, commands.BadArgument):

        await send_white(
            ctx,
            "Invalid Argument",
            "One or more arguments are invalid."
        )
        return

    if isinstance(error, commands.CommandOnCooldown):

        await send_white(
            ctx,
            "Command Cooldown",
            f"Please wait `{error.retry_after:.1f}` seconds."
        )
        return

    print(f"Command error: {error}")


# ==================================================
# START BOT
# ==================================================

if not TOKEN:
    raise RuntimeError(
        "DISCORD_TOKEN environment variable is missing."
    )

bot.run(TOKEN)
