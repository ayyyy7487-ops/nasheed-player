import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QThread, Qt, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from downloader import SmartMediaDownloader, infer_query_from_input
from storage_manager import LocalStorageManager


class SearchWorker(QThread):
    finished = Signal(list, str)

    def __init__(self, downloader: SmartMediaDownloader, query: str):
        super().__init__()
        self.downloader = downloader
        self.query = query

    def run(self):
        results, err = self.downloader.search_tracks(self.query)
        self.finished.emit(results, err or "")


class DownloadWorker(QThread):
    finished = Signal(dict, str, str)

    def __init__(self, downloader: SmartMediaDownloader, url: str, temp_dir: Path):
        super().__init__()
        self.downloader = downloader
        self.url = url
        self.temp_dir = temp_dir

    def run(self):
        data, err = self.downloader.download_audio(self.url, self.temp_dir)
        self.finished.emit(data or {}, err or "", self.url)


class MetadataDialog(QDialog):
    """نافذة تعديل البيانات الوصفية والغلاف والكلمات محلياً."""

    def __init__(self, track: Dict, lyrics: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("تعديل بيانات المقطع")
        self.setMinimumWidth(420)
        self.new_cover_path: Optional[str] = None

        layout = QFormLayout(self)
        self.title_edit = QLineEdit(track.get("title", ""))
        self.artist_edit = QLineEdit(track.get("artist", ""))
        self.lyrics_edit = QTextEdit(lyrics)
        self.lyrics_edit.setPlaceholderText("أدخل كلمات النشيد أو صيغة LRC هنا...")

        self.cover_btn = QPushButton("اختيار صورة غلاف جديدة...")
        self.cover_btn.clicked.connect(self._pick_cover)

        layout.addRow("العنوان:", self.title_edit)
        layout.addRow("المنشد / الفنان:", self.artist_edit)
        layout.addRow("صورة الغلاف:", self.cover_btn)
        layout.addRow("الكلمات (TXT / LRC):", self.lyrics_edit)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("حفظ")
        buttons.button(QDialogButtonBox.Cancel).setText("إلغاء")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def _pick_cover(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "اختر صورة الغلاف", "", "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self.new_cover_path = path
            self.cover_btn.setText(f"تم اختيار: {Path(path).name}")


class NasheedPlayerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("مشغل الأناشيد والصوتيات المحلي")
        self.resize(1050, 700)

        self.storage = LocalStorageManager()
        self.downloader = SmartMediaDownloader()
        self.temp_dir = Path(tempfile.gettempdir()) / "nasheed_dl_tmp"

        self.player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.player.setAudioOutput(self.audio_output)
        self.audio_output.setVolume(0.8)

        self.current_tracks: List[Dict] = []
        self.current_index: int = -1
        self.search_results: List[Dict] = []
        self.last_failed_input: str = ""

        self._setup_ui()
        self._connect_signals()
        self._refresh_library()
        self._apply_styles()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)

        self.tabs = QTabWidget()
        main_layout.addWidget(self.tabs)

        # --- تبويب المكتبة المحلية والمشغل ---
        lib_tab = QWidget()
        lib_layout = QVBoxLayout(lib_tab)

        filter_bar = QHBoxLayout()
        self.lib_search = QLineEdit()
        self.lib_search.setPlaceholderText("ابحث في مكتبتك المحلية...")
        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["الأحدث إضافة", "الاسم (أ-ي)", "المفضلة أولاً"])
        self.fav_only_btn = QPushButton("المفضلة فقط")
        self.fav_only_btn.setCheckable(True)
        self.import_btn = QPushButton("استيراد ملف صوتي")
        self.playlist_combo = QComboBox()
        self.playlist_combo.addItem("كل المقاطع")

        filter_bar.addWidget(self.lib_search, 3)
        filter_bar.addWidget(self.sort_combo, 1)
        filter_bar.addWidget(self.fav_only_btn)
        filter_bar.addWidget(self.playlist_combo, 1)
        filter_bar.addWidget(self.import_btn)
        lib_layout.addLayout(filter_bar)

        splitter = QSplitter(Qt.Horizontal)

        # قائمة المقاطع المحلية
        self.lib_list = QListWidget()
        splitter.addWidget(self.lib_list)

        # لوحة التفاصيل (الغلاف + الكلمات + أزرار التعديل)
        details_panel = QWidget()
        details_layout = QVBoxLayout(details_panel)
        self.cover_label = QLabel("لا يوجد غلاف")
        self.cover_label.setAlignment(Qt.AlignCenter)
        self.cover_label.setFixedSize(220, 220)
        self.cover_label.setStyleSheet("border: 1px solid #444; border-radius: 10px; background: #1e1e2e;")

        self.track_info_label = QLabel("اختر مقطعاً للتشغيل")
        self.track_info_label.setWordWrap(True)
        self.track_info_label.setStyleSheet("font-size: 15px; font-weight: bold;")

        meta_btns = QHBoxLayout()
        self.fav_btn = QPushButton("☆ مفضلة")
        self.edit_meta_btn = QPushButton("تعديل البيانات والكلمات")
        self.delete_btn = QPushButton("حذف")
        meta_btns.addWidget(self.fav_btn)
        meta_btns.addWidget(self.edit_meta_btn)
        meta_btns.addWidget(self.delete_btn)

        self.lyrics_view = QTextEdit()
        self.lyrics_view.setReadOnly(True)
        self.lyrics_view.setPlaceholderText("كلمات المقطع ستظهر هنا...")

        details_layout.addWidget(self.cover_label, alignment=Qt.AlignCenter)
        details_layout.addWidget(self.track_info_label)
        details_layout.addLayout(meta_btns)
        details_layout.addWidget(self.lyrics_view)
        splitter.addWidget(details_panel)
        splitter.setSizes([600, 350])
        lib_layout.addWidget(splitter)

        self.tabs.addTab(lib_tab, "المكتبة المحلية (بدون إنترنت)")

        # --- تبويب البحث والتنزيل الذكي ---
        dl_tab = QWidget()
        dl_layout = QVBoxLayout(dl_tab)

        search_bar = QHBoxLayout()
        self.online_input = QLineEdit()
        self.online_input.setPlaceholderText("اكتب اسم النشيد للبحث أو الصق رابطاً مباشراً...")
        self.search_btn = QPushButton("بحث / تنزيل")
        search_bar.addWidget(self.online_input, 4)
        search_bar.addWidget(self.search_btn, 1)
        dl_layout.addLayout(search_bar)

        # شريط البديل الذكي (Smart Fallback Banner)
        self.fallback_box = QWidget()
        fb_layout = QHBoxLayout(self.fallback_box)
        self.fallback_label = QLabel("")
        self.fallback_label.setWordWrap(True)
        self.fallback_search_btn = QPushButton("بحث بالاسم المستنتج")
        self.fallback_import_btn = QPushButton("استيراد ملف يدوياً")
        fb_layout.addWidget(self.fallback_label, 3)
        fb_layout.addWidget(self.fallback_search_btn)
        fb_layout.addWidget(self.fallback_import_btn)
        self.fallback_box.setVisible(False)
        self.fallback_box.setStyleSheet("background: #3b2626; border: 1px solid #a84444; border-radius: 6px; padding: 6px;")
        dl_layout.addWidget(self.fallback_box)

        self.search_results_list = QListWidget()
        dl_layout.addWidget(self.search_results_list)

        self.dl_status_label = QLabel("جاهز للبحث والتنزيل المحلي.")
        dl_layout.addWidget(self.dl_status_label)

        self.tabs.addTab(dl_tab, "البحث والتنزيل")

        # --- شريط التحكم بالمشغل السفلي ---
        player_bar = QVBoxLayout()
        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 0)

        controls = QHBoxLayout()
        self.prev_btn = QPushButton("السابق ⏮")
        self.play_btn = QPushButton("▶ تشغيل")
        self.next_btn = QPushButton("⏭ التالي")
        self.time_label = QLabel("00:00 / 00:00")
        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(80)
        self.vol_slider.setFixedWidth(110)

        controls.addWidget(self.prev_btn)
        controls.addWidget(self.play_btn)
        controls.addWidget(self.next_btn)
        controls.addWidget(self.time_label)
        controls.addStretch()
        controls.addWidget(QLabel("الصوت:"))
        controls.addWidget(self.vol_slider)

        player_bar.addWidget(self.seek_slider)
        player_bar.addLayout(controls)
        main_layout.addLayout(player_bar)

    def _connect_signals(self):
        self.lib_search.textChanged.connect(self._refresh_library)
        self.sort_combo.currentIndexChanged.connect(self._refresh_library)
        self.fav_only_btn.toggled.connect(self._refresh_library)
        self.import_btn.clicked.connect(self._import_local_file)
        self.lib_list.itemDoubleClicked.connect(self._play_selected_item)

        self.fav_btn.clicked.connect(self._toggle_current_favorite)
        self.edit_meta_btn.clicked.connect(self._edit_current_metadata)
        self.delete_btn.clicked.connect(self._delete_current_track)

        self.search_btn.clicked.connect(self._handle_online_action)
        self.online_input.returnPressed.connect(self._handle_online_action)
        self.search_results_list.itemDoubleClicked.connect(self._download_selected_result)
        self.fallback_search_btn.clicked.connect(self._run_fallback_search)
        self.fallback_import_btn.clicked.connect(self._import_local_file)

        self.play_btn.clicked.connect(self._toggle_play_pause)
        self.next_btn.clicked.connect(self._play_next)
        self.prev_btn.clicked.connect(self._play_prev)
        self.seek_slider.sliderMoved.connect(self.player.setPosition)
        self.vol_slider.valueChanged.connect(lambda v: self.audio_output.setVolume(v / 100.0))

        self.player.positionChanged.connect(self._on_position_changed)
        self.player.durationChanged.connect(self._on_duration_changed)

    def _refresh_library(self):
        sort_map = {0: "date", 1: "name", 2: "favorite"}
        sort_by = sort_map.get(self.sort_combo.currentIndex(), "date")
        self.current_tracks = self.storage.get_tracks(
            search_query=self.lib_search.text(),
            sort_by=sort_by,
            only_favorites=self.fav_only_btn.isChecked(),
        )
        self.lib_list.clear()
        for t in self.current_tracks:
            star = "★ " if t.get("favorite") else ""
            item = QListWidgetItem(f"{star}{t['title']} — {t['artist']}")
            item.setData(Qt.UserRole, t["id"])
            self.lib_list.addItem(item)

    def _import_local_file(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "استيراد ملفات صوتية", "", "Audio Files (*.mp3 *.m4a *.wav *.ogg)"
        )
        for f in files:
            p = Path(f)
            self.storage.add_track(str(p), title=p.stem)
        if files:
            self._refresh_library()
            self.tabs.setCurrentIndex(0)
            QMessageBox.information(self, "تم الاستيراد", f"تمت إضافة {len(files)} مقطعاً إلى مكتبتك المحلية.")

    def _play_selected_item(self, item: QListWidgetItem):
        tid = item.data(Qt.UserRole)
        for idx, t in enumerate(self.current_tracks):
            if t["id"] == tid:
                self._play_index(idx)
                break

    def _play_index(self, idx: int):
        if not (0 <= idx < len(self.current_tracks)):
            return
        self.current_index = idx
        track = self.current_tracks[idx]
        audio_path = Path(track["audio_path"])
        if not audio_path.exists():
            QMessageBox.warning(self, "ملف مفقود", "لم يتم العثور على الملف الصوتي في المجلد المحلي.")
            return

        self.player.setSource(QUrl.fromLocalFile(str(audio_path)))
        self.player.play()
        self.play_btn.setText("⏸ إيقاف مؤقت")
        self.track_info_label.setText(f"{track['title']}\n{track['artist']}")
        self.fav_btn.setText("★ في المفضلة" if track.get("favorite") else "☆ مفضلة")
        self.lyrics_view.setPlainText(self.storage.get_lyrics(track))

        c_path = track.get("cover_path", "")
        if c_path and Path(c_path).exists():
            pix = QPixmap(c_path).scaled(220, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.cover_label.setPixmap(pix)
        else:
            self.cover_label.clear()
            self.cover_label.setText("لا يوجد غلاف")

    def _toggle_play_pause(self):
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
            self.play_btn.setText("▶ تشغيل")
        else:
            if self.current_index == -1 and self.current_tracks:
                self._play_index(0)
            else:
                self.player.play()
                self.play_btn.setText("⏸ إيقاف مؤقت")

    def _play_next(self):
        if self.current_tracks:
            self._play_index((self.current_index + 1) % len(self.current_tracks))

    def _play_prev(self):
        if self.current_tracks:
            self._play_index((self.current_index - 1) % len(self.current_tracks))

    def _on_position_changed(self, pos: int):
        self.seek_slider.setValue(pos)
        self._update_time_label(pos, self.player.duration())

    def _on_duration_changed(self, dur: int):
        self.seek_slider.setRange(0, dur)
        self._update_time_label(self.player.position(), dur)

    def _update_time_label(self, pos: int, dur: int):
        def fmt(ms: int) -> str:
            s = ms // 1000
            return f"{s // 60:02d}:{s % 60:02d}"
        self.time_label.setText(f"{fmt(pos)} / {fmt(dur)}")

    def _toggle_current_favorite(self):
        if 0 <= self.current_index < len(self.current_tracks):
            t = self.current_tracks[self.current_index]
            is_fav = self.storage.toggle_favorite(t["id"])
            self.fav_btn.setText("★ في المفضلة" if is_fav else "☆ مفضلة")
            self._refresh_library()

    def _edit_current_metadata(self):
        if not (0 <= self.current_index < len(self.current_tracks)):
            return
        t = self.current_tracks[self.current_index]
        dlg = MetadataDialog(t, self.storage.get_lyrics(t), self)
        if dlg.exec() == QDialog.Accepted:
            updated = self.storage.update_metadata(
                t["id"],
                dlg.title_edit.text(),
                dlg.artist_edit.text(),
                dlg.lyrics_edit.toPlainText(),
                dlg.new_cover_path,
            )
            if updated:
                self._refresh_library()
                self._play_index(self.current_index)

    def _delete_current_track(self):
        if not (0 <= self.current_index < len(self.current_tracks)):
            return
        t = self.current_tracks[self.current_index]
        reply = QMessageBox.question(self, "تأكيد الحذف", f"هل تريد حذف '{t['title']}' من جهازك؟")
        if reply == QMessageBox.Yes:
            self.player.stop()
            self.storage.delete_track(t["id"])
            self.current_index = -1
            self._refresh_library()

    def _handle_online_action(self):
        text = self.online_input.text().strip()
        if not text:
            return
        self.fallback_box.setVisible(False)
        self.last_failed_input = text

        if text.startswith(("http://", "https://")):
            self.dl_status_label.setText("جاري محاولة استخراج وتنزيل الصوت من الرابط...")
            self.dl_worker = DownloadWorker(self.downloader, text, self.temp_dir)
            self.dl_worker.finished.connect(self._on_download_finished)
            self.dl_worker.start()
        else:
            self._start_search(text)

    def _start_search(self, query: str):
        self.dl_status_label.setText(f"جاري البحث عن: {query} ...")
        self.search_worker = SearchWorker(self.downloader, query)
        self.search_worker.finished.connect(self._on_search_finished)
        self.search_worker.start()

    def _on_search_finished(self, results: List[Dict], err: str):
        self.search_results = results
        self.search_results_list.clear()
        if err:
            self.dl_status_label.setText(err)
            self._show_fallback(err, self.last_failed_input)
            return
        if not results:
            self.dl_status_label.setText("لم يتم العثور على نتائج مطابقة.")
            return
        for r in results:
            dur = f"{r['duration'] // 60}:{r['duration'] % 60:02d}" if r["duration"] else "--:--"
            item = QListWidgetItem(f"{r['title']} — {r['artist']} ({dur})  [انقر مرتين للتنزيل]")
            self.search_results_list.addItem(item)
        self.dl_status_label.setText(f"تم العثور على {len(results)} نتيجة. انقر مرتين على أي نتيجة لتنزيلها محلياً.")

    def _download_selected_result(self, item: QListWidgetItem):
        row = self.search_results_list.row(item)
        if not (0 <= row < len(self.search_results)):
            return
        url = self.search_results[row]["url"]
        self.last_failed_input = self.search_results[row]["title"]
        self.dl_status_label.setText("جاري التنزيل والحفظ محلياً...")
        self.dl_worker = DownloadWorker(self.downloader, url, self.temp_dir)
        self.dl_worker.finished.connect(self._on_download_finished)
        self.dl_worker.start()

    def _on_download_finished(self, data: Dict, err: str, _url: str):
        if err or not data:
            self.dl_status_label.setText(err or "فشل التنزيل.")
            self._show_fallback(err or "تعذر استخراج الصوت من هذا الرابط.", self.last_failed_input)
            return

        self.storage.add_track(
            audio_path=data["audio_path"],
            title=data["title"],
            artist=data["artist"],
            cover_path=data.get("cover_path"),
        )
        self._refresh_library()
        self.dl_status_label.setText(f"تم حفظ '{data['title']}' في مكتبتك المحلية بنجاح!")
        self.tabs.setCurrentIndex(0)

    def _show_fallback(self, reason: str, raw_input: str):
        inferred = infer_query_from_input(raw_input)
        self.fallback_label.setText(f"{reason}\nالاسم المستنتج للبحث البديل: «{inferred}»")
        self.fallback_box.setVisible(True)

    def _run_fallback_search(self):
        inferred = infer_query_from_input(self.last_failed_input)
        self.fallback_box.setVisible(False)
        self.online_input.setText(inferred)
        self._start_search(inferred)

    def _apply_styles(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background-color: #161622; color: #eaeaf2; font-family: 'Segoe UI', Tahoma; font-size: 13px; }
            QLineEdit, QTextEdit, QComboBox, QListWidget {
                background-color: #222233; border: 1px solid #383850; border-radius: 6px; padding: 6px; color: #ffffff;
            }
            QPushButton {
                background-color: #2d6a4f; color: white; border: none; border-radius: 6px; padding: 7px 14px; font-weight: bold;
            }
            QPushButton:hover { background-color: #40916c; }
            QPushButton:checked { background-color: #d97706; }
            QTabWidget::pane { border: 1px solid #383850; }
            QTabBar::tab { background: #222233; padding: 8px 16px; margin-left: 2px; border-top-left-radius: 6px; border-top-right-radius: 6px; }
            QTabBar::tab:selected { background: #2d6a4f; }
        """)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setLayoutDirection(Qt.RightToLeft)
    window = NasheedPlayerWindow()
    window.show()
    sys.exit(app.exec())
