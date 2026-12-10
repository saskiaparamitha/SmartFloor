# SmartFloor

**SmartFloor: Aplikasi Generator Denah Rumah 2D Berdasarkan Kebutuhan Ruangan dan Keterhubungan Antar-Ruangan**

SmartFloor adalah prototipe aplikasi web edukasi untuk membuat rancangan konseptual denah rumah 2D. Pengguna mengatur ukuran bangunan, memilih kebutuhan ruangan, memilih pasangan ruangan yang diharapkan berdekatan, lalu mengunduh denah sebagai PNG dan data sebagai JSON.

## Dasar penelitian

Proyek ini mengambil inspirasi konseptual dari paper:

- Kaede Shiohara and Toshihiko Yamasaki, **“Unified Vector Floorplan Generation via Markup Representation,” CVPR 2026 (Highlight)**.
- Paper: https://openaccess.thecvf.com/content/CVPR2026/papers/Shiohara_Unified_Vector_Floorplan_Generation_via_Markup_Representation_CVPR_2026_paper.pdf
- Website proyek: https://mapooon.github.io/FMLPage/

Paper memperkenalkan Floorplan Markup Language (FML) sebagai representasi terstruktur untuk informasi denah dan menggunakan model FMLM berbasis Transformer untuk generasi denah. SmartFloor **tidak mereplikasi atau menjalankan FMLM**. SmartFloor mengadaptasi ide representasi ruangan dan preferensi adjacency, tetapi menggunakan algoritma heuristik recursive rectangular partitioning serta pencarian urutan ruangan agar implementasinya ringan dan dapat dipahami.

## Fitur

1. Mengatur lebar dan panjang bangunan.
2. Memilih jumlah kamar tidur dan kamar mandi.
3. Memilih ruang tamu, ruang makan, dapur, koridor, ruang kerja, area cuci, garasi, dan gudang.
4. Menentukan pasangan ruangan yang diharapkan berbatasan langsung.
5. Menghasilkan denah 2D dan tabel ukuran setiap ruangan.
6. Menampilkan berapa preferensi adjacency yang terpenuhi.
7. Mengunduh denah PNG dan data JSON.
8. Menampilkan simbol bukaan pintu internal, pintu utama, akses garasi, dan jalan di sisi depan.
9. Menggunakan kartu input terpisah untuk ukuran bangunan dan pilihan ruangan, serta header dashboard SmartFloor.

## Teknologi

- Python
- Streamlit
- Matplotlib

Tidak diperlukan GPU, training model, API, atau database.

## Instalasi di Windows dengan VS Code

1. Pastikan Python sudah terpasang. Periksa versi yang tersedia dengan `py --list`. Jika belum ada, install Python dari https://www.python.org/downloads/ dan centang **Add Python to PATH** saat instalasi.
2. Install Visual Studio Code dari https://code.visualstudio.com/.
3. Buka VS Code, lalu install extension **Python** dari Microsoft.
4. Ekstrak folder `smartfloor_project` ke lokasi yang mudah ditemukan, misalnya `C:\Users\Nama\Documents\smartfloor_project`.
5. Di VS Code pilih **File > Open Folder**, lalu pilih folder `smartfloor_project`.
6. Buka terminal dengan **Terminal > New Terminal**.
7. Buat virtual environment:

   ```powershell
   py -3.11 -m venv .venv
   ```

   Jika Python 3.11 tidak tersedia tetapi Python 3.12 terpasang, gunakan:

   ```powershell
   py -3.12 -m venv .venv
   ```

8. Aktifkan virtual environment di PowerShell:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

   Jika PowerShell menolak aktivasi script, jalankan perintah berikut untuk terminal saat ini saja, lalu aktifkan kembali:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\.venv\Scripts\Activate.ps1
   ```

9. Perbarui pip dan install library:

   ```powershell
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```

10. Jalankan aplikasi:

   ```powershell
   python -m streamlit run app.py
   ```

11. Browser akan terbuka pada alamat lokal yang ditampilkan di terminal, umumnya `http://localhost:8501`.
12. Untuk menghentikan aplikasi, kembali ke terminal dan tekan `Ctrl + C`.

## Cara menggunakan aplikasi

1. Atur lebar dan panjang bangunan pada sidebar.
2. Tentukan jumlah kamar tidur dan kamar mandi.
3. Centang ruangan tambahan sesuai kebutuhan.
4. Klik **Buat denah**.
5. Pilih pasangan ruangan yang diharapkan berdekatan.
6. Klik **Generate layout final**.
7. Periksa denah, luas tiap ruangan, dan status adjacency.
8. Download PNG untuk gambar denah dan JSON untuk data koordinat.

## Menjalankan pengujian

Dengan virtual environment aktif, jalankan:

```powershell
python -m unittest discover -s tests -v
```

Tes memeriksa jumlah luas, batas bangunan, tabrakan antar-ruangan, deteksi sisi yang bersebelahan, dan validasi ukuran.

## Struktur folder

```text
smartfloor_project/
├── app.py
├── smartfloor_engine.py
├── requirements.txt
├── README.md
├── .gitignore
└── tests/
    └── test_engine.py
```

## Batasan prototipe

- Denah yang dibuat merupakan rancangan konseptual, bukan gambar kerja konstruksi.
- Algoritma mengisi seluruh bidang bangunan dengan ruangan yang dipilih; ketebalan dinding dan area luar bangunan belum dimodelkan secara teknis.
- Zona depan, tengah, dan belakang merupakan preferensi posisi, bukan batas yang kaku. Algoritma menyeimbangkannya dengan kebutuhan adjacency agar beberapa ruang dapat saling terhubung.
- Simbol pintu, akses garasi, dan jalan adalah ilustrasi visual. Lebar dan arah bukaan belum menjadi gambar kerja konstruksi.
- Jendela, tangga, sanitasi, ventilasi, pencahayaan, struktur, jalur evakuasi, aturan tata ruang, dan ketentuan bangunan belum diperiksa.
- Luas aktual ruangan merupakan pembagian proporsional dari luas bangunan berdasarkan bobot luas target, bukan ukuran standar arsitektur yang tervalidasi.

## Ide pengembangan berikutnya

1. Menambahkan pintu dan jendela serta memastikan ruangan dapat diakses.
2. Menambahkan area sirkulasi yang tidak dihitung sebagai ruang fungsional.
3. Menambahkan ukuran minimum dan maksimum per jenis ruangan.
4. Menambahkan editor drag-and-drop untuk mengubah posisi ruangan.
5. Menambahkan ekspor SVG atau PDF.

## Zonasi denah (depan–tengah–belakang)

Versi ini menggunakan preferensi zona berdasarkan orientasi akses utama:

- **Zona depan:** ruang tamu dan garasi diprioritaskan dekat jalan/akses utama.
- **Zona tengah:** ruang makan, kamar tidur, kamar mandi, koridor, dan ruang kerja diprioritaskan di area tengah.
- **Zona belakang:** dapur, area cuci, dan gudang diprioritaskan lebih ke belakang.

Sumbu `y=0` pada denah adalah sisi depan/akses utama, sedangkan nilai `y` yang semakin besar menunjukkan arah ke belakang bangunan. Zona diterapkan sebagai penalti posisi yang lunak, bukan tiga pita horizontal kaku. Pendekatan ini memungkinkan ruang makan bersebelahan dengan ruang tamu sekaligus dapur.

Sisi bersama minimal 0,9 meter dihitung sebagai adjacency yang dapat diberi simbol bukaan pintu. Bukaan pintu, pintu utama, akses garasi, dan jalan pada denah hanya ilustrasi konseptual.
