<div align="center">
  <img src="web/icon-256.png" width="96" alt="Antimateri Logo" />
  <h1>Antimateri</h1>
  <p><strong>Cross-platform MCP Server, Split-View Desktop App &amp; Built-in IDE for Safe AI Computer Control</strong></p>
  <p>Built by <strong>MoesStudio</strong> for macOS, Windows, and Linux (ARM64 &amp; x86_64)</p>
  <p>
    <a href="https://github.com/moesstudio/antimateri/releases"><img src="https://img.shields.io/github/v/release/moesstudio/antimateri?style=flat-square&color=2563eb" alt="Latest Release" /></a>
    <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-0f172a?style=flat-square" alt="Platforms" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-16a34a?style=flat-square" alt="MIT License" /></a>
    <a href="https://moestech.my.id"><img src="https://img.shields.io/badge/website-moestech.my.id-7c3aed?style=flat-square" alt="MoesStudio Website" /></a>
  </p>
  <p><strong>English</strong> | <a href="#bahasa-indonesia">Bahasa Indonesia</a></p>
</div>

---

<a id="english"></a>

**Antimateri** lets **Gemini Web** (`gemini.google.com`) and other MCP-compatible AI clients safely inspect, edit, automate, and control your computer — combining **persistent OAuth 2.1**, **human-in-the-loop approvals**, a **built-in Monaco IDE mode**, **persistent system browser automation**, **permanent HTTPS tunnels**, **silent auto-updates**, and **zero-setup standalone installers**.

## Architecture

```text
+------------------------------------------------------------------------------+
|  Antimateri Desktop (Tauri v2 Native Split-View Window — Chat | IDE)         |
|  +-----------------------------------+  +---------------------------------+  |
|  |  Gemini Web                       |  |  Control Center (localhost)     |  |
|  |  (Persistent Google Session)      |  |  Approvals, Tunnels, Tokens     |  |
|  |            — or —                 |  |  Skills, Browser Login, Updates |  |
|  |  IDE Mode (Monaco Editor +        |  |                                 |  |
|  |  File Explorer + Git Changes)     |  |                                 |  |
|  +-----------------+-----------------+  +----------------+----------------+  |
+--------------------|-------------------------------------|-------------------+
                     | HTTPS Tunnel                        | 127.0.0.1:8768
                     | Cloudflare Named / Quick HTTPS      | (X-Admin-Token)
                     | Tailscale Funnel | ngrok Static     |
                     v                                     v
       Antimateri MCP Server (127.0.0.1:8767 — OAuth 2.1 + 42 Tools)
       Stateless Streamable HTTP + Native Connector Icon + oauth-state.json
```

## Key Features

### 1. Native Split-View Desktop App & Built-in IDE Mode (`Chat | IDE`)
- Embeds **Gemini Web** (left pane, persistent login session) alongside the **Antimateri Control Center** (right pane, auto-unlocked) in a single native Tauri v2 window.
- Toggle seamlessly between **`Chat`** and **`IDE`** mode in the top toolbar — featuring **Monaco Editor**, a **File Explorer**, **Git Changes**, auto-reload when AI edits files, and an inline **Approve / Deny** bar.
- Exposes **native MCP Connector Icons** (`/icon.png`, `/favicon.ico`, OAuth `logo_uri`, and MCP server metadata) so Antimateri appears with its own icon inside Gemini Web.
- Strict isolation: zero native Tauri IPC capabilities are exposed to the remote Gemini webview.

### 2. 42 Built-in MCP Tools
| Category | Count | Tools |
| :--- | :---: | :--- |
| **Files** | 5 | `list_dir`, `read_file`, `write_file`, `edit_file`, `search_files` |
| **Shell & Background Tasks** | 5 | `run_shell`, `start_task`, `list_tasks`, `read_task_log`, `stop_task` |
| **Git** | 5 | `git_status`, `git_diff`, `git_log`, `git_branch`, `git_commit` |
| **OS & GUI Control** | 7 | `system_info`, `clipboard_get`, `clipboard_set`, `open_app`, `list_windows`, `focus_app`, `capture_screen` |
| **Persistent Browser & CDP** | 10 | `browser_open`, `browser_connect_cdp`, `browser_read_page`, `browser_click`, `browser_type`, `browser_press_key`, `browser_wait`, `browser_tabs`, `browser_scroll`, `browser_screenshot` |
| **Memory, Checkpoints, Rules & Skills** | 10 | `read_memory`, `update_memory`, `read_project_memory`, `save_project_memory`, `read_rules`, `update_rules`, `list_skills`, `read_skill`, `save_skill`, `delete_skill` |

