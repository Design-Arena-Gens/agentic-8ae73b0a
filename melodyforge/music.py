import asyncio
import os
import shutil
import tempfile
from typing import Optional, Tuple

from yt_dlp import YoutubeDL


class MusicDownloader:
    """Wrapper around yt-dlp to fetch audio files."""

    def __init__(self) -> None:
        self._base_opts = {
            "format": "bestaudio/best",
            "outtmpl": "%(title)s.%(ext)s",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
            "default_search": "ytsearch",
            "nocheckcertificate": True,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
        }

    async def download_track(self, query: str) -> Optional[Tuple[str, str, str]]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._download_sync, query)

    def _download_sync(self, query: str) -> Optional[Tuple[str, str, str]]:
        tmpdir = tempfile.mkdtemp(prefix="melodyforge_")
        try:
            opts = dict(self._base_opts)
            opts["outtmpl"] = os.path.join(tmpdir, "%(title)s.%(ext)s")
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"ytsearch1:{query}", download=True)
                if not info:
                    return None
                entries = info.get("entries") if isinstance(info, dict) else None
                data = entries[0] if entries else info
                file_path = ydl.prepare_filename(data)
            if data.get("ext") != "mp3":
                base, _ = os.path.splitext(file_path)
                file_path = f"{base}.mp3"
            title = data.get("title") or query
            source = data.get("webpage_url") or data.get("original_url") or ""
            return file_path, title, source
        except Exception:
            shutil.rmtree(tmpdir, ignore_errors=True)
            raise

    @staticmethod
    async def cleanup_file(path: str) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, MusicDownloader._cleanup_sync, path)

    @staticmethod
    def _cleanup_sync(path: str) -> None:
        try:
            directory = os.path.dirname(path)
            if os.path.exists(path):
                os.remove(path)
            if directory and os.path.isdir(directory):
                shutil.rmtree(directory, ignore_errors=True)
        except FileNotFoundError:
            pass
