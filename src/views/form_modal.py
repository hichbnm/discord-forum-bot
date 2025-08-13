from typing import Callable, Dict, List

import discord


class DynamicFormModal(discord.ui.Modal):
    def __init__(self, title: str, questions: List[Dict], on_submit: Callable):
        super().__init__(title=title, timeout=300)
        self.questions = questions
        self.on_submit_callback = on_submit
        self.inputs: List[discord.ui.TextInput] = []

        for q in self.questions:
            label = q['label']
            style = discord.TextStyle.paragraph if q['style'] == 'paragraph' else discord.TextStyle.short
            required = bool(q.get('required', False))
            ti = discord.ui.TextInput(label=label, style=style, required=required, max_length=4000)
            self.add_item(ti)
            self.inputs.append(ti)

    async def on_submit(self, interaction: discord.Interaction):
        # Build answers mapped by label
        answers: Dict[str, str] = {}
        for ti in self.inputs:
            answers[ti.label] = str(ti.value)
        # Defer response to allow followups
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.on_submit_callback(interaction, answers)