### 3. Persistent System Browser & 1-Click Google Login
- Uses your real local browser (**Brave**, **Chrome**, or **Edge**) with a persistent `browser-profile` folder so logins and cookies stay signed in across sessions.
- Strips Playwright automation flags (`--enable-automation`, `AutomationControlled`) and supports attaching directly to an already-open browser via **CDP** (`browser_connect_cdp`).
- Includes a 1-click **`Browser Login (Google)`** button that opens your native browser cleanly on the shared profile without Playwright overhead.

### 4. Permanent HTTPS Tunnels
- **Cloudflare Permanent Named Tunnel** (`cloudflare_named`): bring your own custom domain hostname & tunnel token for a rock-solid permanent MCP endpoint.
- **ngrok Free Static Domain** (`ngrok`): connect your free static `*.ngrok-free.app` domain.
- **Tailscale Funnel**: 1-click **`Enable Tailscale Funnel (1x)`** approval flow for a fixed `https://<device>.ts.net/mcp` URL.
- **Cloudflare Quick HTTPS**: zero-config instant HTTPS tunnel out of the box.

### 5. Security Guardrails
- **Persistent OAuth 2.1 (`PKCE S256` + DCR)**: clients and access tokens persist in `oauth-state.json` (`0600`, 30-day TTL) with RFC 9728 Protected Resource Metadata.
- **Stateless Streamable HTTP (`/mcp`)**: eliminates `404` session errors after restarts.
- **Rate Limiting**: per-IP sliding-window protection (`429 Too Many Requests`) on OAuth endpoints.
- **`PathGuard`**: resolves symlinks via `os.path.realpath()` and enforces `read_only`, `project_folders`, or `full` access scopes.
- **`CommandGuard`**: blocks destructive shell commands (`rm -rf /`, `mkfs`, `dd if=`, fork bombs, `diskutil erase`, shutdown/reboot).
- **SSRF Protection**: `browser_open` rejects `file://`, `javascript:`, `localhost`, `.local`/`.internal`, and private/loopback/link-local IPs.
- **`ApprovalQueue`**: pauses `"ask"`-policy tools until you click **Approve** or **Deny** in the Control Center or IDE Mode.

### 6. Silent Auto-Update, Portable Project Memory, Skills & Token Monitoring
- **Zero-Touch Silent Auto-Update**: fetches GitHub Releases automatically, verifies SHA-256 checksums using bundled `certifi` CA certificates, installs silently in the background, and relaunches the app.
- **Portable Project Memory**: `read_project_memory` and `save_project_memory` store compact handoff checkpoints in `<repo>/.antimateri/MEMORY.md` so you can move projects between drives or PCs without re-reading the entire codebase.
- **Permanent Skills (`SKILL.md`)**: manages reusable instructions in `skills/<slug>/SKILL.md` (and optionally `~/.gemini/config/skills/`).
- **Live MCP Token Monitor, Schedules, Bridges & Autostart**: real-time estimated input/output tokens per tool call, periodic safe tasks (`schedules.json`), external MCP bridges (`mcp_bridges.json`), and 1-click OS login autostart.

## Supported Platforms (Standalone Installers)

