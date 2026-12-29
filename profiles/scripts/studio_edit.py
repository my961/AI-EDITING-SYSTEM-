import argparse
import asyncio
import json
import os
import subprocess


async def synth_tts(text: str, voice: str, out_path: str) -> bool:
    if not text or not text.strip():
        return False
    try:
        import edge_tts

        comm = edge_tts.Communicate(text=text.strip(), voice=voice)
        await comm.save(out_path)
        return os.path.exists(out_path) and os.path.getsize(out_path) > 0
    except Exception as exc:
        print(f"[WARN] TTS skipped: {exc}")
        return False


def atempo_chain(speed: float) -> list[str]:
    if abs(speed - 1.0) < 1e-3:
        return []
    filters = []
    rem = speed
    while rem > 2.0:
        filters.append("atempo=2.0")
        rem /= 2.0
    while rem < 0.5:
        filters.append("atempo=0.5")
        rem /= 0.5
    filters.append(f"atempo={rem:.3f}")
    return filters


def esc_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--format", choices=["short", "long"], default="short")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    with open(args.profile, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    width, height = (1080, 1920) if args.format == "short" else (1920, 1080)
    os.makedirs("tmp", exist_ok=True)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)

    speed = float(cfg.get("speed", 1.0))

    v_filters = [
        f"scale={width}:{height}:force_original_aspect_ratio=increase",
        f"crop={width}:{height}",
        "setsar=1",
    ]

    if cfg.get("mirror", False):
        v_filters.append("hflip")

    eq_parts = []
    brightness = float(cfg.get("brightness", 0.0))
    contrast = float(cfg.get("contrast", 1.0))
    saturation = float(cfg.get("saturation", 1.0))
    if brightness != 0.0:
        eq_parts.append(f"brightness={brightness}")
    if contrast != 1.0:
        eq_parts.append(f"contrast={contrast}")
    if saturation != 1.0:
        eq_parts.append(f"saturation={saturation}")
    if eq_parts:
        v_filters.append("eq=" + ":".join(eq_parts))

    wm = cfg.get("watermark_box")
    if isinstance(wm, dict):
        v_filters.append(
            f"delogo=x={wm['x']}:y={wm['y']}:w={wm['w']}:h={wm['h']}:show=0"
        )
        if wm.get("label"):
            label = esc_drawtext(str(wm["label"]))
            v_filters.append(
                f"drawtext=text='{label}':x={int(wm['x'])+8}:y={int(wm['y'])+18}:"
                f"fontsize=26:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=8"
            )

    if abs(speed - 1.0) >= 1e-3:
        v_filters.append(f"setpts=PTS/{speed}")

    inputs = ["-i", args.input]
    filter_parts = [f"[0:v]{','.join(v_filters)}[v0]"]
    current_v = "[v0]"

    idx = 1
    for i, sc in enumerate(cfg.get("scenes", [])):
        if not os.path.exists(sc["file"]):
            print(f"[WARN] Scene missing, skipped: {sc['file']}")
            continue
        inputs.extend(["-i", sc["file"]])
        ext = os.path.splitext(sc["file"])[1].lower()
        if ext in {".png", ".jpg", ".jpeg", ".webp"}:
            s_filter = (
                f"[{idx}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1,loop=loop=-1:size=1:start=0,setpts=PTS-STARTPTS[s{i}]"
            )
        else:
            s_filter = (
                f"[{idx}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1,setpts=PTS-STARTPTS[s{i}]"
            )
        filter_parts.append(s_filter)
        next_v = f"[vout{i}]"
        filter_parts.append(
            f"{current_v}[s{i}]overlay=0:0:enable='between(t,{sc['start']},{sc['end']})'{next_v}"
        )
        current_v = next_v
        idx += 1

    tts_path = "tmp/voice.mp3"
    has_tts = asyncio.run(
        synth_tts(
            cfg.get("tts_text", ""),
            cfg.get("tts_voice", "en-US-GuyNeural"),
            tts_path,
        )
    )

    audio_map = ["-map", "0:a?"]
    bgm = cfg.get("bgm")
    has_bgm = bool(bgm and os.path.exists(bgm))

    if has_tts:
        inputs.extend(["-i", tts_path])
        a_chain = ["aresample=44100"] + atempo_chain(speed)
        filter_parts.append(f"[{idx}:a]{','.join(a_chain)}[voice]")
        idx += 1

        if has_bgm:
            inputs.extend(["-stream_loop", "-1", "-i", bgm])
            vol = float(cfg.get("bgm_volume", 0.12))
            filter_parts.append(f"[{idx}:a]volume={vol}[bgm]")
            filter_parts.append(
                "[voice][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
            )
            audio_map = ["-map", "[aout]"]
        else:
            audio_map = ["-map", "[voice]"]
    elif has_bgm:
        inputs.extend(["-stream_loop", "-1", "-i", bgm])
        vol = float(cfg.get("bgm_volume", 0.12))
        a_chain = atempo_chain(speed)
        src_a = "[0:a]"
        if a_chain:
            filter_parts.append(f"[0:a]{','.join(a_chain)}[orig_a]")
            src_a = "[orig_a]"
        filter_parts.append(f"[{idx}:a]volume={vol}[bgm]")
        filter_parts.append(
            f"{src_a}[bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
        )
        audio_map = ["-map", "[aout]"]

    cmd = [
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        current_v,
        *audio_map,
        "-map_metadata",
        "-1",
        "-c:v",
        "libx264",
        "-crf",
        "21",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        args.output,
    ]
    subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
