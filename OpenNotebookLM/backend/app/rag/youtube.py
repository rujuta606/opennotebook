import yt_dlp
import tempfile
import os
import urllib.parse as urlparse
from youtube_transcript_api import YouTubeTranscriptApi

def extract_video_id(url: str) -> str | None:
    """
    Extracts video ID from common YouTube URL formats.
    """
    try:
        parsed = urlparse.urlparse(url)
        if parsed.hostname in ('youtu.be', 'www.youtu.be'):
            # Format: https://youtu.be/QqRYCZenQuY?si=...
            return parsed.path.lstrip('/')
        if parsed.hostname in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
            if parsed.path == '/watch':
                p = urlparse.parse_qs(parsed.query)
                return p.get('v', [None])[0]
            if parsed.path.startswith(('/embed/', '/v/', '/shorts/')):
                # Format: https://www.youtube.com/embed/QqRYCZenQuY
                parts = parsed.path.split('/')
                if len(parts) >= 3:
                    return parts[2]
    except Exception as e:
        print(f"[YOUTUBE] Error parsing URL {url}: {e}")
    return None

def get_youtube_transcript(url: str) -> tuple[str, str]:
    """
    Fetches transcript from YouTube API, falling back to downloading
    and transcribing with Whisper if needed.
    Returns (transcript_text, video_title)
    """
    print(f"[YOUTUBE] Starting processing for: {url}")

    video_id = extract_video_id(url)
    if video_id:
        print(f"[YOUTUBE] Extracted video ID: {video_id}. Attempting transcript API fetch...")
        try:
            api = YouTubeTranscriptApi()
            try:
                fetched = api.fetch(video_id, languages=('en',))
            except Exception:
                fetched = list(api.list(video_id))[0].fetch()
            
            transcript_raw = fetched.to_raw_data()
            transcript = " ".join([t["text"] for t in transcript_raw])
            print(f"[YOUTUBE] Successfully retrieved transcript from API: {len(transcript)} characters.")

            # Get video title using yt-dlp metadata extraction without downloading media
            info = {}
            video_title = "YouTube Video"
            try:
                print(f"[YOUTUBE] Fetching video metadata with yt_dlp (skip_download=True)...")
                ydl_opts = {
                    "quiet": True,
                    "skip_download": True,
                    "noplaylist": True,
                    "extract_flat": True,
                }
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                    video_title = info.get("title", "YouTube Video")
            except Exception as me:
                print(f"[YOUTUBE] Warning: Failed to fetch metadata using yt_dlp: {me}. Using default title.")
                video_title = f"YouTube Video ({video_id})"

            # Get video metadata
            channel = info.get("channel", "Unknown Channel")
            duration = info.get("duration", 0)
            duration_mins = duration // 60 if duration else 0
            description = info.get("description", "")[:500]  # first 500 chars

            # Build rich context prefix
            metadata_prefix = f"""Video Title: {video_title}
Channel: {channel}
Duration: {duration_mins} minutes
Description: {description}

Transcript:
"""
            full_text = metadata_prefix + transcript
            return full_text, video_title
        except Exception as ae:
            print(f"[YOUTUBE] Transcript API failed: {ae}. Falling back to Whisper...")

    # Fallback to downloading audio and using Whisper
    print(f"[YOUTUBE] Using Whisper fallback for: {url}")
    with tempfile.TemporaryDirectory() as tmpdir:
        audio_path = os.path.join(tmpdir, "audio.mp3")

        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(tmpdir, "audio.%(ext)s"),
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
            "quiet": True,
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            video_title = info.get("title", "YouTube Video")
            # Find the actual downloaded file
            for f in os.listdir(tmpdir):
                if f.endswith(".mp3"):
                    audio_path = os.path.join(tmpdir, f)
                    break

        print(f"[YOUTUBE] Downloaded audio file for: {video_title}")
        print(f"[YOUTUBE] Transcribing audio with Whisper (this may take a while)...")

        # tiny.en is ~4x faster than small with near-identical English accuracy
        import whisper
        model = whisper.load_model("tiny.en")
        result = model.transcribe(
            audio_path,
            language="en",
            task="transcribe",
            verbose=False,
            fp16=False,                           # avoid warning on CPU-only containers
            condition_on_previous_text=True,
            temperature=0.0,
            compression_ratio_threshold=2.4,
            no_speech_threshold=0.6,
        )

        # Extract text from segments for better formatting
        if "segments" in result:
            segments_text = []
            for segment in result["segments"]:
                text = segment["text"].strip()
                if text:
                    segments_text.append(text)
            transcript = " ".join(segments_text)
        else:
            transcript = result["text"]

        # Get video metadata
        channel = info.get("channel", "Unknown Channel")
        duration = info.get("duration", 0)
        duration_mins = duration // 60 if duration else 0
        description = info.get("description", "")[:500]  # first 500 chars

        # Build rich context prefix
        metadata_prefix = f"""Video Title: {video_title}
Channel: {channel}
Duration: {duration_mins} minutes
Description: {description}

Transcript:
"""
        full_text = metadata_prefix + transcript

        print(f"[YOUTUBE] Whisper transcription complete. {len(transcript)} characters extracted.")
        return full_text, video_title

