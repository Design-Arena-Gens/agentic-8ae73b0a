import logging
import os
import random
from typing import Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .database import Database
from .lastfm import LastFMClient
from .music import MusicDownloader

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN")
LASTFM_API_KEY = os.getenv("LASTFM_API_KEY", "YOUR_LASTFM_API_KEY")

BASIC_MODE = "basic"
ADVANCED_MODE = "advanced"

AD_MESSAGES = [
    "Реклама: Попробуй наш партнёрский бот @CoolMusicBot!",
    "Реклама: Хочешь больше битов? Проверь @BeatBlastBot!",
    "Реклама: Эксклюзивные треки ждут тебя в @PremiumSoundsBot!",
]

db = Database("users.db")
lastfm_client = LastFMClient(LASTFM_API_KEY)
downloader = MusicDownloader()


async def send_ad_if_needed(user_id: int, chat_id: int, context: ContextTypes.DEFAULT_TYPE) -> None:
    count = db.increment_interaction(user_id)
    if count > 0 and count % 10 == 0:
        ad_message = random.choice(AD_MESSAGES)
        await context.bot.send_message(chat_id=chat_id, text=ad_message)


def build_mode_keyboard() -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("Базовый режим", callback_data=f"mode:{BASIC_MODE}"),
            InlineKeyboardButton("Расширенный режим", callback_data=f"mode:{ADVANCED_MODE}"),
        ]
    ]
    return InlineKeyboardMarkup(keyboard)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_chat:
        return
    user_id = update.effective_user.id
    db.ensure_user(user_id)
    keyboard = build_mode_keyboard()
    greeting = (
        "👋 Привет! Я MelodyForge — твой помощник по поиску и загрузке музыки.\n"
        "Выбери режим и отправь название трека или исполнителя."
    )
    await update.message.reply_text(greeting, reply_markup=keyboard)
    await send_ad_if_needed(user_id, update.effective_chat.id, context)