Every release tag (`v*`) automatically builds standalone Tauri v2 installers with bundled Python backend (`PyInstaller`), Playwright, `certifi`, and `cloudflared` via [`.github/workflows/release.yml`](.github/workflows/release.yml). Download from [GitHub Releases](https://github.com/moesstudio/antimateri/releases) or [moestech.my.id](https://moestech.my.id):

| OS | Architecture | Installers | Notes |
| :--- | :--- | :--- | :--- |
| **macOS** | ARM64 (Apple Silicon) | `.dmg`, `.app` | Native binary + `cloudflared-darwin-arm64` |
| **macOS** | x86_64 (Intel) | `.dmg`, `.app` | Native binary + `cloudflared-darwin-amd64` |
| **Windows** | x86_64 | `.msi`, `.exe` (NSIS) | Native binary + `cloudflared-windows-amd64.exe` |
| **Windows** | ARM64 | `.msi`, `.exe` (NSIS) | Native app & backend, `cloudflared-windows-amd64.exe` via x64 emulation |
| **Linux** | x86_64 | `.AppImage`, `.deb` | Native binary + `cloudflared-linux-amd64` |
| **Linux** | ARM64 | `.AppImage`, `.deb` | Native binary + `cloudflared-linux-arm64` |

## Installation

### Option A: Standalone Installer (Recommended — Zero Setup)
1. Download the installer matching your OS and CPU architecture from [GitHub Releases](https://github.com/moesstudio/antimateri/releases) or [moestech.my.id](https://moestech.my.id).
2. Install and launch **Antimateri**:
   - **macOS**: Drag `Antimateri.app` into **Applications**. On first launch (if unsigned), right-click → **Open**.
   - **Windows**: Run the `.msi` or `.exe` installer, then launch **Antimateri** from the Start Menu.
   - **Linux**: Install the `.deb` package (`sudo dpkg -i Antimateri*.deb`) or run the `.AppImage` (`chmod +x Antimateri*.AppImage && ./Antimateri*.AppImage`).
3. On first launch, Antimateri starts its bundled backend and tunnel automatically and creates its data folder:
   - **macOS**: `~/Library/Application Support/Antimateri`
   - **Windows**: `%APPDATA%\Antimateri`
   - **Linux**: `~/.local/share/antimateri`

### Option B: Run From Source (Developers)
```bash
git clone https://github.com/moesstudio/antimateri.git
cd antimateri
uv sync --python 3.12
uv run playwright install chromium
./start.sh --mode cloudflare
```

To build the standalone macOS `.dmg` locally:
```bash
./packaging/build_standalone.sh
```

## Quick Start

1. **Connect to Gemini Web**
   - Sign in to **Gemini Web** inside the left pane (or on any phone, tablet, or browser).
   - Click **Copy MCP URL** in the top toolbar or Control Center.
   - In Gemini Web, open **Settings → Connected Apps / MCP Servers → Add Custom App**, paste the MCP URL, and click **Next**.
   - On the **Authorize Antimateri MCP** screen, click **Copy Secret Token**, paste it, and click **Approve & Continue**.
2. **Switch to a Permanent MCP URL (Recommended)**
   - In **Tunnel Status**, choose **Cloudflare Permanent**, **ngrok Permanent**, or **Tailscale** so your MCP endpoint stays fixed across restarts.
3. **Approve Actions & Use IDE Mode**
   - Sensitive tools default to **`ask`** policy and wait in **Pending Approvals** inside both the Control Center and **IDE Mode**.
   - Click **`IDE`** in the top toolbar to browse files, review Git diffs, edit code with Monaco Editor, and watch AI changes reload live.
4. **Manage Skills, Project Memory & Tokens**
   - Create permanent instructions in **Permanent Skills (`SKILL.md`)** (see [`skills/README.md`](skills/README.md)).
   - Save compact checkpoints to `.antimateri/MEMORY.md` inside any repository and monitor live estimated tokens per tool call.

## Development & Releases

```bash
uv run pytest -v
```

To trigger the automated 6-platform GitHub Release build:
```bash
git tag v0.2.2
git push origin v0.2.2
```

## Security & License

See [SECURITY.md](SECURITY.md) for security architecture details and vulnerability reporting. Never commit `config.json`, `secret-token.txt`, `admin-token.txt`, `oauth-state.json`, `public-url.txt`, or `logs/`.

Licensed under the [MIT License](LICENSE) — Copyright © 2026 **Mustamar (MoesStudio)**.

---

<a id="bahasa-indonesia"></a>

# Antimateri (Bahasa Indonesia)

<div align="center">
  <a href="#english">English</a> | <strong>Bahasa Indonesia</strong>
</div>

**Antimateri** memungkinkan **Gemini Web** (`gemini.google.com`) dan klien AI berbasis MCP lainnya untuk menginspeksi, mengedit, mengotomatisasi, dan mengontrol komputer Anda dengan aman — lengkap dengan **OAuth 2.1 permanen**, **persetujuan manual (Approve/Deny)**, **mode IDE Monaco bawaan**, **browser persisten**, **tunnel HTTPS permanen**, **auto-update senyap**, dan **installer standalone tanpa setup rumit**.

## Arsitektur

```text
+------------------------------------------------------------------------------+
|  Antimateri Desktop (Jendela Native Split-View Tauri v2 — Chat | IDE)        |
|  +-----------------------------------+  +---------------------------------+  |
|  |  Gemini Web                       |  |  Control Center (localhost)     |  |
|  |  (Sesi Login Google Persisten)    |  |  Approvals, Tunnel, Token       |  |
|  |           — atau —                |  |  Skills, Browser Login, Update  |  |
|  |  Mode IDE (Monaco Editor +        |  |                                 |  |
|  |  File Explorer + Git Changes)     |  |                                 |  |
|  +-----------------+-----------------+  +----------------+----------------+  |
+--------------------|-------------------------------------|-------------------+
                     | Tunnel HTTPS                        | 127.0.0.1:8768
                     | Cloudflare Named / Quick HTTPS      | (X-Admin-Token)
                     | Tailscale Funnel | ngrok Static     |
                     v                                     v
       Antimateri MCP Server (127.0.0.1:8767 — OAuth 2.1 + 42 Tools)
       Stateless Streamable HTTP + Ikon Konektor Native + oauth-state.json
```

## Fitur Utama

### 1. Aplikasi Desktop Native Split-View & Mode IDE Bawaan (`Chat | IDE`)
- Menggabungkan **Gemini Web** (panel kiri, sesi login Google tersimpan permanen) dan **Antimateri Control Center** (panel kanan, otomatis login) dalam satu jendela aplikasi Tauri v2.
- Beralih cepat antara mode **`Chat`** dan **`IDE`** lewat toolbar atas — dilengkapi **Monaco Editor**, **File Explorer**, **Git Changes**, auto-reload saat AI mengubah file, serta bar **Approve / Deny** langsung di IDE.
- Menyediakan **Ikon Konektor MCP native** (`/icon.png`, `/favicon.ico`, OAuth `logo_uri`, dan metadata server MCP) agar Antimateri tampil dengan ikon aslinya di Gemini Web.
- Isolasi penuh: webview Gemini Web tidak memiliki akses ke IPC native Tauri.

### 2. 42 MCP Tools Bawaan
| Kategori | Jumlah | Tools |
| :--- | :---: | :--- |
| **File** | 5 | `list_dir`, `read_file`, `write_file`, `edit_file`, `search_files` |
| **Shell & Background Tasks** | 5 | `run_shell`, `start_task`, `list_tasks`, `read_task_log`, `stop_task` |
| **Git** | 5 | `git_status`, `git_diff`, `git_log`, `git_branch`, `git_commit` |
| **OS & Kontrol GUI** | 7 | `system_info`, `clipboard_get`, `clipboard_set`, `open_app`, `list_windows`, `focus_app`, `capture_screen` |
| **Browser Persisten & CDP** | 10 | `browser_open`, `browser_connect_cdp`, `browser_read_page`, `browser_click`, `browser_type`, `browser_press_key`, `browser_wait`, `browser_tabs`, `browser_scroll`, `browser_screenshot` |
| **Memori, Checkpoint, Rules & Skills** | 10 | `read_memory`, `update_memory`, `read_project_memory`, `save_project_memory`, `read_rules`, `update_rules`, `list_skills`, `read_skill`, `save_skill`, `delete_skill` |

### 3. Browser Sistem Persisten & Login Google 1-Klik
- Menggunakan browser asli di komputer Anda (**Brave**, **Chrome**, atau **Edge**) dengan folder profil `browser-profile` yang persisten agar sesi login tetap tersimpan.
- Menghapus flag otomasi Playwright (`--enable-automation`, `AutomationControlled`) dan mendukung koneksi langsung ke browser yang sudah terbuka lewat **CDP** (`browser_connect_cdp`).
- Dilengkapi tombol **`Browser Login (Google)`** 1-klik untuk login langsung di browser native menggunakan profil bersama yang sama.

### 4. Tunnel HTTPS Permanen
- **Cloudflare Permanent Named Tunnel** (`cloudflare_named`): gunakan domain kustom & tunnel token Anda sendiri untuk endpoint MCP permanen yang stabil.
- **ngrok Free Static Domain** (`ngrok`): sambungkan domain statis gratis `*.ngrok-free.app`.
- **Tailscale Funnel**: tombol 1-klik **`Enable Tailscale Funnel (1x)`** untuk URL tetap `https://<nama-perangkat>.ts.net/mcp`.
- **Cloudflare Quick HTTPS**: tunnel HTTPS instan tanpa konfigurasi awal.

### 5. Keamanan Berlapis
- **OAuth 2.1 Permanen (`PKCE S256` + DCR)**: client dan access token disimpan di `oauth-state.json` (permission `0600`, masa berlaku 30 hari) beserta metadata RFC 9728.
- **Stateless Streamable HTTP (`/mcp`)**: mencegah error `404` akibat sesi lama setelah restart.
- **Rate Limiting OAuth**: proteksi sliding-window per IP (`429 Too Many Requests`).
- **`PathGuard`**: validasi symlink (`os.path.realpath()`) dan pembatasan akses (`read_only`, `project_folders`, `full`).
- **`CommandGuard`**: memblokir perintah berbahaya (`rm -rf /`, `mkfs`, `dd if=`, fork bomb, `diskutil erase`, shutdown/reboot).
- **Proteksi SSRF**: `browser_open` menolak `file://`, `javascript:`, `localhost`, `.local`/`.internal`, serta IP privat/loopback/link-local.
- **`ApprovalQueue`**: menahan tool berisiko (`ask`) sampai Anda klik **Approve** atau **Deny** di Control Center atau Mode IDE.

### 6. Auto-Update Senyap, Memori Proyek Portabel, Skills & Pemantauan Token
- **Auto-Update Latar Belakang Tanpa Ribet**: mengunduh update dari GitHub Releases, memverifikasi checksum SHA-256 dengan sertifikat CA `certifi` bawaan, memasang secara otomatis di latar belakang, lalu membuka ulang aplikasi.
- **Portable Project Memory**: `read_project_memory` dan `save_project_memory` menyimpan ringkasan konteks proyek di `<repo>/.antimateri/MEMORY.md` agar proyek bisa dipindah antar-drive/PC tanpa harus membaca ulang seluruh repositori.
- **Permanent Skills (`SKILL.md`)**: kelola instruksi permanen di `skills/<slug>/SKILL.md` (dan opsi membaca `~/.gemini/config/skills/`).
- **Monitor Token MCP Live, Jadwal, Bridge & Autostart**: pantau estimasi token input/output per tool, jalankan tugas berkala (`schedules.json`), hubungkan server MCP eksternal (`mcp_bridges.json`), dan aktifkan autostart saat login OS.

## Platform yang Didukung (Installer Standalone)

Setiap tag rilis (`v*`) otomatis membangun installer standalone Tauri v2 lengkap dengan backend Python (`PyInstaller`), Playwright, `certifi`, dan `cloudflared` melalui [`.github/workflows/release.yml`](.github/workflows/release.yml). Unduh dari [GitHub Releases](https://github.com/moesstudio/antimateri/releases) atau [moestech.my.id](https://moestech.my.id):

| OS | Arsitektur | Installer | Catatan |
| :--- | :--- | :--- | :--- |
| **macOS** | ARM64 (Apple Silicon) | `.dmg`, `.app` | Binary native + `cloudflared-darwin-arm64` |
| **macOS** | x86_64 (Intel) | `.dmg`, `.app` | Binary native + `cloudflared-darwin-amd64` |
| **Windows** | x86_64 | `.msi`, `.exe` (NSIS) | Binary native + `cloudflared-windows-amd64.exe` |
| **Windows** | ARM64 | `.msi`, `.exe` (NSIS) | App & backend native, `cloudflared-windows-amd64.exe` via emulasi x64 |
| **Linux** | x86_64 | `.AppImage`, `.deb` | Binary native + `cloudflared-linux-amd64` |
| **Linux** | ARM64 | `.AppImage`, `.deb` | Binary native + `cloudflared-linux-arm64` |

## Tata Cara Instalasi

### Opsi A: Installer Standalone (Direkomendasikan — Tanpa Setup)
1. Unduh installer sesuai OS dan arsitektur perangkat Anda dari [GitHub Releases](https://github.com/moesstudio/antimateri/releases) atau [moestech.my.id](https://moestech.my.id).
2. Pasang dan buka **Antimateri**:
   - **macOS**: seret `Antimateri.app` ke folder **Applications**. Jika muncul peringatan pertama kali (belum ditandatangani Apple Developer), klik kanan → **Open**.
   - **Windows**: jalankan installer `.msi` atau `.exe`, lalu buka **Antimateri** dari Start Menu.
   - **Linux**: instal paket `.deb` (`sudo dpkg -i Antimateri*.deb`) atau jalankan `.AppImage` (`chmod +x Antimateri*.AppImage && ./Antimateri*.AppImage`).
3. Saat pertama kali dibuka, Antimateri otomatis menyalakan backend + tunnel dan membuat folder data:
   - **macOS**: `~/Library/Application Support/Antimateri`
   - **Windows**: `%APPDATA%\Antimateri`
   - **Linux**: `~/.local/share/antimateri`

### Opsi B: Menjalankan dari Source Code (Developer)
```bash
git clone https://github.com/moesstudio/antimateri.git
cd antimateri
uv sync --python 3.12
uv run playwright install chromium
./start.sh --mode cloudflare
```

Untuk membangun `.dmg` standalone macOS secara lokal:
```bash
./packaging/build_standalone.sh
```

## Panduan Singkat

1. **Menghubungkan ke Gemini Web**
   - Login ke **Gemini Web** di panel kiri (atau dari HP, tablet, atau browser lain).
   - Klik **Copy MCP URL** di toolbar atas atau Control Center.
   - Di Gemini Web, buka **Setelan → Aplikasi Terhubung / Server MCP → Tambah Aplikasi Kustom**, tempel URL MCP, lalu klik **Berikutnya**.
   - Pada halaman **Authorize Antimateri MCP**, klik **Copy Secret Token**, tempel token tersebut, lalu klik **Approve & Continue**.
2. **Gunakan URL MCP Permanen (Direkomendasikan)**
   - Di kartu **Tunnel Status**, pilih **Cloudflare Permanent**, **ngrok Permanent**, atau **Tailscale** agar URL MCP tetap sama setelah restart.
3. **Menyetujui Aksi & Menggunakan Mode IDE**
   - Tool sensitif default berada pada policy **`ask`** dan menunggu di **Pending Approvals** di Control Center maupun **Mode IDE**.
   - Klik **`IDE`** di toolbar atas untuk menjelajah file, mengecek perubahan Git, mengedit kode dengan Monaco Editor, dan melihat perubahan AI secara langsung.
4. **Kelola Skills, Memori Proyek & Token**
   - Buat instruksi permanen di panel **Permanent Skills (`SKILL.md`)** (lihat [`skills/README.md`](skills/README.md)).
   - Simpan checkpoint ringkas di `.antimateri/MEMORY.md` pada setiap repositori dan pantau estimasi pemakaian token per tool.

## Pengujian & Rilis

```bash
uv run pytest -v
```

Untuk memicu build otomatis 6 platform di GitHub Releases:
```bash
git tag v0.2.2
git push origin v0.2.2
```

## Keamanan & Lisensi

Lihat [SECURITY.md](SECURITY.md) untuk detail arsitektur keamanan dan cara melaporkan kerentanan. Jangan pernah meng-commit `config.json`, `secret-token.txt`, `admin-token.txt`, `oauth-state.json`, `public-url.txt`, atau `logs/`.

Dirilis di bawah [Lisensi MIT](LICENSE) — Hak Cipta © 2026 **Mustamar (MoesStudio)**.
