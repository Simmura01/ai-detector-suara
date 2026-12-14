# Panduan Lengkap: Backend Ringan (Praat + PythonAnywhere), Web (GitHub Pages) & Mobile App (Capacitor)

Panduan ini disusun khusus untuk **GuardiVoice** agar satu sumber kode dapat berjalan di **3 platform sekaligus**:
1. **Backend API Super Ringan** di **PythonAnywhere (Free Tier)** menggunakan mesin **Praat (`praat-parselmouth`)** — tanpa `librosa`, `numba`, atau `llvmlite` yang berat.
2. **Website Online** melalui **GitHub Pages** (folder `/docs`).
3. **Aplikasi Android (APK)** menggunakan **Capacitor** dari folder `/docs` yang sama.

---

## Arsitektur Sistem

```
  [ Web Browser (GitHub Pages) ] ──┐
                                   ├──► HTTPS POST /predict ──► [ PythonAnywhere ]
  [ App Android (Capacitor)    ] ──┘                            FastAPI + a2wsgi + Praat
                                                                (models/detector_rules.json)
```

> **Penting:** File `docs/js/api.js` sudah diatur agar **mendeteksi otomatis**:
> - Jika dibuka di browser PC lokal dengan port (misal `http://localhost:3000`) → memanggil `http://localhost:8000`
> - Jika dibuka di **GitHub Pages** atau di dalam **Aplikasi Android Capacitor** → otomatis memanggil `https://simmura.pythonanywhere.com`

---

## BAGIAN 1 — Push Perubahan Ringan ke GitHub

Sebelum update PythonAnywhere, kirim perubahan terbaru ke GitHub dari PowerShell di komputer Anda:

```powershell
cd "C:\Jasim\BKI\ai detection\ai-detector-suara"
git status
git add audio_pipeline.py main.py train_model.py requirements_deploy.txt .gitignore capacitor.config.json package.json docs/index.html docs/js/api.js PANDUAN_DEPLOY_DAN_CAPACITOR.md
git commit -m "Optimize backend with Praat lightweight engine and Capacitor support"
git push origin main
```

---

## BAGIAN 2 — Deploy Backend Praat di PythonAnywhere (Bebas Disk Quota Exceeded)

Sebelumnya PythonAnywhere gagal (`Errno 122: Disk quota exceeded`) karena 2 hal:
1. `librosa` mengunduh `numba` + `llvmlite` (>150 MB).
2. `venv` menduplikasi `numpy`, `fastapi`, `scikit-learn` yang sebenarnya sudah ter-install di sistem PythonAnywhere.

Dengan versi **Praat ringan**, Anda **tidak perlu `venv`** dan hanya butuh sekitar **~15–25 MB** saja!

### Langkah 2.1 — Bersihkan Sisa `venv` & Cache Lama di PythonAnywhere
Buka **PythonAnywhere → Consoles → Bash**, lalu jalankan:

```bash
rm -rf ~/ai-detector-suara/ai-detector-suara/venv
rm -rf ~/.cache/pip
pip cache purge
```

### Langkah 2.2 — Ambil Kode Terbaru dari GitHub
```bash
cd ~/ai-detector-suara/ai-detector-suara
git pull origin main
```

*(Jika muncul konflik atau Anda belum pernah clone di folder tunggal, bisa jalankan `git fetch --all && git reset --hard origin/main`.)*

### Langkah 2.3 — Install Paket Super Ringan (Hanya 3 Paket!)
PythonAnywhere Python 3.13 sudah menyediakan `numpy` dan `fastapi`. Install hanya paket tambahannya dengan `--user`:

```bash
pip install --user --no-cache-dir praat-parselmouth python-multipart a2wsgi
```

Verifikasi berhasil tanpa error kuota disk:
```bash
python3.13 -c "import parselmouth, fastapi, a2wsgi; print('Praat & FastAPI Siap!')"
```

Cek sisa pemakaian disk Anda (harus jauh di bawah 512 MB):
```bash
du -sh ~ ~/.local
```

### Langkah 2.4 — Kosongkan Kolom Virtualenv di Tab Web
1. Buka tab **Web** di PythonAnywhere.
2. Scroll ke bagian **Virtualenv**.
3. Jika masih ada isi `/home/simmura/.../venv`, **hapus hingga kosong** dan simpan (karena `venv` sudah dihapus agar hemat disk).

### Langkah 2.5 — Update File WSGI Configuration
Masih di tab **Web** → bagian **Code** → klik **WSGI configuration file** (`/var/www/simmura_pythonanywhere_com_wsgi.py`).

**Hapus semua isinya**, ganti dengan kode berikut:

```python
import sys
import os
import site

# Arahkan ke packages --user Python 3.13
site.addsitedir('/home/simmura/.local/lib/python3.13/site-packages')

# Path folder project Anda
path = '/home/simmura/ai-detector-suara/ai-detector-suara'
if path not in sys.path:
    sys.path.insert(0, path)

os.chdir(path)

# Paksa mode ringan Praat (hemat RAM & CPU) dan batasi durasi audio 20 detik
os.environ['AUDIO_ENGINE'] = 'praat'
os.environ['MAX_AUDIO_SECONDS'] = '20'

from a2wsgi import ASGIMiddleware
from main import app

application = ASGIMiddleware(app)
```

Klik **Save** (kanan atas editor).

### Langkah 2.6 — Reload & Uji Backend
1. Kembali ke tab **Web** → klik tombol hijau **Reload simmura.pythonanywhere.com**.
2. Buka di browser:
   ```
   https://simmura.pythonanywhere.com/health
   ```
