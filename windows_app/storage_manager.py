import json
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from mutagen import File as MutagenFile
from mutagen.id3 import APIC, ID3, TIT2, TPE1, USLT
from mutagen.mp4 import MP4, MP4Cover


class LocalStorageManager:
    """مدير التخزين المحلي للملفات الصوتية والصور والكلمات وقوائم التشغيل."""

    def __init__(self, base_dir: Optional[Path] = None):
        # مجلد محلي مخصص على جهاز المستخدم فقط (بدون أي سحابة)
        if base_dir is None:
            docs = Path.home() / "Documents" / "NasheedPlayerLibrary"
            self.base_dir = docs
        else:
            self.base_dir = Path(base_dir)

        self.audio_dir = self.base_dir / "audio"
        self.covers_dir = self.base_dir / "covers"
        self.lyrics_dir = self.base_dir / "lyrics"
        self.db_path = self.base_dir / "library.json"

        self._ensure_directories()
        self.data = self._load_db()

    def _ensure_directories(self) -> None:
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self.covers_dir.mkdir(parents=True, exist_ok=True)
        self.lyrics_dir.mkdir(parents=True, exist_ok=True)

    def _load_db(self) -> Dict:
        if self.db_path.exists():
            try:
                with open(self.db_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        return {"tracks": [], "playlists": {"المفضلة": []}}

    def save_db(self) -> None:
        with open(self.db_path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def get_tracks(self, search_query: str = "", sort_by: str = "date", only_favorites: bool = False) -> List[Dict]:
        tracks = list(self.data.get("tracks", []))
        if only_favorites:
            tracks = [t for t in tracks if t.get("favorite", False)]
        if search_query.strip():
            q = search_query.strip().lower()
            tracks = [
                t for t in tracks
                if q in t.get("title", "").lower() or q in t.get("artist", "").lower()
            ]
        if sort_by == "name":
            tracks.sort(key=lambda x: x.get("title", "").lower())
        elif sort_by == "favorite":
            tracks.sort(key=lambda x: (not x.get("favorite", False), x.get("title", "").lower()))
        else:
            tracks.sort(key=lambda x: x.get("added_at", ""), reverse=True)
        return tracks

    def add_track(
        self,
        audio_path: str,
        title: str,
        artist: str = "غير معروف",
        cover_path: Optional[str] = None,
        lyrics_text: str = "",
    ) -> Dict:
        track_id = str(uuid.uuid4())[:8]
        src = Path(audio_path)
        ext = src.suffix.lower() if src.suffix else ".mp3"
        safe_name = "".join(c for c in title if c.isalnum() or c in (" ", "-", "_")).strip() or track_id
        dest_audio = self.audio_dir / f"{safe_name}_{track_id}{ext}"

        if str(src.resolve()) != str(dest_audio.resolve()):
            shutil.copy2(src, dest_audio)

        dest_cover = ""
        if cover_path and Path(cover_path).exists():
            c_ext = Path(cover_path).suffix.lower() or ".jpg"
            c_dest = self.covers_dir / f"{track_id}{c_ext}"
            shutil.copy2(cover_path, c_dest)
            dest_cover = str(c_dest)
        else:
            # محاولة استخراج الغلاف من الملف الصوتي نفسه
            extracted = self._extract_embedded_cover(dest_audio, track_id)
            if extracted:
                dest_cover = extracted

        dest_lyrics = ""
        if lyrics_text.strip():
            l_dest = self.lyrics_dir / f"{track_id}.txt"
            l_dest.write_text(lyrics_text, encoding="utf-8")
            dest_lyrics = str(l_dest)

        track = {
            "id": track_id,
            "title": title.strip() or src.stem,
            "artist": artist.strip() or "غير معروف",
            "audio_path": str(dest_audio),
            "cover_path": dest_cover,
            "lyrics_path": dest_lyrics,
            "favorite": False,
            "added_at": datetime.now().isoformat(),
        }
        self.data["tracks"].append(track)
        self.save_db()
        return track

    def _extract_embedded_cover(self, audio_path: Path, track_id: str) -> str:
        try:
            audio = MutagenFile(str(audio_path))
            if audio is None:
                return ""
            if isinstance(audio, MP4):
                covr = audio.tags.get("covr") if audio.tags else None
                if covr:
                    c_dest = self.covers_dir / f"{track_id}.jpg"
                    c_dest.write_bytes(bytes(covr[0]))
                    return str(c_dest)
            elif hasattr(audio, "tags") and audio.tags:
                for tag in audio.tags.values():
                    if isinstance(tag, APIC):
                        c_dest = self.covers_dir / f"{track_id}.jpg"
                        c_dest.write_bytes(tag.data)
                        return str(c_dest)
        except Exception:
            pass
        return ""

    def toggle_favorite(self, track_id: str) -> bool:
        for t in self.data["tracks"]:
            if t["id"] == track_id:
                t["favorite"] = not t.get("favorite", False)
                self.save_db()
                return t["favorite"]
        return False

    def update_metadata(
        self,
        track_id: str,
        title: str,
        artist: str,
        lyrics_text: str,
        new_cover_path: Optional[str] = None,
    ) -> Optional[Dict]:
        for t in self.data["tracks"]:
            if t["id"] == track_id:
                t["title"] = title.strip() or t["title"]
                t["artist"] = artist.strip() or "غير معروف"

                if new_cover_path and Path(new_cover_path).exists():
                    c_ext = Path(new_cover_path).suffix.lower() or ".jpg"
                    c_dest = self.covers_dir / f"{track_id}{c_ext}"
                    shutil.copy2(new_cover_path, c_dest)
                    t["cover_path"] = str(c_dest)

                l_dest = Path(t["lyrics_path"]) if t.get("lyrics_path") else (self.lyrics_dir / f"{track_id}.txt")
                l_dest.write_text(lyrics_text, encoding="utf-8")
                t["lyrics_path"] = str(l_dest)

                self._write_audio_tags(Path(t["audio_path"]), t["title"], t["artist"], lyrics_text, t.get("cover_path", ""))
                self.save_db()
                return t
        return None

    def _write_audio_tags(self, audio_path: Path, title: str, artist: str, lyrics: str, cover_path: str) -> None:
        try:
            ext = audio_path.suffix.lower()
            if ext == ".mp3":
                try:
                    tags = ID3(str(audio_path))
                except Exception:
                    tags = ID3()
                tags["TIT2"] = TIT2(encoding=3, text=title)
                tags["TPE1"] = TPE1(encoding=3, text=artist)
                if lyrics:
                    tags["USLT"] = USLT(encoding=3, lang="ara", desc="", text=lyrics)
                if cover_path and Path(cover_path).exists():
                    tags["APIC"] = APIC(
                        encoding=3,
                        mime="image/jpeg",
                        type=3,
                        desc="Cover",
                        data=Path(cover_path).read_bytes(),
                    )
                tags.save(str(audio_path))
            elif ext in (".m4a", ".mp4"):
                audio = MP4(str(audio_path))
                audio["\xa9nam"] = [title]
                audio["\xa9ART"] = [artist]
                if lyrics:
                    audio["\xa9lyr"] = [lyrics]
                if cover_path and Path(cover_path).exists():
                    audio["covr"] = [MP4Cover(Path(cover_path).read_bytes(), imageformat=MP4Cover.FORMAT_JPEG)]
                audio.save()
        except Exception:
            pass

    def get_lyrics(self, track: Dict) -> str:
        l_path = track.get("lyrics_path", "")
        if l_path and Path(l_path).exists():
            try:
                return Path(l_path).read_text(encoding="utf-8")
            except OSError:
                return ""
        return ""

    def delete_track(self, track_id: str) -> None:
        remaining = []
        for t in self.data["tracks"]:
            if t["id"] == track_id:
                for key in ("audio_path", "cover_path", "lyrics_path"):
                    p = t.get(key, "")
                    if p and Path(p).exists():
                        try:
                            Path(p).unlink()
                        except OSError:
                            pass
            else:
                remaining.append(t)
        self.data["tracks"] = remaining
        for pl_tracks in self.data.get("playlists", {}).values():
            if track_id in pl_tracks:
                pl_tracks.remove(track_id)
        self.save_db()

    def get_playlists(self) -> Dict[str, List[str]]:
        return self.data.get("playlists", {})

    def create_playlist(self, name: str) -> None:
        name = name.strip()
        if name and name not in self.data["playlists"]:
            self.data["playlists"][name] = []
            self.save_db()

    def add_to_playlist(self, playlist_name: str, track_id: str) -> None:
        pl = self.data["playlists"].setdefault(playlist_name, [])
        if track_id not in pl:
            pl.append(track_id)
            self.save_db()
