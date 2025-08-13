import datetime as dt
from typing import Dict, List

import asyncio
import gspread
from google.oauth2.service_account import Credentials
import pytz
import discord


SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive.readonly',
]


class SheetsService:
    def __init__(self):
        pass

    def _client(self) -> gspread.Client:
        import os
        creds_path = os.getenv('GOOGLE_CREDENTIALS_PATH', 'service_account.json')
        credentials = Credentials.from_service_account_file(creds_path, scopes=SCOPES)
        return gspread.authorize(credentials)

    async def ensure_header(self, sheet_id: str, headers: List[str]):
        # Run blocking gspread calls in a worker thread
        def _ensure():
            client = self._client()
            sh = client.open_by_key(sheet_id)
            ws = sh.sheet1
            current = ws.row_values(1)
            if current != headers:
                ws.update('1:1', [headers])
        await asyncio.to_thread(_ensure)

    async def append_submission(self, sheet_id: str, guild: discord.Guild, user: discord.abc.User, answers: Dict[str, str], tz: str):
        def _append():
            client = self._client()
            sh = client.open_by_key(sheet_id)
            ws = sh.sheet1
            # Build row
            tzinfo = pytz.timezone(tz)
            timestamp = dt.datetime.now(tzinfo).strftime('%Y-%m-%d %H:%M:%S %Z')
            ordered_answers: List[str] = []
            # Assume header exists and matches question labels
            header = ws.row_values(1)
            # Map question labels from header to answers
            for h in header:
                if h in ("Timestamp", "Guild ID", "User ID", "Username"):
                    continue
                ordered_answers.append(answers.get(h, ''))
            row = [timestamp, str(guild.id), str(user.id), str(user)] + ordered_answers
            ws.append_row(row, value_input_option='RAW')
        await asyncio.to_thread(_append)
