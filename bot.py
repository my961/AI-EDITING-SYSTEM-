import os
import subprocess
import tempfile
from pathlib import Path
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
PENDING: dict[int, str] = {}

PRESETS = {
    "reels_9x16": {
        "label": "Reels/Shorts 9:16 (Blur+Mirror+Color)",
        "vf": (
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=24[bg];"
            "[0:v]scale=1080:-2:force_original_aspect_ratio=decrease,hflip,"
            "eq=brightness=0.02:contrast=1.08:saturation=1.15[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]"
        ),
        "af": "loudnorm=I=-16:TP=-1.5:LRA=11",
        "crf": "23",
    },
    "long_16x9": {
        "label": "YT Long 16:9 (Pillar+Color)",
        "vf": (
            "[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,gblur=sigma=24[bg];"
            "[0:v]scale=-2:1080:force_original_aspect_ratio=decrease,"
            "eq=brightness=0.01:contrast=1.06:saturation=1.12[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]"
        ),
        "af": "loudnorm=I=-16:TP=-1.5:LRA=11",
        "crf": "23",
    },
    "remix_safe": {
        "label": "Remix (Mirror+Color+Tempo)",
        "vf": (
            "[0:v]setpts=0.95*PTS,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=26[bg];"
            "[0:v]setpts=0.95*PTS,scale=1080:-2:force_original_aspect_ratio=decrease,hflip,"
            "eq=brightness=0.02:contrast=1.10:saturation=1.18:gamma=1.03[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]"
        ),
        "af": "atempo=1.05,loudnorm=I=-16:TP=-1.5:LRA=11",
        "crf": "24",
    },
    "shrink_720": {
        "label": "Compress 720p (Size Reduce)",
        "vf": "scale=-2:720:force_original_aspect_ratio=decrease,eq=contrast=1.05:saturation=1.08,format=yuv420p[v]",
        "af": "loudnorm=I=-16:TP=-1.5:LRA=11",
        "crf": "29",
    },
}


def render_video(src: str, dst: str, key: str) -> None:
    p = PRESETS[key]
    cmd = [
        "ffmpeg", "-y", "-i", src,
        "-filter_complex", p["vf"],
        "-map", "[v]", "-map", "0:a?",
        "-af", p["af"],
        "-c:v", "libx264", "-preset", "veryfast", "-crf", p["crf"],
        "-c:a", "aac", "-b:a", "96k" if key == "shrink_720" else "128k",
        "-movflags", "+faststart",
        dst,
    ]
    subprocess.run(cmd, check=True)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("ቪዲዮ ላክ (<=20MB) እና ከታች preset ምረጥ።")


async def on_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    att = update.message.video or update.message.document
    if not att:
        return
    PENDING[update.effective_user.id] = att.file_id
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("Reels 9:16", callback_data="reels_9x16"),
            InlineKeyboardButton("Long 16:9", callback_data="long_16x9"),
        ],
        [
            InlineKeyboardButton("Remix", callback_data="remix_safe"),
            InlineKeyboardButton("Compress 720p", callback_data="shrink_720"),
        ],
    ])
    await update.message.reply_text("Preset ምረጥ:", reply_markup=kb)


async def on_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    file_id = PENDING.get(q.from_user.id)
    if not file_id:
        await q.edit_message_text("መጀመሪያ ቪዲዮ ላክ።")
        return

    key = q.data
    await q.edit_message_text(f"እየሰራሁ ነው: {PRESETS[key]['label']}...")
    with tempfile.TemporaryDirectory() as d:
        src, dst = str(Path(d) / "in.mp4"), str(Path(d) / "out.mp4")
        try:
            tg_file = await context.bot.get_file(file_id)
            await tg_file.download_to_drive(src)
            render_video(src, dst, key)
            with open(dst, "rb") as f:
                await q.message.reply_video(video=f, caption=PRESETS[key]["label"], supports_streaming=True)
        except Exception as e:
            await q.message.reply_text(f"ስህተት: {e}")


def main() -> None:
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.VIDEO | filters.Document.VIDEO, on_video))
    app.add_handler(CallbackQueryHandler(on_choice))
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
