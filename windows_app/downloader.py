import re
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

import requests
import yt_dlp


def infer_query_from_input(raw_input: str) -> str:
    """استنتاج اسم المقطع أو عبارة البحث من الرابط أو النص المدخل."""
    text = raw_input.strip()
    if not text.startswith(("http://", "https://")):
        return text

    parsed = urlparse(text)
    path = unquote(parsed.path)
    # إزالة الامتدادات والشرطات والرموز الشائعة في الروابط
    segments = [s for s in path.split("/") if s and s not in ("watch", "track", "song", "video", "shorts")]
    if segments:
        candidate = segments[-1]
        candidate = re.sub(r"\.[a-zA-Z0-9]{2,4}$", "", candidate)
        candidate = re.sub(r"[-_]+", " ", candidate)
        candidate = re.sub(r"\b[a-zA-Z0-9]{8,}\b", "", candidate).strip()
        if len(candidate) >= 3:
            return candidate
    return parsed.netloc.replace("www.", "")


def translate_error_to_arabic(error_msg: str) -> str:
    """ترجمة أخطاء الشبكة والحظر وDRM إلى رسائل عربية واضحة."""
    low = error_msg.lower()
    if "429" in low or "rate limit" in low or "too many requests" in low:
        return "تم تجاوز حد الطلبات المؤقت (Rate Limit). يمكنك استخدام البحث بالاسم أو الانتظار قليلاً."
    if "geo" in low or "country" in low or "not available in your country" in low:
        return "هذا المحتوى محجوب جغرافياً في منطقتك. جرب البحث عن نسخة بديلة بالاسم."
    if "drm" in low or "protected" in low or "encrypted" in low:
        return "هذا المصدر محمي بنظام DRM ولا يمكن تنزيله مباشرة. يمكنك البحث بالاسم أو استيراد ملف صوتي يدوياً."
    if "network" in low or "connection" in low or "timed out" in low or "resolve" in low:
        return "تعذر الاتصال بالشبكة. تحقق من اتصال الإنترنت أو استورد ملفاً صوتياً من جهازك."
    if "unsupported url" in low or "no video formats" in low or "not found" in low:
        return "لم يتم العثور على رابط صوتي مباشر في هذا العنوان. سنقوم باستنتاج الاسم والبحث عن بدائل."
    return f"تعذر استخراج الصوت مباشرة: {error_msg[:120]}"


class SmartMediaDownloader:
    """محرك البحث والتنزيل الذكي مع آلية البدائل التلقائية (Smart Fallback)."""

    def search_tracks(self, query: str, limit: int = 8) -> Tuple[List[Dict], Optional[str]]:
        """البحث المباشر داخل التطبيق بالاسم."""
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "skip_download": True,
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
                entries = info.get("entries", []) if info else []
                results = []
                for e in entries:
                    if not e:
                        continue
                    url = e.get("url") or e.get("webpage_url") or ""
                    if url and not url.startswith("http"):
                        url = f"https://www.youtube.com/watch?v={url}"
                    results.append({
                        "title": e.get("title", "بدون عنوان"),
                        "artist": e.get("uploader") or e.get("channel") or "غير معروف",
                        "duration": e.get("duration") or 0,
                        "url": url,
                        "thumbnail": e.get("thumbnail") or "",
                    })
                return results, None
        except Exception as exc:
            return [], translate_error_to_arabic(str(exc))

    def download_audio(self, url: str, target_dir: Path) -> Tuple[Optional[Dict], Optional[str]]:
        """تنزيل الصوت محلياً مع محاولة استخراج الغلاف والبيانات الوصفية."""
        target_dir.mkdir(parents=True, exist_ok=True)
        out_tmpl = str(target_dir / "%(title).80s_%(id)s.%(ext)s")

        # المحاولة الأولى: أفضل صيغة صوتية متاحة (M4A/MP3)
        ydl_opts = {
            "format": "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio/best",
            "outtmpl": out_tmpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "writethumbnail": False,
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if not info:
                    return None, "لم يتم العثور على بيانات للمقطع."
                file_path = ydl.prepare_filename(info)
                if not Path(file_path).exists():
                    # البحث عن الملف الفعلي في المجلد
                    vid_id = info.get("id", "")
                    matches = list(target_dir.glob(f"*{vid_id}*"))
                    if matches:
                        file_path = str(matches[0])

                cover_path = self._download_thumbnail(info.get("thumbnail"))
                return {
                    "audio_path": file_path,
                    "title": info.get("title", "مقطع صوتي"),
                    "artist": info.get("uploader") or info.get("artist") or "غير معروف",
                    "cover_path": cover_path,
                }, None
        except Exception as exc:
            return None, translate_error_to_arabic(str(exc))

    def _download_thumbnail(self, thumb_url: Optional[str]) -> Optional[str]:
        if not thumb_url:
            return None
        try:
            resp = requests.get(thumb_url, timeout=8)
            if resp.status_code == 200:
                tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".jpg")
                tmp.write(resp.content)
                tmp.close()
                return tmp.name
        except Exception:
            pass
        return None
