// التخزين المحلي الكامل عبر IndexedDB (يعمل بدون إنترنت 100% ولا يرفع أي بيانات)
const DB_NAME = 'NasheedLocalDB';
const STORE_NAME = 'tracks';
let db = null;
let tracks = [];
let currentIndex = -1;
let onlyFavorites = false;
let lastFailedInput = '';

const audioEl = document.getElementById('audioEl');
const libraryList = document.getElementById('libraryList');
const searchResults = document.getElementById('searchResults');
const dlStatus = document.getElementById('dlStatus');
const fallbackBanner = document.getElementById('fallbackBanner');
const fallbackMsg = document.getElementById('fallbackMsg');

function openDB() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = (e) => {
      const database = e.target.result;
      if (!database.objectStoreNames.contains(STORE_NAME)) {
        database.createObjectStore(STORE_NAME, { keyPath: 'id' });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function loadTracks() {
  const tx = db.transaction(STORE_NAME, 'readonly');
  const store = tx.objectStore(STORE_NAME);
  return new Promise((resolve) => {
    const req = store.getAll();
    req.onsuccess = () => resolve(req.result || []);
  });
}

async function saveTrack(track) {
  const tx = db.transaction(STORE_NAME, 'readwrite');
  tx.objectStore(STORE_NAME).put(track);
  return new Promise((resolve) => {
    tx.oncomplete = () => resolve();
  });
}

async function deleteTrackById(id) {
  const tx = db.transaction(STORE_NAME, 'readwrite');
  tx.objectStore(STORE_NAME).delete(id);
  return new Promise((resolve) => {
    tx.oncomplete = () => resolve();
  });
}

function inferQueryFromInput(raw) {
  const text = (raw || '').trim();
  if (!text.startsWith('http://') && !text.startsWith('https://')) return text;
  try {
    const url = new URL(text);
    const parts = decodeURIComponent(url.pathname).split('/').filter(Boolean);
    const last = parts[parts.length - 1] || url.hostname;
    return last.replace(/\.[a-z0-9]{2,4}$/i, '').replace(/[-_]+/g, ' ').trim() || url.hostname;
  } catch {
    return text;
  }
}

function renderLibrary() {
  const q = document.getElementById('libSearch').value.trim().toLowerCase();
  const sort = document.getElementById('sortSelect').value;

  let filtered = tracks.filter((t) => {
    if (onlyFavorites && !t.favorite) return false;
    if (q && !t.title.toLowerCase().includes(q) && !t.artist.toLowerCase().includes(q)) return false;
    return true;
  });

  if (sort === 'name') filtered.sort((a, b) => a.title.localeCompare(b.title, 'ar'));
  else if (sort === 'fav') filtered.sort((a, b) => Number(b.favorite) - Number(a.favorite));
  else filtered.sort((a, b) => b.addedAt - a.addedAt);

  libraryList.innerHTML = '';
  filtered.forEach((t) => {
    const li = document.createElement('li');
    li.className = 'track-item';
    li.innerHTML = `
      <div class="meta">
        <strong>${t.favorite ? '★ ' : ''}${t.title}</strong>
        <span class="sub">${t.artist}</span>
      </div>
      <div>
        <button class="icon-btn play-btn">▶</button>
        <button class="icon-btn del-btn">🗑</button>
      </div>
    `;
    li.querySelector('.play-btn').onclick = () => playTrackById(t.id);
    li.querySelector('.del-btn').onclick = async () => {
      await deleteTrackById(t.id);
      tracks = await loadTracks();
      renderLibrary();
    };
    libraryList.appendChild(li);
  });
}

function playTrackById(id) {
  const idx = tracks.findIndex((t) => t.id === id);
  if (idx === -1) return;
  currentIndex = idx;
  const t = tracks[idx];
  const url = URL.createObjectURL(t.audioBlob);
  audioEl.src = url;
  audioEl.play();
  document.getElementById('playPauseBtn').textContent = '⏸';
  document.getElementById('playerTitle').textContent = t.title;
  document.getElementById('playerArtist').textContent = t.artist;
  document.getElementById('playerFavBtn').textContent = t.favorite ? '★' : '☆';

  // دعم أزرار التحكم في شاشة القفل والإشعارات (MediaSession API)
  if ('mediaSession' in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({
      title: t.title,
      artist: t.artist,
    });
    navigator.mediaSession.setActionHandler('play', () => audioEl.play());
    navigator.mediaSession.setActionHandler('pause', () => audioEl.pause());
    navigator.mediaSession.setActionHandler('previoustrack', () => playPrev());
    navigator.mediaSession.setActionHandler('nexttrack', () => playNext());
  }
}

function playNext() {
  if (!tracks.length) return;
  playTrackById(tracks[(currentIndex + 1) % tracks.length].id);
}

function playPrev() {
  if (!tracks.length) return;
  playTrackById(tracks[(currentIndex - 1 + tracks.length) % tracks.length].id);
}

async function importLocalFiles(fileList) {
  for (const file of fileList) {
    const track = {
      id: crypto.randomUUID ? crypto.randomUUID() : String(Date.now() + Math.random()),
      title: file.name.replace(/\.[^/.]+$/, ''),
      artist: 'ملف محلي',
      lyrics: '',
      favorite: false,
      addedAt: Date.now(),
      audioBlob: file,
    };
    await saveTrack(track);
  }
  tracks = await loadTracks();
  renderLibrary();
  switchTab('library');
}

async function searchOnline(query) {
  dlStatus.textContent = `جاري البحث عن "${query}"...`;
  fallbackBanner.classList.add('hidden');
  searchResults.innerHTML = '';

  try {
    // استخدام واجهة بحث مفتوحة لإرجاع نتائج صوتية ومقاطع معاينة/تنزيل
    const res = await fetch(`https://itunes.apple.com/search?term=${encodeURIComponent(query)}&media=music&limit=10`);
    if (!res.ok) throw new Error('تعذر الاتصال بخدمة البحث.');
    const data = await res.json();
    if (!data.results || !data.results.length) {
      showFallback('لم يتم العثور على نتائج مطابقة.', query);
      return;
    }
    dlStatus.textContent = `تم العثور على ${data.results.length} نتيجة. اضغط تنزيل للحفظ محلياً.`;
    data.results.forEach((item) => {
      if (!item.previewUrl) return;
      const li = document.createElement('li');
      li.className = 'track-item';
      li.innerHTML = `
        <div class="meta">
          <strong>${item.trackName}</strong>
          <span class="sub">${item.artistName}</span>
        </div>
        <button>تنزيل</button>
      `;
      li.querySelector('button').onclick = () => downloadToLocal(item.previewUrl, item.trackName, item.artistName);
      searchResults.appendChild(li);
    });
  } catch (err) {
    showFallback('تعذر البحث عبر الشبكة. تحقق من الإنترنت أو استورد ملفاً يدوياً.', query);
  }
}

async function downloadToLocal(url, title, artist) {
  dlStatus.textContent = `جاري تنزيل "${title}" وحفظه محلياً...`;
  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error('فشل التنزيل');
    const blob = await res.blob();
    await saveTrack({
      id: String(Date.now()),
      title,
      artist,
      lyrics: '',
      favorite: false,
      addedAt: Date.now(),
      audioBlob: blob,
    });
    tracks = await loadTracks();
    renderLibrary();
    dlStatus.textContent = `تم حفظ "${title}" في مكتبتك بنجاح!`;
  } catch {
    showFallback('تعذر تنزيل هذا الرابط مباشرة (قد يكون محمياً أو محظوراً).', title);
  }
}

function showFallback(reason, rawInput) {
  lastFailedInput = rawInput;
  const inferred = inferQueryFromInput(rawInput);
  fallbackMsg.textContent = `${reason} — الاسم المستنتج: "${inferred}"`;
  fallbackBanner.classList.remove('hidden');
  dlStatus.textContent = reason;
}

function switchTab(tabName) {
  document.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tabName));
  document.querySelectorAll('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === `tab-${tabName}`));
}

