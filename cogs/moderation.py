import discord
from discord import app_commands
from discord.ext import commands
from datetime import timedelta

class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="ban", description="Ban a member from the server.")
    @app_commands.default_permissions(ban_members=True)
    async def ban(self, interaction: discord.Interaction, member: discord.Member, reason: str = "No reason provided"):
        try:
            await member.ban(reason=reason)
            await interaction.response.send_message(
                f"**Member Banned**\n{member.mention} has been banned.\nReason: {reason}"
            )
        except discord.Forbidden:
            await interaction.response.send_message("I cannot ban this member.", ephemeral=True)

    @app_commands.command(name="kick", description="Remove a member from the server.")
    @app_commands.default_permissions(kick_members=True)
    async def kick(self, interaction: discord.Interaction, member: discord.Member, reason: str = "No reason provided"):
        try:
            await member.kick(reason=reason)
            await interaction.response.send_message(
                f"**Member Kicked**\n{member} has been kicked.\nReason: {reason}"
            )
        except discord.Forbidden:
            await interaction.response.send_message("I cannot kick this member.", ephemeral=True)

    @app_commands.command(name="timeout", description="Temporarily timeout a member.")
    @app_commands.default_permissions(moderate_members=True)
    async def timeout(self, interaction: discord.Interaction, member: discord.Member, minutes: app_commands.Range[int, 1, 40320], reason: str = "No reason provided"):
        try:
            await member.timeout(timedelta(minutes=minutes), reason=reason)
            await interaction.response.send_message(
                f"**Timeout Applied**\n{member.mention} was timed out for {minutes} minutes.\nReason: {reason}"
            )
        except discord.Forbidden:
            await interaction.response.send_message("I cannot timeout this member.", ephemeral=True)

    @app_commands.command(name="untimeout", description="Remove a member's timeout.")
    @app_commands.default_permissions(moderate_members=True)
    async def untimeout(self, interaction: discord.Interaction, member: discord.Member):
        try:
            await member.timeout(None)
            await interaction.response.send_message(f"Timeout removed for {member.mention}.")
        except discord.Forbidden:
            await interaction.response.send_message("I cannot modify this member.", ephemeral=True)

  @app_commands.default_permissions(manage_messages=True)
    async def purge(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100]):
        if not isinstance(interaction.channel, discord.TextChannel):
            return await interaction.response.send_message("Use this command in a text channel.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=amount)
        await interaction.followup.send(f"Deleted {len(deleted)} messages.", ephemeral=True)

    @app_commands.command(name="slowmode", description="Set the channel's slowmode.")
    @app_commands.default_permissions(manage_channels=True)
    async def slowmode(self, interaction: discord.Interaction, seconds: app_commands.Range[int, 0, 21600]):
        if not isinstance(interaction.channel, discord.TextChannel):
            return await interaction.response.send_message("Use this in a text channel.", ephemeral=True)

        await interaction.channel.edit(slowmode_delay=seconds)
        await interaction.response.send_message(f"Slowmode set to {seconds} seconds.")

    @app_commands.command(name="lock", description="Lock the current channel.")
    @app_commands.default_permissions(manage_channels=True)
    async def lock(self, interaction: discord.Interaction):
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("Invalid channel.", ephemeral=True)

        overwrite = channel.overwrites_for(interaction.guild.default_role)
        overwrite.send_messages = False
        await channel.set_permissions(interaction.guild.default_role, overwrite=overwrite)
        await interaction.response.send_message("This channel has been locked.")

    @app_commands.command(name="unlock", description="Unlock the current channel.")
    @app_commands.default_permissions(manage_channels=True)
    async def unlock(self, interaction: discord.Interaction):
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("Invalid channel.", ephemeral=True)

        overwrite = channel.overwrites_for(interaction.guild.default_role)
        overwrite.send_messages = None
        await channel.set_permissions(interaction.guild.default_role, overwrite=overwrite)
        await interaction.response.send_message("This channel has been unlocked.")

async def setup(bot):
    await bot.add_cog(Moderation(bot))

    @app_commands.command(name="purge", description="Delete a specified number of messages.")
