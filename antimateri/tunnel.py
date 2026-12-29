"""Tunnel manager supporting none, Tailscale (Funnel/Serve), and cloudflared."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from antimateri import platform_mac


def _normalize_hostname(raw: str) -> str:
    value = raw.strip().lower()
    if value.startswith("https://"):
        value = value[8:]
    elif value.startswith("http://"):
        value = value[7:]
    value = value.split("/", 1)[0].split("?", 1)[0].strip()
    if value.startswith("["):
        return value.split("]", 1)[0] + "]"
    return value.rsplit(":", 1)[0].strip(".")


def _check_public_health(url: str, timeout: float = 6.0) -> tuple[bool, str]:
    from antimateri.updater import build_ssl_context

    target = f"{url.rstrip('/')}/health"
    req = urllib.request.Request(target, headers={"User-Agent": "Antimateri-HealthCheck"})
    try:
        with urllib.request.urlopen(
            req, timeout=timeout, context=build_ssl_context()
        ) as resp:
            status = getattr(resp, "status", 200)
            if 200 <= status < 400:
                return True, f"HTTP {status}"
            return False, f"HTTP {status}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, str(exc)


@dataclass
class TunnelStatus:
    mode: str
    active: bool
    url: str
    message: str
    action_url: str | None = None
    action_label: str | None = None


class TunnelManager:
    """Manages optional HTTPS tunneling for the local MCP server."""

    def __init__(self, base_dir: Path, mcp_port: int = 8767) -> None:
        self.base_dir = base_dir
        self.mcp_port = mcp_port
        self._proc: subprocess.Popen[str] | None = None
        self.status = TunnelStatus(
            mode="none",
            active=False,
            url=f"http://127.0.0.1:{mcp_port}",
            message="Local-only mode",
        )

    def _write_public_url(self, url: str) -> None:
        (self.base_dir / "public-url.txt").write_text(url + "\n", encoding="utf-8")

    def start(
        self,
        mode: str = "none",
        expose: str = "funnel",
        *,
        cloudflare_token: str = "",
        cloudflare_hostname: str = "",
        ngrok_authtoken: str = "",
        ngrok_domain: str = "",
        verify_public: bool = False,
    ) -> TunnelStatus:
        self.stop()
        local_url = f"http://127.0.0.1:{self.mcp_port}"

        if mode == "none":
            self.status = TunnelStatus(
                mode="none",
                active=False,
                url=local_url,
                message="Local-only mode (127.0.0.1)",
            )
            self._write_public_url(f"{local_url}/mcp")
            return self.status

        if mode == "tailscale":
            return self._start_tailscale(
                expose=expose, local_url=local_url, verify_public=verify_public
            )

        if mode == "cloudflare":
            return self._start_cloudflare(local_url=local_url)

        if mode == "cloudflare_named":
            return self._start_cloudflare_named(
                local_url=local_url,
                token=cloudflare_token,
                hostname=cloudflare_hostname,
            )

        if mode == "ngrok":
            return self._start_ngrok(
                local_url=local_url,
                authtoken=ngrok_authtoken,
                domain=ngrok_domain,
            )

        self.status = TunnelStatus(
            mode=mode,
            active=False,
            url=local_url,
            message=f"Unsupported tunnel mode '{mode}'; falling back to local-only.",
        )
        self._write_public_url(f"{local_url}/mcp")
        return self.status

    @staticmethod
    def _find_tailscale() -> str | None:
        which_bin = shutil.which("tailscale")
        if which_bin:
            return which_bin
        candidates: list[Path] = []
        if platform.system() == "Windows":
            for env_key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
                base = os.environ.get(env_key)
                if base:
                    candidates.append(Path(base) / "Tailscale" / "tailscale.exe")
            candidates.append(Path(r"C:\Program Files\Tailscale\tailscale.exe"))
        elif platform.system() == "Darwin":
            candidates.extend(
                [
                    Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale"),
                    Path("/opt/homebrew/bin/tailscale"),
                    Path("/usr/local/bin/tailscale"),
                ]
            )
        else:
            candidates.extend(
                [
                    Path("/usr/bin/tailscale"),
                    Path("/usr/local/bin/tailscale"),
                    Path("/usr/sbin/tailscale"),
                    Path("/sbin/tailscale"),
                    Path("/snap/bin/tailscale"),
                ]
            )
        for path in candidates:
            if path.is_file():
                return str(path)
        return None

    @staticmethod
    def _extract_tailscale_approval_url(text: str) -> str | None:
        match = re.search(r"https://login\.tailscale\.com/\S+", text)
        return match.group(0).rstrip(".,);") if match else None

    def _start_tailscale(
        self, expose: str, local_url: str, verify_public: bool = False
    ) -> TunnelStatus:
        binary = self._find_tailscale()
        if not binary:
            system = platform.system()
            if system == "Windows":
                msg = "Tailscale CLI not found. Install Tailscale for Windows and sign in."
            elif system == "Darwin":
                msg = "Tailscale CLI not found. Install Tailscale for macOS and sign in."
            else:
                msg = "Tailscale CLI not found. Install Tailscale for Linux and sign in."
            self.status = TunnelStatus(
                mode="tailscale",
                active=False,
                url=local_url,
                message=msg,
                action_url="https://tailscale.com/download",
                action_label="Download Tailscale",
            )
            self._write_public_url(f"{local_url}/mcp")
            return self.status

        subcmd = "funnel" if expose == "funnel" else "serve"
        try:
            res = subprocess.run(
                [binary, subcmd, "--bg", str(self.mcp_port)],
                text=True,
                capture_output=True,
                timeout=15,
                check=False,
                **platform_mac.subprocess_kwargs(),
            )
        except subprocess.TimeoutExpired as exc:
            out_parts = []
            for chunk in (exc.stdout, exc.stderr):
                if isinstance(chunk, bytes):
                    out_parts.append(chunk.decode("utf-8", errors="replace"))
                elif isinstance(chunk, str):
                    out_parts.append(chunk)
            combined = "\n".join(out_parts)
            action_url = self._extract_tailscale_approval_url(combined)
            if action_url:
                msg = "Tailscale Funnel needs one-time approval."
                action_label = "Enable Tailscale Funnel (1x)"
            else:
                msg = f"Tailscale {subcmd} timed out waiting for approval. Run `tailscale {subcmd} --bg {self.mcp_port}` in terminal once."
                action_label = None
            self.status = TunnelStatus(
                mode="tailscale",
                active=False,
                url=local_url,
                message=msg,
                action_url=action_url,
                action_label=action_label,
            )
            self._write_public_url(f"{local_url}/mcp")
            return self.status

        if res.returncode != 0:
            combined = f"{res.stderr or ''}\n{res.stdout or ''}".strip()
            action_url = self._extract_tailscale_approval_url(combined)
            if action_url:
                self.status = TunnelStatus(
                    mode="tailscale",
                    active=False,
                    url=local_url,
                    message="Tailscale Funnel needs one-time approval.",
                    action_url=action_url,
                    action_label="Enable Tailscale Funnel (1x)",
                )
            else:
                err = combined or f"tailscale {subcmd} failed."
                if platform.system() == "Linux" and (
                    "access denied" in err.lower() or "operator" in err.lower()
                ):
                    err = f"{err} (Tip: run once on Linux: sudo tailscale set --operator=$USER)"
                self.status = TunnelStatus(
                    mode="tailscale",
                    active=False,
                    url=local_url,
                    message=f"Tailscale error: {err}",
                )
            self._write_public_url(f"{local_url}/mcp")
            return self.status

        dns_name = self._get_tailscale_dns_name(binary)
        url = f"https://{dns_name}" if dns_name else local_url
        if dns_name:
            if verify_public:
                ok, detail = _check_public_health(url, timeout=6.0)
                if ok:
                    msg = f"Tailscale {subcmd} active (public HTTPS verified)"
                else:
                    msg = (
                        "Tailscale funnel enabled, but public HTTPS timed out "
                        "(Tailscale ingress may be degraded or SSL cert is still provisioning). "
                        f"Wait 20s or use Cloudflare/ngrok. [{detail}]"
                    )
            else:
                msg = f"Tailscale {subcmd} active"
        else:
            msg = "Tailscale started; DNS name unavailable"
        self.status = TunnelStatus(
            mode="tailscale",
            active=bool(dns_name),
            url=url,
            message=msg,
        )
        self._write_public_url(f"{url}/mcp")
        return self.status

    @staticmethod
    def _get_tailscale_dns_name(binary: str) -> str | None:
        st = subprocess.run(
            [binary, "status", "--json"],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
            **platform_mac.subprocess_kwargs(),
        )
        if st.returncode != 0:
            return None
        try:
            data = json.loads(st.stdout)
            dns_name = data.get("Self", {}).get("DNSName", "")
            return dns_name.rstrip(".") or None
        except Exception:
            return None

    def _resolve_cloudflared(self) -> str | None:
        env_bin = os.environ.get("ANTIMATERI_CLOUDFLARED")
        if env_bin and Path(env_bin).is_file():
            return env_bin
        bin_name = "cloudflared.exe" if os.name == "nt" else "cloudflared"
        sidecar_bin = Path(sys.executable).resolve().parent / bin_name
        if sidecar_bin.is_file():
            return str(sidecar_bin)
        which_bin = shutil.which("cloudflared")
        if which_bin:
            return which_bin
        scripts_dir = "Scripts" if os.name == "nt" else "bin"
        venv_bin = self.base_dir / ".venv" / scripts_dir / bin_name
        if venv_bin.is_file():
            return str(venv_bin)
        if os.name != "nt":
            for candidate in (
                Path("/usr/bin/cloudflared"),
                Path("/usr/local/bin/cloudflared"),
                Path.home() / ".local" / "bin" / "cloudflared",
            ):
                if candidate.is_file():
                    return str(candidate)
        return None

    def _start_cloudflare(self, local_url: str) -> TunnelStatus:
        binary = self._resolve_cloudflared()
        if not binary:
            system = platform.system()
            if system == "Windows":
                msg = "cloudflared not found. Install via: winget install Cloudflare.cloudflared"
            elif system == "Darwin":
                msg = "cloudflared not found. Install via: brew install cloudflared"
            else:
                msg = "cloudflared not found. Install cloudflared via your package manager."
            self.status = TunnelStatus(
                mode="cloudflare",
                active=False,
                url=local_url,
                message=msg,
            )
            self._write_public_url(f"{local_url}/mcp")
            return self.status

        log_path = self.base_dir / "logs" / "cloudflared.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_file = log_path.open("a", encoding="utf-8")

        self._proc = subprocess.Popen(
            [binary, "tunnel", "--url", local_url],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            **platform_mac.subprocess_kwargs(),
        )

        found_url: str | None = None
        registered = False
        deadline = time.time() + 15
        reg_deadline: float | None = None
        pattern = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

        while time.time() < deadline and self._proc.stdout is not None:
            if self._proc.poll() is not None:
                break
            line = self._proc.stdout.readline()
            if not line:
                time.sleep(0.05)
                continue
            log_file.write(line)
            log_file.flush()
            if found_url is None:
                match = pattern.search(line)
                if match:
                    found_url = match.group(0)
                    reg_deadline = time.time() + 5
                    deadline = max(deadline, reg_deadline)
            elif "Registered tunnel connection" in line:
                registered = True
                break
            elif reg_deadline is not None and time.time() >= reg_deadline:
                break

        def _drain_stdout(proc: subprocess.Popen[str], fh) -> None:
            try:
                if proc.stdout is not None:
                    for extra in proc.stdout:
                        fh.write(extra)
                        fh.flush()
            except Exception:
                pass
            finally:
                try:
                    fh.close()
                except Exception:
                    pass

        if self._proc.poll() is None:
            threading.Thread(
                target=_drain_stdout, args=(self._proc, log_file), daemon=True
            ).start()
        else:
            log_file.close()

        if found_url and self._proc.poll() is None:
            msg = (
                "Cloudflare Quick Tunnel active"
                if registered
                else "Cloudflare Quick Tunnel started (connecting)"
            )
            self.status = TunnelStatus(
                mode="cloudflare",
                active=True,
                url=found_url,
                message=msg,
            )
            self._write_public_url(f"{found_url}/mcp")
        else:
            self.status = TunnelStatus(
                mode="cloudflare",
                active=False,
                url=local_url,
                message="cloudflared exited or failed to establish trycloudflare URL.",
            )
            self._write_public_url(f"{local_url}/mcp")
        return self.status

    @staticmethod
    def _drain_stream(proc: subprocess.Popen[str], fh) -> None:
        try:
            if proc.stdout is not None:
                for extra in proc.stdout:
                    fh.write(extra)
                    fh.flush()
        except Exception:
            pass
        finally:
            try:
                fh.close()
            except Exception:
                pass

    def _start_cloudflare_named(
        self, local_url: str, token: str, hostname: str
    ) -> TunnelStatus:
        clean_token = token.strip()
        clean_host = _normalize_hostname(hostname)
        if not clean_token or not clean_host:
            self.status = TunnelStatus(
                mode="cloudflare_named",
                active=False,
                url=local_url,
                message="Enter your Cloudflare Tunnel Token and Public Hostname in Permanent Tunnel Settings.",
            )
            self._write_public_url(f"{local_url}/mcp")
            return self.status

        binary = self._resolve_cloudflared()
        if not binary:
            self.status = TunnelStatus(
                mode="cloudflare_named",
                active=False,
                url=local_url,
                message="cloudflared sidecar not found. Reinstall Antimateri or install cloudflared.",
            )
            self._write_public_url(f"{local_url}/mcp")
            return self.status

        log_path = self.base_dir / "logs" / "cloudflared.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_file = log_path.open("a", encoding="utf-8")

        self._proc = subprocess.Popen(
            [binary, "tunnel", "--no-autoupdate", "run", "--token", clean_token],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            **platform_mac.subprocess_kwargs(),
        )

        registered = False
        start_time = time.time()
        deadline = start_time + 12
        while time.time() < deadline and self._proc.stdout is not None:
            if self._proc.poll() is not None:
                break
            line = self._proc.stdout.readline()
            if not line:
                time.sleep(0.05)
                continue
            log_file.write(line)
            log_file.flush()
            if "Registered tunnel connection" in line:
                registered = True
                break
            if time.time() - start_time >= 3.0 and self._proc.poll() is None and registered:
                break

        if self._proc.poll() is None:
            threading.Thread(
                target=self._drain_stream, args=(self._proc, log_file), daemon=True
            ).start()
            url = f"https://{clean_host}"
            msg = (
                "Cloudflare Permanent Tunnel active"
                if registered
                else "Cloudflare Permanent Tunnel started (connecting)"
            )
            self.status = TunnelStatus(
                mode="cloudflare_named",
                active=True,
                url=url,
                message=msg,
            )
            self._write_public_url(f"{url}/mcp")
        else:
            log_file.close()
            self.status = TunnelStatus(
                mode="cloudflare_named",
                active=False,
                url=local_url,
                message="Cloudflare Permanent Tunnel exited. Check Tunnel Token and logs/cloudflared.log.",
            )
            self._write_public_url(f"{local_url}/mcp")
        return self.status

    @staticmethod
    def _find_ngrok() -> str | None:
        which_bin = shutil.which("ngrok")
        if which_bin:
            return which_bin
        candidates: list[Path] = []
        if platform.system() == "Windows":
            for env_key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
                base = os.environ.get(env_key)
                if base:
                    candidates.append(Path(base) / "ngrok" / "ngrok.exe")
        elif platform.system() == "Darwin":
            candidates.extend(
                [Path("/opt/homebrew/bin/ngrok"), Path("/usr/local/bin/ngrok")]
            )
        else:
            candidates.extend(
                [
                    Path("/usr/local/bin/ngrok"),
                    Path("/usr/bin/ngrok"),
                    Path("/snap/bin/ngrok"),
                    Path.home() / ".local" / "bin" / "ngrok",
                ]
            )
        for path in candidates:
            if path.is_file():
                return str(path)
        return None

    def _start_ngrok(
        self, local_url: str, authtoken: str, domain: str
    ) -> TunnelStatus:
        binary = self._find_ngrok()
        if not binary:
            self.status = TunnelStatus(
                mode="ngrok",
                active=False,
                url=local_url,
                message="ngrok CLI not found. Install ngrok and sign in for a free static domain.",
                action_url="https://ngrok.com/download",
                action_label="Download ngrok",
            )
            self._write_public_url(f"{local_url}/mcp")
            return self.status

        clean_domain = _normalize_hostname(domain)
        if not clean_domain:
            self.status = TunnelStatus(
                mode="ngrok",
                active=False,
                url=local_url,
                message="Enter your free ngrok Static Domain in Permanent Tunnel Settings.",
            )
            self._write_public_url(f"{local_url}/mcp")
            return self.status

        log_path = self.base_dir / "logs" / "ngrok.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_file = log_path.open("a", encoding="utf-8")

        env = os.environ.copy()
        clean_token = authtoken.strip()
        if clean_token:
            env["NGROK_AUTHTOKEN"] = clean_token

        self._proc = subprocess.Popen(
            [
                binary,
                "http",
                f"--url=https://{clean_domain}",
                str(self.mcp_port),
                "--log=stdout",
                "--log-format=logfmt",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
            **platform_mac.subprocess_kwargs(),
        )

        started = False
        deadline = time.time() + 12
        while time.time() < deadline and self._proc.stdout is not None:
            if self._proc.poll() is not None:
                break
            line = self._proc.stdout.readline()
            if not line:
                time.sleep(0.05)
                continue
            log_file.write(line)
            log_file.flush()
            if "started tunnel" in line or "url=https://" in line:
                started = True
                break

        if self._proc.poll() is None:
            threading.Thread(
                target=self._drain_stream, args=(self._proc, log_file), daemon=True
            ).start()
            url = f"https://{clean_domain}"
            msg = (
                "ngrok Permanent Domain active"
                if started
                else "ngrok Permanent Domain started (connecting)"
            )
            self.status = TunnelStatus(
                mode="ngrok",
                active=True,
                url=url,
                message=msg,
            )
            self._write_public_url(f"{url}/mcp")
        else:
            log_file.close()
            self.status = TunnelStatus(
                mode="ngrok",
                active=False,
                url=local_url,
                message="ngrok exited. Check your Authtoken, Static Domain, and logs/ngrok.log.",
            )
            self._write_public_url(f"{local_url}/mcp")
        return self.status

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None