3. Pastikan respons JSON tampil seperti ini:
   ```json
   {
     "status": "online",
     "service": "AI Detector Suara (GuardiVoice)",
     "algorithm": "BAMBS (Bio-Acoustic Multi-Boundary Scoring)",
     "audio_engine": "praat",
     "native_praat_rules": false,
     "model_loaded": true
   }
   ```

> **Catatan tentang format audio di Free Tier:**
> - **Rekam Mikrofon langsung di Web/App** otomatis menghasilkan `.wav` (100% didukung oleh Praat & `wave`).
> - **Upload File** `.wav`, `.mp3`, `.flac`, `.aiff` didukung langsung oleh Praat. (Format `.m4a` atau `.webm` membutuhkan `ffmpeg` di server).

---

## BAGIAN 3 — Cek Website di GitHub Pages

1. Buka repo GitHub Anda: `https://github.com/Simmura01/ai-detector-suara`
2. Masuk ke **Settings → Pages**.
3. Pastikan **Branch: `main`** dan **Folder: `/docs`**.
4. Buka website Anda:
   ```
   https://simmura01.github.io/ai-detector-suara/
   ```
5. Coba tab **Rekam Suara** atau **Upload File** (`.wav` / `.mp3`). Website akan langsung terhubung ke `https://simmura.pythonanywhere.com/predict`.

---

## BAGIAN 4 — Mengubah Web (`/docs`) Menjadi Aplikasi Android dengan Capacitor

File konfigurasi `capacitor.config.json` dan `package.json` sudah disiapkan di folder project dengan `"webDir": "docs"`. Artinya **web dan aplikasi HP berbagi satu folder `docs/` yang sama**.

### Prasyarat di Laptop Windows Anda
1. **Node.js (LTS)** → Unduh dan install dari [nodejs.org](https://nodejs.org/)
2. **Android Studio** (untuk SDK Android & build APK) → Unduh dari [developer.android.com/studio](https://developer.android.com/studio)

Cek di PowerShell setelah install Node.js:
```powershell
node -v
npm -v
```

### Langkah 4.1 — Install Capacitor & Tambah Platform Android
Jalankan di PowerShell pada folder project:

```powershell
cd "C:\Jasim\BKI\ai detection\ai-detector-suara"
npm install
npx cap add android
```

Perintah di atas akan membuat folder `android/` (yang otomatis diabaikan oleh `.gitignore` agar repo GitHub tetap bersih).

### Langkah 4.2 — Berikan Izin Mikrofon & Internet di Android (Wajib untuk Tab Rekam Suara!)

Agar fitur **Rekam Suara** berfungsi di dalam Aplikasi Android:

1. Buka file:
   `android/app/src/main/AndroidManifest.xml`
   Pastikan izin berikut ada di atas tag `<application`:
   ```xml
   <uses-permission android:name="android.permission.INTERNET" />
   <uses-permission android:name="android.permission.RECORD_AUDIO" />
   <uses-permission android:name="android.permission.MODIFY_AUDIO_SETTINGS" />
   ```

2. Buka file `android/app/src/main/java/com/guardivoice/app/MainActivity.java` dan izinkan WebView mengakses mikrofon saat runtime:
   ```java
   package com.guardivoice.app;

   import android.Manifest;
   import android.content.pm.PackageManager;
   import android.os.Bundle;
   import android.webkit.PermissionRequest;
   import android.webkit.WebChromeClient;
   import androidx.core.app.ActivityCompat;
   import androidx.core.content.ContextCompat;
   import com.getcapacitor.BridgeActivity;

   public class MainActivity extends BridgeActivity {
       @Override
       public void onCreate(Bundle savedInstanceState) {
           super.onCreate(savedInstanceState);

           if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO)
                   != PackageManager.PERMISSION_GRANTED) {
               ActivityCompat.requestPermissions(this,
                       new String[]{Manifest.permission.RECORD_AUDIO}, 1001);
           }

           this.bridge.getWebView().setWebChromeClient(new WebChromeClient() {
               @Override
               public void onPermissionRequest(final PermissionRequest request) {
                   runOnUiThread(() -> request.grant(request.getResources()));
               }
           });
       }
   }
   ```

### Langkah 4.3 — Sinkronisasi & Build APK di Android Studio
Setiap kali Anda mengubah file di `docs/`, jalankan sinkronisasi:

```powershell
npx cap sync android
npx cap open android
```

Di **Android Studio**:
1. Tunggu proses Gradle Sync selesai (kanan bawah).
2. Untuk langsung coba di HP Anda: aktifkan **USB Debugging** di HP, colok kabel USB, lalu klik tombol **Run (▶)**.
3. Untuk membuat file installer `.apk`: klik menu **Build → Build Bundle(s) / APK(s) → Build APK(s)**.
4. File APK siap dibagikan ada di:
   `android/app/build/outputs/apk/debug/app-debug.apk`

---

## BAGIAN 5 — Ringkasan Alur Kerja Harian (Web + App + Backend)

| Jika Anda Mengubah... | Yang Perlu Dilakukan |
|:---|:---|
| Tampilan Web/App (`docs/`) | 1. `git push` (Website GitHub Pages otomatis update)<br>2. `npx cap sync android` lalu build ulang di Android Studio |
| Logika Python (`main.py` / `audio_pipeline.py`) | 1. `git push`<br>2. Di Bash PythonAnywhere: `git pull origin main`<br>3. Klik **Reload** di tab Web PythonAnywhere |
| Ingin Kalibrasi Ulang Khusus Skala Praat Asli | 1. Masukkan data `real_voice` & `ai_voice`<br>2. `python audio_pipeline.py --engine praat --native-praat`<br>3. `python train_model.py --native-praat` |