async def handle_mode_switch(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not update.effective_user or not update.effective_chat:
        return
    await query.answer()
    user_id = update.effective_user.id
    db.ensure_user(user_id)
    data = query.data or ""
    if not data.startswith("mode:"):
        return
    mode = data.split(":", maxsplit=1)[1]
    if mode not in {BASIC_MODE, ADVANCED_MODE}:
        await query.edit_message_text("Неизвестный режим. Попробуй снова.", reply_markup=build_mode_keyboard())
        return
    db.set_mode(user_id, mode)
    text = (
        "🔄 Базовый режим активирован! Отправь название трека, и я найду лучший вариант."
        if mode == BASIC_MODE
        else "🚀 Расширенный режим активирован! Отправь трек или исполнителя, и я соберу рекомендации, плейлисты и миксы."
    )
    await query.edit_message_text(text, reply_markup=build_mode_keyboard())
    await send_ad_if_needed(user_id, update.effective_chat.id, context)


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user or not update.effective_chat:
        return
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    message_text = update.effective_message.text.strip()
    if not message_text:
        return
    db.ensure_user(user_id)
    user_data = db.get_user(user_id) or {"current_mode": BASIC_MODE, "preferences": {}}
    mode = user_data.get("current_mode", BASIC_MODE)
    db.store_query(user_id, message_text, mode)
    await send_ad_if_needed(user_id, chat_id, context)

    if mode == BASIC_MODE:
        await process_basic_mode(update, context, message_text, user_id)
    else:
        await process_advanced_mode(update, context, message_text, user_id, user_data.get("preferences", {}))


async def process_basic_mode(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    query: str,
    user_id: int,
) -> None:
    message = update.effective_message
    await message.reply_text("🔎 Ищу трек...")
    try:
        results = await lastfm_client.search_tracks(query, limit=1)
    except Exception as exc:
        logger.exception("Failed to search Last.fm")
        await message.reply_text(f"Не удалось связаться с Last.fm: {exc}")
        return

    if not results:
        await message.reply_text("😞 Ничего не нашлось. Попробуй другой запрос.")
        return

    track = results[0]
    artist = track.get("artist") or "Неизвестный исполнитель"
    title = track.get("name") or query
    await message.reply_text(f"🎶 Нашёл: {artist} — {title}. Загружаю...")

    audio_info: Optional[Tuple[str, str, str]] = None
    try:
        audio_info = await downloader.download_track(f"{artist} - {title}")
    except Exception as exc:
        logger.exception("Download failed")
        await message.reply_text(f"Не удалось скачать трек: {exc}")
        return

    if not audio_info:
        await message.reply_text("Не получилось получить аудио. Попробуй другой запрос.")
        return

    file_path, file_title, source_url = audio_info
    caption = f"{artist} — {title}"
    if track.get("url"):
        caption += f"\n🔗 {track['url']}"
    try:
        with open(file_path, "rb") as audio_file:
            await message.reply_audio(
                audio=audio_file,
                title=file_title,
                caption=caption,
            )
    finally:
        await downloader.cleanup_file(file_path)

    db.add_download(user_id, f"{artist} — {title}", source_url)
    db.update_preferences(user_id, artist, title)


async def process_advanced_mode(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    query: str,
    user_id: int,
    preferences: dict,
) -> None:
    message = update.effective_message
    await message.reply_text("🚀 Запускаю расширенный поиск и рекомендации...")
    try:
        results = await lastfm_client.search_tracks(query, limit=3)
    except Exception as exc:
        logger.exception("Failed to search Last.fm")
        await message.reply_text(f"Не удалось выполнить расширенный поиск: {exc}")
        return

    if not results:
        await message.reply_text("😕 Не нашёл подходящих треков для твоего запроса.")
        return

    primary_track = results[0]
    artist = primary_track.get("artist") or "Неизвестный исполнитель"
    title = primary_track.get("name") or query
    overview_lines = [
        f"🎧 Лучшее совпадение: *{artist} — {title}*",
    ]
    if primary_track.get("listeners"):
        overview_lines.append(f"👥 Слушателей: {primary_track['listeners']}")
    if primary_track.get("url"):
        overview_lines.append(f"🔗 {primary_track['url']}")
    await message.reply_text("\n".join(overview_lines), parse_mode=ParseMode.MARKDOWN)

    await send_recommendations(message, artist, title, results)

    await message.reply_text("⬇️ Загружаю основной трек и собираю персональный микс...")
    audio_info: Optional[Tuple[str, str, str]] = None
    try:
        audio_info = await downloader.download_track(f"{artist} - {title}")
    except Exception as exc:
        logger.exception("Download failed")
        await message.reply_text(f"Не удалось скачать трек: {exc}")
    if audio_info:
        file_path, file_title, source_url = audio_info
        try:
            with open(file_path, "rb") as audio_file:
                await message.reply_audio(
                    audio=audio_file,
                    title=file_title,
                    caption=f"{artist} — {title}",
                )
        finally:
            await downloader.cleanup_file(file_path)
        db.add_download(user_id, f"{artist} — {title}", source_url)

    updated_preferences = db.update_preferences(user_id, artist, title)
    mix = await lastfm_client.get_mix_recommendations(
        updated_preferences.get("favorite_artists", {}),
        updated_preferences.get("favorite_tracks", {}),
        limit=8,
    )
    if mix:
        mix_lines = ["🔥 Твой свежий микс:"]
        for idx, (mix_artist, mix_title) in enumerate(mix, start=1):
            mix_lines.append(f"{idx}. {mix_artist} — {mix_title}")
        await message.reply_text("\n".join(mix_lines))


async def send_recommendations(message, artist: str, title: str, results: list) -> None:
    try:
        similar_tracks = await lastfm_client.get_similar_tracks(artist, title, limit=5)
        top_tracks = await lastfm_client.get_artist_top_tracks(artist, limit=5)
    except Exception as exc:
        logger.exception("Failed to gather recommendations")
        await message.reply_text(f"Не удалось получить расширенные рекомендации: {exc}")
        return

    if results:
        discovery_lines = ["📚 Другие совпадения:"]
        for idx, item in enumerate(results[1:], start=2):
            discovery_lines.append(f"{idx}. {item.get('artist')} — {item.get('name')}")
        if len(discovery_lines) > 1:
            await message.reply_text("\n".join(discovery_lines))

    if similar_tracks:
        similar_lines = ["🤝 Похожие треки:"]
        for idx, item in enumerate(similar_tracks, start=1):
            similar_lines.append(f"{idx}. {item.get('artist')} — {item.get('name')}")
        await message.reply_text("\n".join(similar_lines))

    if top_tracks:
        top_lines = [f"🏆 Хиты {artist}:"]
        for idx, item in enumerate(top_tracks, start=1):
            top_lines.append(f"{idx}. {item.get('name')}")
        await message.reply_text("\n".join(top_lines))


async def shutdown(application) -> None:
    await lastfm_client.close()


def main() -> None:
    application = ApplicationBuilder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(handle_mode_switch))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    application.post_shutdown.append(shutdown)

    logger.info("MelodyForge бот запущен. Ожидание событий...")
    application.run_polling(close_loop=False)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, SystemExit):
        logger.info("MelodyForge остановлен.")
