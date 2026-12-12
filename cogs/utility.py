import discord
from discord import app_commands
from discord.ext import commands
import random


class Utility(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="avatar", description="View a member's avatar.")
    async def avatar(self, interaction: discord.Interaction, member: discord.Member = None):
        member = member or interaction.user

        embed = discord.Embed(
            title=f"{member.display_name}'s Avatar",
            color=discord.Color.dark_grey()
        )
        embed.set_image(url=member.display_avatar.url)

        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="userinfo", description="View information about a member.")
    async def userinfo(self, interaction: discord.Interaction, member: discord.Member = None):
        member = member or interaction.user

        embed = discord.Embed(
            title="Member Information",
            color=discord.Color.dark_grey()
        )
        embed.add_field(name="Username", value=str(member), inline=True)
        embed.add_field(name="User ID", value=str(member.id), inline=True)
        embed.add_field(
            name="Account Created",
            value=discord.utils.format_dt(member.created_at, style="D"),
            inline=False
        )

        if isinstance(member, discord.Member):
            embed.add_field(
                name="Joined Server",
                value=discord.utils.format_dt(member.joined_at, style="D"),
                inline=False
            )
            embed.add_field(
                name="Highest Role",
                value=member.top_role.mention,
                inline=False
            )

        embed.set_thumbnail(url=member.display_avatar.url)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="serverinfo", description="View information about this server.")
    async def serverinfo(self, interaction: discord.Interaction):
        guild = interaction.guild

        if guild is None:
            await interaction.response.send_message(
                "This command can only be used in a server.",
                ephemeral=True
            )
            return

        embed = discord.Embed(
            title=guild.name,
            color=discord.Color.dark_grey()
        )
        embed.add_field(name="Server ID", value=str(guild.id), inline=True)
        embed.add_field(name="Members", value=str(guild.member_count), inline=True)
        embed.add_field(name="Owner", value=f"<@{guild.owner_id}>", inline=True)

        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)

        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="poll", description="Create a simple yes-or-no poll.")
    async def poll(self, interaction: discord.Interaction, question: str):
        await interaction.response.defer(ephemeral=True)

        embed = discord.Embed(
            title="Community Poll",
            description=question,
            color=discord.Color.dark_grey()
        )

        message = await interaction.channel.send(embed=embed)
        await message.add_reaction("👍")
        await message.add_reaction("👎")

        await interaction.followup.send("Poll created.", ephemeral=True)

    @app_commands.command(name="coinflip", description="Flip a coin.")
    async def coinflip(self, interaction: discord.Interaction):
        result = random.choice(["Heads", "Tails"])
        await interaction.response.send_message(f"**Coin Flip:** {result}")


async def setup(bot):
    await bot.add_cog(Utility(bot))