// استقبال الروابط أو النصوص المشاركة من تطبيقات أندرويد الأخرى (Share Intent)
window.handleSharedIntent = function (sharedText) {
  if (!sharedText) return;
  switchTab('search');
  document.getElementById('onlineInput').value = sharedText;
  const query = inferQueryFromInput(sharedText);
  searchOnline(query);
};

document.addEventListener('DOMContentLoaded', async () => {
  db = await openDB();
  tracks = await loadTracks();
  renderLibrary();

  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.onclick = () => switchTab(btn.dataset.tab);
  });

  document.getElementById('libSearch').oninput = renderLibrary;
  document.getElementById('sortSelect').onchange = renderLibrary;
  document.getElementById('favFilterBtn').onclick = (e) => {
    onlyFavorites = !onlyFavorites;
    e.target.classList.toggle('active', onlyFavorites);
    renderLibrary();
  };

  document.getElementById('fileImportInput').onchange = (e) => importLocalFiles(e.target.files);
  document.getElementById('fallbackImportInput').onchange = (e) => importLocalFiles(e.target.files);

  document.getElementById('searchBtn').onclick = () => {
    const val = document.getElementById('onlineInput').value.trim();
    if (!val) return;
    if (val.startsWith('http://') || val.startsWith('https://')) {
      downloadToLocal(val, inferQueryFromInput(val), 'رابط مباشر');
    } else {
      searchOnline(val);
    }
  };

  document.getElementById('fallbackSearchBtn').onclick = () => {
    const inferred = inferQueryFromInput(lastFailedInput);
    document.getElementById('onlineInput').value = inferred;
    searchOnline(inferred);
  };

  document.getElementById('playPauseBtn').onclick = () => {
    if (audioEl.paused) {
      audioEl.play();
      document.getElementById('playPauseBtn').textContent = '⏸';
    } else {
      audioEl.pause();
      document.getElementById('playPauseBtn').textContent = '▶';
    }
  };
  document.getElementById('nextBtn').onclick = playNext;
  document.getElementById('prevBtn').onclick = playPrev;

  audioEl.ontimeupdate = () => {
    if (!audioEl.duration) return;
    document.getElementById('seekBar').value = (audioEl.currentTime / audioEl.duration) * 100;
    const fmt = (s) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
    document.getElementById('timeDisplay').textContent = `${fmt(audioEl.currentTime)} / ${fmt(audioEl.duration)}`;
  };
  document.getElementById('seekBar').oninput = (e) => {
    if (audioEl.duration) audioEl.currentTime = (e.target.value / 100) * audioEl.duration;
  };

  document.getElementById('playerFavBtn').onclick = async () => {
    if (currentIndex === -1) return;
    tracks[currentIndex].favorite = !tracks[currentIndex].favorite;
    await saveTrack(tracks[currentIndex]);
    document.getElementById('playerFavBtn').textContent = tracks[currentIndex].favorite ? '★' : '☆';
    renderLibrary();
  };

  document.getElementById('playerEditBtn').onclick = () => {
    if (currentIndex === -1) return;
    const t = tracks[currentIndex];
    document.getElementById('editTitle').value = t.title;
    document.getElementById('editArtist').value = t.artist;
    document.getElementById('editLyrics').value = t.lyrics || '';
    document.getElementById('metaModal').classList.remove('hidden');
  };
  document.getElementById('closeMetaBtn').onclick = () => document.getElementById('metaModal').classList.add('hidden');
  document.getElementById('saveMetaBtn').onclick = async () => {
    if (currentIndex === -1) return;
    const t = tracks[currentIndex];
    t.title = document.getElementById('editTitle').value.trim() || t.title;
    t.artist = document.getElementById('editArtist').value.trim() || 'غير معروف';
    t.lyrics = document.getElementById('editLyrics').value;
    await saveTrack(t);
    document.getElementById('metaModal').classList.add('hidden');
    document.getElementById('playerTitle').textContent = t.title;
    document.getElementById('playerArtist').textContent = t.artist;
    renderLibrary();
  };
});
