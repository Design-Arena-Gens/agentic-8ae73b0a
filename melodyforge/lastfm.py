import asyncio
from typing import Any, Dict, List, Optional, Tuple

import aiohttp


class LastFMClient:
    """Client wrapper for Last.fm API."""

    BASE_URL = "https://ws.audioscrobbler.com/2.0/"

    def __init__(self, api_key: str, *, timeout: int = 10) -> None:
        self._api_key = api_key
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: Optional[aiohttp.ClientSession] = None
        self._lock = asyncio.Lock()

    async def _get_session(self) -> aiohttp.ClientSession:
        async with self._lock:
            if self._session is None or self._session.closed:
                self._session = aiohttp.ClientSession(timeout=self._timeout)
            return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def _request(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = {
            **params,
            "api_key": self._api_key,
            "format": "json",
        }
        session = await self._get_session()
        async with session.get(self.BASE_URL, params=params) as response:
            response.raise_for_status()
            try:
                return await response.json()
            except aiohttp.ContentTypeError:
                text = await response.text()
                raise ValueError(f"Unexpected response from Last.fm: {text[:100]}") from None

    async def search_tracks(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        payload = await self._request(
            {"method": "track.search", "track": query, "limit": limit}
        )
        results = payload.get("results", {}).get("trackmatches", {}).get("track", [])
        if isinstance(results, dict):
            results = [results]
        normalized = []
        for track in results[:limit]:
            normalized.append(
                {
                    "name": track.get("name"),
                    "artist": track.get("artist"),
                    "url": track.get("url"),
                    "listeners": track.get("listeners"),
                }
            )
        return normalized

    async def get_track_info(self, artist: str, track: str) -> Optional[Dict[str, Any]]:
        payload = await self._request(
            {"method": "track.getInfo", "artist": artist, "track": track}
        )
        return payload.get("track")

    async def get_similar_tracks(
        self, artist: str, track: str, limit: int = 5
    ) -> List[Dict[str, Any]]:
        payload = await self._request(
            {
                "method": "track.getSimilar",
                "artist": artist,
                "track": track,
                "limit": limit,
            }
        )
        items = payload.get("similartracks", {}).get("track", [])
        if isinstance(items, dict):
            items = [items]
        normalized = [
            {
                "name": item.get("name"),
                "artist": item.get("artist", {}).get("name")
                if isinstance(item.get("artist"), dict)
                else item.get("artist"),
                "match": item.get("match"),
                "url": item.get("url"),
            }
            for item in items[:limit]
        ]
        return normalized

    async def get_artist_top_tracks(self, artist: str, limit: int = 5) -> List[Dict[str, Any]]:
        payload = await self._request(
            {"method": "artist.getTopTracks", "artist": artist, "limit": limit}
        )
        items = payload.get("toptracks", {}).get("track", [])
        if isinstance(items, dict):
            items = [items]
        normalized = []
        for item in items[:limit]:
            normalized.append(
                {
                    "name": item.get("name"),
                    "artist": artist,
                    "playcount": item.get("playcount"),
                    "url": item.get("url"),
                }
            )
        return normalized

    async def get_mix_recommendations(
        self,
        favorite_artists: Dict[str, int],
        favorite_tracks: Dict[str, int],
        limit: int = 10,
    ) -> List[Tuple[str, str]]:
        if not favorite_artists and not favorite_tracks:
            return []

        sampled_artists = sorted(
            favorite_artists.items(), key=lambda item: item[1], reverse=True
        )[:3]
        mix: List[Tuple[str, str]] = []
        for artist, _ in sampled_artists:
            top_tracks = await self.get_artist_top_tracks(artist, limit=4)
            for track in top_tracks:
                mix.append((artist, track.get("name")))
                if len(mix) >= limit:
                    return mix

        for track_key, _ in sorted(
            favorite_tracks.items(), key=lambda item: item[1], reverse=True
        ):
            parts = track_key.split(" - ", maxsplit=1)
            if len(parts) == 2:
                mix.append((parts[0], parts[1]))
            if len(mix) >= limit:
                break
        return mix

