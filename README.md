# Antimateri

**English** | [Bahasa Indonesia](#bahasa-indonesia)

---

<a id="english"></a>

A **cross-platform MCP (Model Context Protocol) Server + Split-View Tauri v2 Desktop App** inspired by [`AmajinXLab/gemini-pc-agent`](https://github.com/AmajinXLab/gemini-pc-agent). Antimateri lets **Gemini Web** (`gemini.google.com`) safely inspect and control your computer — with **persistent OAuth 2.1**, **human-in-the-loop approvals**, **permanent `SKILL.md` skills**, **live MCP token monitoring**, and **zero-setup standalone installers** for macOS, Windows, and Linux (ARM64 & x86_64).

## Architecture

```
+----------------------------------------------------------------------+
|  Antimateri Desktop (Tauri v2 Native Split-View Window)              |
|  +-------------------------------+  +-----------------------------+  |
|  |  Gemini Web                   |  |  Control Center (localhost) |  |
|  |  (gemini.google.com)          |  |  Approve/Deny, Tokens, Logs |  |
|  |  Persistent Google Session    |  |  Skills, Tasks, Autostart   |  |
|  +---------------+---------------+  +--------------+--------------+  |
+------------------|---------------------------------|-----------------+
                   | HTTPS (Tailscale / Cloudflare)  | 127.0.0.1:8768
                   v                                 v
        Antimateri MCP Server (127.0.0.1:8767, OAuth 2.1 + 35 Tools)
        Stateless Streamable HTTP + Persistent oauth-state.json
```

## Features

### 1. Native Split-View Desktop App (Tauri v2)
- Embeds **Gemini Web** (left pane, persistent login session) and the **Antimateri Control Center** (right pane, auto-unlocked) inside one native desktop window.
- Top toolbar (`44px`, macOS Overlay titlebar) with **Reload Gemini**, **Copy MCP URL**, **Copy Secret Token**, and **Show/Hide Control Panel**.
- Zero Tauri IPC capabilities exposed to the remote Gemini webview for strict isolation.

### 2. 35 Built-in MCP Tools
| Category | Tools |
| :--- | :--- |
| **Files** | `list_dir`, `read_file`, `write_file`, `edit_file`, `search_files` |
| **Shell & Background Tasks** | `run_shell`, `start_task`, `list_tasks`, `read_task_log`, `stop_task` |
| **Git** | `git_status`, `git_diff`, `git_log`, `git_branch`, `git_commit` |
| **OS & GUI Control** | `system_info`, `clipboard_get`, `clipboard_set`, `open_app`, `list_windows`, `focus_app`, `capture_screen` |
| **Interactive Browser (Playwright)** | `browser_open`, `browser_read_page`, `browser_click`, `browser_type`, `browser_screenshot` |
| **Memory, Rules & Skills** | `read_memory`, `update_memory`, `read_rules`, `update_rules`, `list_skills`, `read_skill`, `save_skill`, `delete_skill` |

### 3. Security Guardrails
- **Persistent OAuth 2.1 (`PKCE S256` + DCR)**: clients and access tokens are persisted in `oauth-state.json` (`0600`, 30-day TTL) so connections survive app and OS restarts.
- **Stateless Streamable HTTP (`/mcp`)**: eliminates `404` session errors after restarts.
- **OAuth Rate Limiting**: per-IP sliding-window protection (`429 Too Many Requests`).
- **`PathGuard`**: resolves symlinks via `os.path.realpath()` and enforces `read_only`, `project_folders`, or `full` access scopes.
- **`CommandGuard`**: blocks destructive commands (`rm -rf /`, `mkfs`, `dd if=`, fork bombs, `diskutil erase`, shutdown/reboot).
- **SSRF Protection**: `browser_open` rejects `file://`, `javascript:`, `localhost`, `.local`/`.internal`, and private/loopback/link-local IPs.
- **`ApprovalQueue`**: pauses `"ask"`-policy tools until you click **Approve** or **Deny** in the Control Center.

### 4. Automation, Skills & Token Monitoring
- **MCP Token Usage Monitor**: live estimated input/output token usage per tool call.
- **Permanent Skills (`SKILL.md`)**: Antigravity-compatible skill manager supporting local `skills/<slug>/SKILL.md` and optional global `~/.gemini/config/skills/`.
- **Scheduled Tasks & External MCP Bridges**: run periodic safe commands (`schedules.json`) and register external stdio/HTTP MCP servers (`mcp_bridges.json`).
- **OS Login Autostart**: 1-click toggle using macOS `LaunchAgents`, Windows Startup folder, or Linux XDG autostart.
- **Permanent HTTPS URL (Tailscale Funnel)**: 1-click **`Enable Tailscale Funnel (1x)`** approval button generated dynamically for each user's unique Tailscale node.

## Supported Platforms (Standalone Installers)

Every GitHub Release tag (`v*`) automatically builds standalone Tauri v2 installers with bundled Python backend (`PyInstaller`) and `cloudflared` sidecar via [`.github/workflows/release.yml`](.github/workflows/release.yml):

| OS | Architecture | Installers | Notes |
| :--- | :--- | :--- | :--- |
| **macOS** | ARM64 (Apple Silicon) | `.dmg`, `.app` | Native binary + `cloudflared-darwin-arm64` |
| **macOS** | x86_64 (Intel) | `.dmg`, `.app` | Native binary + `cloudflared-darwin-amd64` |
| **Windows** | x86_64 | `.msi`, `.exe` (NSIS) | Native binary + `cloudflared-windows-amd64.exe` |
| **Windows** | ARM64 | `.msi`, `.exe` (NSIS) | Native app + backend, `cloudflared-windows-amd64.exe` via x64 emulation |
| **Linux** | x86_64 | `.AppImage`, `.deb` | Native binary + `cloudflared-linux-amd64` |
| **Linux** | ARM64 | `.AppImage`, `.deb` | Native binary + `cloudflared-linux-arm64` |

## Installation

### Option A: Standalone Installer (Recommended — Zero Setup)
1. Download the installer matching your OS and CPU architecture from **GitHub Releases**.
2. Install and open **Antimateri**:
   - **macOS**: Drag `Antimateri.app` into **Applications**. On first launch (if unsigned), right-click → **Open**.
   - **Windows**: Run the `.msi` or `.exe` installer, then launch **Antimateri** from the Start Menu.
   - **Linux**: Install the `.deb` package (`sudo dpkg -i Antimateri*.deb`) or make the `.AppImage` executable (`chmod +x Antimateri*.AppImage && ./Antimateri*.AppImage`).
3. On first launch, Antimateri automatically starts its bundled backend + tunnel and initializes your data folder:
   - **macOS**: `~/Library/Application Support/Antimateri`
   - **Windows**: `%APPDATA%\Antimateri`
   - **Linux**: `~/.local/share/antimateri`

### Option B: Run From Source (Developers)
```bash
git clone https://github.com/<USERNAME>/<REPO>.git
cd <REPO>
uv sync --python 3.12
uv run playwright install chromium
./start.sh --mode cloudflare
```

To build the macOS standalone `.dmg` locally:
```bash
./packaging/build_standalone.sh
```

## Usage Guide

1. **Connect to Gemini Web**
   - Sign in to **Gemini Web** inside the left pane (or on any phone/tablet/browser).
   - Click **Copy MCP URL** in the top toolbar or Control Center.
   - In Gemini Web, open **Settings → Connected Apps / MCP Servers → Add Custom App**, paste the MCP URL, and click **Next**.
   - When the **Authorize Antimateri MCP** page appears, click **Copy Secret Token**, paste it, and click **Approve & Continue**.
2. **Use a Permanent MCP URL (Recommended)**
   - Install and sign in to [Tailscale](https://tailscale.com/download), then enable **MagicDNS** and **HTTPS Certificates** in the Tailscale Admin Console.
   - Click **Tailscale** in the **Tunnel Status** card.
   - If Funnel is not enabled yet, click the **`Enable Tailscale Funnel (1x)`** button that appears, approve in your browser, then click **Tailscale** again.
   - Your permanent URL `https://<your-device>.ts.net/mcp` will stay fixed across restarts.
3. **Approve or Deny Actions**
   - Sensitive tools (`run_shell`, `write_file`, `edit_file`, `start_task`, `save_skill`) default to **`ask`** policy and appear in **Pending Approvals** in the right-hand panel.
   - Adjust per-tool policies (`allow` / `ask` / `deny`) and `access_scope` (`read_only` / `project_folders` / `full`) at any time.
4. **Manage Permanent Skills & Monitor Tokens**
   - Use **Permanent Skills (`SKILL.md`)** to create or edit reusable instructions that Gemini reads via `list_skills` / `read_skill`.
   - Use **MCP Token Usage (Estimated)** to track calls and estimated token consumption per tool.

## Running Tests & Publishing a Release

```bash
uv run pytest -v
```

To trigger the automated 6-platform GitHub Release build:
```bash
git tag v0.1.0
git push origin v0.1.0
```

## Security & License

See [SECURITY.md](SECURITY.md) for the security architecture and reporting guidelines. Never commit `config.json`, `secret-token.txt`, `admin-token.txt`, `oauth-state.json`, `public-url.txt`, or `logs/`.

Licensed under the [MIT License](LICENSE).

---

<a id="bahasa-indonesia"></a>

# Antimateri (Bahasa Indonesia)

[English](#english) | **Bahasa Indonesia**

**MCP (Model Context Protocol) Server lintas platform + Aplikasi Desktop Split-View Tauri v2** yang terinspirasi dari [`AmajinXLab/gemini-pc-agent`](https://github.com/AmajinXLab/gemini-pc-agent). Antimateri memungkinkan **Gemini Web** (`gemini.google.com`) menginspeksi dan mengontrol komputer Anda dengan aman — lengkap dengan **OAuth 2.1 permanen**, **persetujuan manual (Approve/Deny)**, **sistem skill permanen `SKILL.md`**, **pemantauan token MCP real-time**, dan **installer standalone tanpa ribet** untuk macOS, Windows, dan Linux (ARM64 & x86_64).

## Arsitektur

```
+----------------------------------------------------------------------+
|  Antimateri Desktop (Jendela Native Split-View Tauri v2)             |
|  +-------------------------------+  +-----------------------------+  |
|  |  Gemini Web                   |  |  Control Center (localhost) |  |
|  |  (gemini.google.com)          |  |  Approve/Deny, Token, Log   |  |
|  |  Sesi Login Google Persisten  |  |  Skills, Jadwal, Autostart  |  |
|  +---------------+---------------+  +--------------+--------------+  |
+------------------|---------------------------------|-----------------+
                   | HTTPS (Tailscale / Cloudflare)  | 127.0.0.1:8768
                   v                                 v
        Antimateri MCP Server (127.0.0.1:8767, OAuth 2.1 + 35 Tools)
        Stateless Streamable HTTP + Persistensi oauth-state.json
```

## Fitur Utama

### 1. Aplikasi Desktop Native Split-View (Tauri v2)
- Menampilkan **Gemini Web** (panel kiri, sesi login Google tersimpan permanen) dan **Antimateri Control Center** (panel kanan, otomatis login) dalam satu jendela aplikasi.
- Toolbar atas (`44px`, macOS Overlay titlebar) berisi tombol **Reload Gemini**, **Copy MCP URL**, **Copy Secret Token**, dan **Show/Hide Control Panel**.
- Webview Gemini Web terisolasi penuh tanpa akses ke IPC native Tauri.

### 2. 35 MCP Tools Bawaan
| Kategori | Tools |
| :--- | :--- |
| **File** | `list_dir`, `read_file`, `write_file`, `edit_file`, `search_files` |
| **Shell & Background Tasks** | `run_shell`, `start_task`, `list_tasks`, `read_task_log`, `stop_task` |
| **Git** | `git_status`, `git_diff`, `git_log`, `git_branch`, `git_commit` |
| **OS & Kontrol GUI** | `system_info`, `clipboard_get`, `clipboard_set`, `open_app`, `list_windows`, `focus_app`, `capture_screen` |
| **Browser Interaktif (Playwright)** | `browser_open`, `browser_read_page`, `browser_click`, `browser_type`, `browser_screenshot` |
| **Memori, Rules & Skills** | `read_memory`, `update_memory`, `read_rules`, `update_rules`, `list_skills`, `read_skill`, `save_skill`, `delete_skill` |

### 3. Keamanan Berlapis
- **OAuth 2.1 Permanen (`PKCE S256` + DCR)**: client dan access token disimpan ke `oauth-state.json` (permission `0600`, masa berlaku 30 hari) sehingga tetap terhubung meski aplikasi atau komputer di-restart.
- **Stateless Streamable HTTP (`/mcp`)**: mencegah error `404` akibat session ID lama setelah restart.
- **Rate Limiting OAuth**: proteksi sliding-window per IP (`429 Too Many Requests`).
- **`PathGuard`**: validasi symlink (`os.path.realpath()`) dan pembatasan akses (`read_only`, `project_folders`, `full`).
- **`CommandGuard`**: memblokir perintah berbahaya (`rm -rf /`, `mkfs`, `dd if=`, fork bomb, `diskutil erase`, shutdown/reboot).
- **Proteksi SSRF**: `browser_open` menolak `file://`, `javascript:`, `localhost`, `.local`/`.internal`, dan IP privat/loopback/link-local.
- **`ApprovalQueue`**: menahan eksekusi tool berisiko (`ask`) sampai Anda klik **Approve** atau **Deny** di Control Center.

### 4. Otomatisasi, Skills & Pemantauan Token
- **MCP Token Usage Monitor**: estimasi pemakaian token input/output secara live per tool.
- **Permanent Skills (`SKILL.md`)**: manajemen skill kompatibel dengan format Antigravity (`skills/<slug>/SKILL.md` lokal + opsi membaca `~/.gemini/config/skills/` global).
- **Scheduled Tasks & External MCP Bridges**: penjadwalan perintah berkala (`schedules.json`) dan registrasi server MCP eksternal stdio/HTTP (`mcp_bridges.json`).
- **Autostart Saat Login OS**: tombol 1-klik (`LaunchAgents` di macOS, folder Startup di Windows, XDG autostart di Linux).
- **URL HTTPS Permanen (Tailscale Funnel)**: tombol 1-klik **`Enable Tailscale Funnel (1x)`** yang otomatis menampilkan link persetujuan unik milik masing-masing pengguna tanpa perlu Terminal atau edit JSON.

## Platform yang Didukung (Installer Standalone)

Setiap tag rilis GitHub (`v*`) otomatis membangun installer standalone Tauri v2 (lengkap dengan backend Python `PyInstaller` dan sidecar `cloudflared`) melalui [`.github/workflows/release.yml`](.github/workflows/release.yml):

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
1. Unduh installer sesuai OS dan arsitektur perangkat Anda dari halaman **GitHub Releases**.
2. Pasang dan jalankan **Antimateri**:
   - **macOS**: seret `Antimateri.app` ke folder **Applications**. Jika muncul peringatan pertama kali (belum ditandatangani Apple Developer), klik kanan → **Open**.
   - **Windows**: jalankan installer `.msi` atau `.exe`, lalu buka **Antimateri** dari Start Menu.
   - **Linux**: instal paket `.deb` (`sudo dpkg -i Antimateri*.deb`) atau jalankan `.AppImage` (`chmod +x Antimateri*.AppImage && ./Antimateri*.AppImage`).
3. Saat pertama kali dibuka, Antimateri otomatis menyalakan backend + tunnel dan membuat folder data secara mandiri:
   - **macOS**: `~/Library/Application Support/Antimateri`
   - **Windows**: `%APPDATA%\Antimateri`
   - **Linux**: `~/.local/share/antimateri`

### Opsi B: Menjalankan dari Source Code (Developer)
```bash
git clone https://github.com/<USERNAME>/<REPO>.git
cd <REPO>
uv sync --python 3.12
uv run playwright install chromium
./start.sh --mode cloudflare
```

Untuk membangun `.dmg` standalone macOS secara lokal:
```bash
./packaging/build_standalone.sh
```

## Tata Cara Penggunaan

1. **Menghubungkan ke Gemini Web**
   - Login ke **Gemini Web** di panel kiri (atau dari HP/tablet/laptop lain).
   - Klik **Copy MCP URL** di toolbar atas atau Control Center.
   - Di Gemini Web, buka **Setelan → Aplikasi Terhubung / Server MCP → Tambah Aplikasi Kustom**, tempel URL MCP, lalu klik **Berikutnya**.
   - Saat halaman **Authorize Antimateri MCP** terbuka, klik **Copy Secret Token**, tempel token tersebut, lalu klik **Approve & Continue**.
2. **Mengaktifkan URL MCP Permanen (Direkomendasikan)**
   - Instal dan login ke [Tailscale](https://tailscale.com/download), lalu aktifkan **MagicDNS** dan **HTTPS Certificates** di Tailscale Admin Console.
   - Klik tombol **Tailscale** di kartu **Tunnel Status**.
   - Jika Funnel belum aktif, klik tombol **`Enable Tailscale Funnel (1x)`** yang muncul otomatis, setujui di browser, lalu klik **Tailscale** kembali.
   - URL permanen `https://<nama-perangkat>.ts.net/mcp` akan tetap sama meski komputer di-restart.
3. **Menyetujui atau Menolak Aksi**
   - Tool sensitif (`run_shell`, `write_file`, `edit_file`, `start_task`, `save_skill`) memiliki policy default **`ask`** dan akan muncul di **Pending Approvals** di panel kanan.
   - Anda bebas mengubah policy per-tool (`allow` / `ask` / `deny`) dan `access_scope` (`read_only` / `project_folders` / `full`) kapan saja.
4. **Mengelola Skills Permanen & Memantau Token**
   - Gunakan panel **Permanent Skills (`SKILL.md`)** untuk membuat atau mengedit instruksi permanen yang dibaca Gemini melalui `list_skills` / `read_skill`.
   - Pantau jumlah pemanggilan dan estimasi konsumsi token setiap tool di panel **MCP Token Usage (Estimated)**.

## Menjalankan Pengujian & Membuat Rilis

```bash
uv run pytest -v
```

Untuk memicu build otomatis 6 platform di GitHub Releases:
```bash
git tag v0.1.0
git push origin v0.1.0
```

## Keamanan & Lisensi

Lihat [SECURITY.md](SECURITY.md) untuk detail arsitektur keamanan dan pelaporan kerentanan. Jangan pernah meng-commit `config.json`, `secret-token.txt`, `admin-token.txt`, `oauth-state.json`, `public-url.txt`, atau `logs/`.

Dirilis di bawah [Lisensi MIT](LICENSE).
