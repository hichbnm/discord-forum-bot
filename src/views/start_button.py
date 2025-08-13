from typing import Callable

import discord


class StartFormView(discord.ui.View):
    def __init__(self, open_modal: Callable, label: str | None = None):
        # Persistent view to survive restarts
        super().__init__(timeout=None)
        self.open_modal = open_modal
        self._label = label or "Start Application"

    @discord.ui.button(label="Start Application", style=discord.ButtonStyle.primary, custom_id="start_form:open")
    async def start_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        # Update label at runtime if customized
        try:
            if self._label and button.label != self._label:
                button.label = self._label
                if interaction.message is not None:
                    await interaction.message.edit(view=self)
        except Exception:
            pass
        await self.open_modal(interaction)
