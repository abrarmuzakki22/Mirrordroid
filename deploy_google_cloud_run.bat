@echo off
setlocal enabledelayedexpansion
title MirrorDroid - Deploy ke Google Cloud Run (Free Tier)
echo ======================================================================
echo    MirrorDroid - Deploy ke Server Gratis Google Cloud Run
echo ======================================================================
echo Layanan ini 100%% gratis dari Google (Always Free Tier):
echo   - 2 Juta request per bulan gratis selamanya
echo   - 360.000 detik komputasi gratis per bulan
echo   - 1 GB egress jaringan gratis per bulan
echo   - Mendapatkan URL HTTPS resmi dari Google (.a.run.app)
echo ======================================================================
echo.

where gcloud >nul 2>nul
if %ERRORLEVEL% NEQ 0 (
    echo [X] Google Cloud SDK (gcloud) belum terinstal di komputer ini.
    echo.
    echo Panduan Pemasangan Cepat:
    echo 1. Unduh Google Cloud CLI installer:
    echo    https://dl.google.com/dl/cloudsdk/channels/rapid/GoogleCloudSDKInstaller.exe
    echo 2. Buka dan ikuti petunjuk installer sampai selesai.
    echo 3. Jalankan kembali script ini (deploy_google_cloud_run.bat).
    echo.
    echo Membuka link download di browser...
    start https://cloud.google.com/sdk/docs/install
    pause
    exit /b 1
)

echo [OK] Google Cloud CLI terdeteksi!
echo.
echo Langkah 1: Memverifikasi login Google Cloud...
call gcloud auth print-access-token >nul 2>nul
if %ERRORLEVEL% NEQ 0 (
    echo Silakan selesaikan login Google di jendela browser yang terbuka...
    call gcloud auth login
)

echo.
echo Langkah 2: Mengatur project Google Cloud...
call gcloud projects list
echo.
set /p PROJECT_ID="Masukkan Google Cloud Project ID Anda: "
if "%PROJECT_ID%"=="" (
    echo [!] Project ID tidak boleh kosong.
    pause
    exit /b 1
)
call gcloud config set project %PROJECT_ID%

echo.
echo Langkah 3: Mengaktifkan Cloud Run & Cloud Build API (Gratis)...
call gcloud services enable run.googleapis.com cloudbuild.googleapis.com

echo.
echo Langkah 4: Membangun dan mendeploy container signaling ke Google Cloud Run...
echo Wilayah rekomendasi terdekat: asia-southeast2 (Jakarta)
set REGION=asia-southeast2

call gcloud run deploy mirrordroid-server ^
    --source .\signaling ^
    --region %REGION% ^
    --port 8080 ^
    --allow-unauthenticated ^
    --memory 256Mi ^
    --cpu 1 ^
    --min-instances 0 ^
    --max-instances 2

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [X] Gagal mendeploy ke Google Cloud Run. Periksa error di atas.
    pause
    exit /b 1
)

echo.
echo ======================================================================
echo [BERHASIL] MirrorDroid Server telah aktif di Google Cloud Run!
echo.
echo Buka aplikasi MirrorDroid di laptop:
echo 1. Buka Tab 'Settings'
echo 2. Pada 'Metode Link', pilih 'Google Cloud Run / Server Cloud Tetap'
echo 3. Tempel URL HTTPS Google Cloud Run yang tercetak di atas ke kolom URL
echo 4. Klik 'Simpan Setup Permanen'
echo ======================================================================
pause

