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
  [ App Android (Capacitor)    ] ──┘                            Native WSGI (wsgi_app.py) + Praat
                                                                (models/detector_rules.json)
```

> **Penting:** File `docs/js/api.js` sudah diatur agar **mendeteksi otomatis**:
> - Jika dibuka di browser PC lokal dengan port (misal `http://localhost:3000`) → memanggil `http://localhost:8000`
> - Jika dibuka di **GitHub Pages** atau di dalam **Aplikasi Android Capacitor** → otomatis memanggil `https://simmura.pythonanywhere.com`

---

## BAGIAN 1 — Pastikan Kode Terbaru Sudah di GitHub

*(Lewati jika sudah ter-push. Cek status terlebih dahulu dari PowerShell di komputer Anda.)*

```powershell
cd "C:\Jasim\BKI\ai detection\ai-detector-suara"
git status
```

Jika masih ada file yang belum ter-commit, jalankan:
```powershell
git add wsgi_app.py audio_pipeline.py main.py train_model.py requirements_deploy.txt .gitignore capacitor.config.json package.json docs/index.html docs/js/api.js PANDUAN_DEPLOY_DAN_CAPACITOR.md
git commit -m "Add zero-hang native WSGI backend with Praat for PythonAnywhere"
git push origin main
```

---

## BAGIAN 2 — Setup PythonAnywhere dari Nol (Anti Hang & Bebas Disk Quota Exceeded)

Kenapa sebelumnya Reload sempat menyangkut / gagal?
1. **`a2wsgi` + FastAPI (ASGI)** sering menyebabkan worker uWSGI PythonAnywhere **macet (*hang*) saat tombol Reload ditekan** karena perbedaan event-loop async ASGI vs WSGI sinkron.
2. **`venv` + `librosa`** memakan kuota >512 MB (`Errno 122: Disk quota exceeded`).

**Solusi permanen:** Repo Anda sekarang sudah dilengkapi **`wsgi_app.py`** — adapter **Native WSGI** murni tanpa `a2wsgi`/`FastAPI`/`librosa` yang memakai **Praat (`praat-parselmouth`)**. Reload hanya butuh < 1 detik dan pemakaian disk sangat kecil (~25 MB)!

### Langkah 2.1 — Bersihkan Total Folder & Cache Lama di PythonAnywhere
Buka **PythonAnywhere → Consoles → Bash**, lalu jalankan satu per satu:

```bash
rm -rf ~/ai-detector-suara
rm -rf ~/.cache/pip
rm -rf ~/.local/lib/python*
```

### Langkah 2.2 — Clone Ulang Repo dari GitHub (1 Folder Rapi)
Pastikan posisi di home directory (`~`), lalu clone:

```bash
cd ~
git clone https://github.com/Simmura01/ai-detector-suara.git
cd ~/ai-detector-suara
ls -la
```
Pastikan file `wsgi_app.py`, `audio_pipeline.py`, `bambs_algorithm.py`, dan folder `models/` terlihat di `/home/simmura/ai-detector-suara`.

### Langkah 2.3 — Cek Versi Python & Install Hanya 1 Paket (`praat-parselmouth`)
Cek versi Python default di Bash:
```bash
python3 --version
```
*(Catat versinya — misalnya `Python 3.13.x`, kita akan pakai versi yang **persis sama** saat membuat Web App!)*

Install **hanya `praat-parselmouth`** ke user site-packages (tidak perlu `venv`, karena `numpy` sudah ter-install di sistem PythonAnywhere):
```bash
python3 -m pip install --user --no-cache-dir praat-parselmouth
```

Verifikasi bahwa `wsgi_app.py` dan model BAMBS langsung bisa di-import tanpa error:
```bash
cd ~/ai-detector-suara
python3 -c "import parselmouth, wsgi_app; wsgi_app._ensure_model_loaded(); print('Engine:', wsgi_app._active_engine, '| Model loaded:', wsgi_app._detector_instance is not None)"
```
Harus muncul: `Engine: praat | Model loaded: True`.

Cek pemakaian disk (harus sangat lega, jauh di bawah 512 MB):
```bash
du -sh ~ ~/.local
```

### Langkah 2.4 — Buat Ulang Web App di PythonAnywhere
1. Buka tab **Web** di dashboard PythonAnywhere.
2. Klik **Add a new web app**.
3. Domain: biarkan `simmura.pythonanywhere.com` → klik **Next**.
4. Pilih framework: **Manual configuration** (BUKAN Flask/Django) → klik **Next**.
5. Pilih versi Python yang **sama persis dengan output `python3 --version` tadi** (misal **Python 3.13**) → klik **Next**.
6. Biarkan bagian **Virtualenv** **KOSONG** (tidak usah diisi).

### Langkah 2.5 — Isi File WSGI Configuration
Di halaman **Web** → scroll ke bagian **Code** → klik link **WSGI configuration file** (`/var/www/simmura_pythonanywhere_com_wsgi.py`).

**Hapus semua isi bawaan file tersebut**, lalu ganti persis dengan kode berikut *(sesuaikan `python3.13` jika versi Python Anda berbeda)*:

```python
import sys
import os
import site

# Arahkan ke paket --user sesuai versi Python Web App Anda
py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
site.addsitedir(f"/home/simmura/.local/lib/{py_ver}/site-packages")

# Path folder project (hasil clone di Langkah 2.2)
path = "/home/simmura/ai-detector-suara"
if path not in sys.path:
    sys.path.insert(0, path)

os.chdir(path)

# Gunakan mesin Praat ringan & batasi durasi analisis 20 detik
os.environ["AUDIO_ENGINE"] = "praat"
os.environ["MAX_AUDIO_SECONDS"] = "20"

# Gunakan Native WSGI (anti hang saat Reload!)
from wsgi_app import application
```

Klik tombol **Save** (pojok kanan atas editor).

### Langkah 2.6 — Reload & Uji Endpoint
1. Kembali ke tab **Web** → klik tombol hijau **Reload simmura.pythonanywhere.com** (kali ini proses Reload harus selesai dalam beberapa detik saja!).
2. Buka tab baru browser dan akses:
   ```
   https://simmura.pythonanywhere.com/health
   ```
3. Pastikan muncul JSON:
   ```json
   {
     "status": "online",
     "service": "AI Detector Suara (GuardiVoice)",
     "algorithm": "BAMBS (Bio-Acoustic Multi-Boundary Scoring)",
     "audio_engine": "praat",
     "native_praat_rules": false,
     "model_loaded": true,
     "server_mode": "native-wsgi"
   }
   ```
4. *(Jika muncul error)*: di tab **Web** bagian **Log files**, buka **`simmura.pythonanywhere.com.error.log`** dan lihat baris paling bawah.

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
