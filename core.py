#!/usr/bin/env python3
"""
SteamUnlocker Core — Download + install SteamDaddy-style unlocks.
Primary: Contrary API (fast, no Steam login).
Fallback: Steam protocol (CM/CDN direct, works when API is down).
Auto-detects Steam installation on any PC.
"""

import io
import json
import os
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import requests


def detect_steam_path() -> Optional[str]:
    """
    Auto-detect Steam installation on any Windows PC.
    Checks registry, common paths, and environment.
    Returns the Steam root path or None.
    """
    import winreg

    # 1. Registry (most reliable)
    reg_paths = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Valve\Steam", "InstallPath"),
    ]
    for hkey, subkey, value in reg_paths:
        try:
            with winreg.OpenKey(hkey, subkey) as key:
                path, _ = winreg.QueryValueEx(key, value)
                if path and Path(path).exists():
                    return str(path)
        except Exception:
            pass

    # 2. Common install locations
    common_paths = [
        r"C:\Program Files (x86)\Steam",
        r"C:\Program Files\Steam",
        r"D:\Program Files (x86)\Steam",
        r"D:\Program Files\Steam",
        r"E:\Program Files (x86)\Steam",
        str(Path.home() / "Steam"),
        str(Path.home() / "Desktop" / "Steam"),
    ]
    for p in common_paths:
        if Path(p).exists() and (Path(p) / "steam.exe").exists():
            return str(p)

    return None


@dataclass
class UnlockResult:
    app_id: int
    success: bool
    lua_file: Optional[str] = None
    manifests: list = field(default_factory=list)
    error: Optional[str] = None
    source: Optional[str] = None  # "contrary_api" or "steam_protocol"


class SteamUnlocker:
    def __init__(
        self,
        steam_root: Optional[str] = None,
        api_url: str = "https://steamdaddy.duckdns.org/api/download/{app_id}",
        api_token: str = "SD-7563-8BE3",
        user_agent: str = "SteamDaddy-Plugin/4.0.7",
    ):
        # Auto-detect Steam if not provided
        if steam_root:
            self.steam_root = Path(steam_root)
        else:
            detected = detect_steam_path()
            self.steam_root = Path(detected) if detected else Path(r"C:\Program Files (x86)\Steam")

        self.api_url = api_url
        self.api_token = api_token
        self.user_agent = user_agent

        self.lua_dir = self.steam_root / "config" / "stplug-in"
        self.depotcache = self.steam_root / "depotcache"
        self.sd_depotcache = self.steam_root / "steamdaddy" / "depotcache"

    # ── Primary: Contrary API ───────────────────────────────────────────

    def download_payload(self, app_id: int) -> bytes:
        url = self.api_url.format(app_id=app_id)
        headers = {
            "User-Agent": self.user_agent,
            "X-Daddy-Token": self.api_token,
        }
        r = requests.get(url, headers=headers, timeout=30)
        r.raise_for_status()
        return r.content

    def _install_from_zip(self, app_id: int, payload: bytes) -> UnlockResult:
        result = UnlockResult(app_id=app_id, success=False, source="contrary_api")

        try:
            z = zipfile.ZipFile(io.BytesIO(payload))
        except zipfile.BadZipFile:
            result.error = "Payload is not a valid zip"
            return result

        # Lua script -> stplug-in/
        lua_name = f"{app_id}.lua"
        if lua_name in z.namelist():
            self.lua_dir.mkdir(parents=True, exist_ok=True)
            lua_path = self.lua_dir / lua_name
            lua_path.write_bytes(z.read(lua_name))
            result.lua_file = str(lua_path)

        # Manifests -> both depotcache locations
        manifests = [n for n in z.namelist() if n.endswith(".manifest")]
        for name in manifests:
            data = z.read(name)
            for dst_dir in (self.depotcache, self.sd_depotcache):
                dst_dir.mkdir(parents=True, exist_ok=True)
                dst = dst_dir / name
                dst.write_bytes(data)
                result.manifests.append(str(dst))

        if not result.lua_file and not result.manifests:
            result.error = "No Lua script or manifests found in payload"
            return result

        result.success = True
        return result

    # ── Fallback: Steam Protocol ────────────────────────────────────────

    def _resolve_via_steam_protocol(self, app_id: int) -> UnlockResult:
        """
        Download manifests directly from Steam CDN via CM protocol.
        Requires steamctl (ValvePython/steam).
        """
        result = UnlockResult(app_id=app_id, success=False, source="steam_protocol")

        try:
            from steam.client import SteamClient
            from steam.client.cdn import CDNClient
            from steam.enums import EResult
        except ImportError:
            result.error = "steamctl not installed. Run: pip install steamctl"
            return result

        client = SteamClient()
        try:
            if not client.connect():
                result.error = "Failed to connect to Steam CM"
                return result

            login_result = client.anonymous_login()
            if login_result != EResult.OK:
                result.error = f"Anonymous login failed: {login_result}"
                return result

            cdn = CDNClient(client)

            # Get app depot info via PICS (works with anonymous login)
            try:
                product_info = client.get_product_info([app_id])
                app_data = product_info.get("apps", {}).get(app_id, {})
                depots = app_data.get("depots", {})
            except Exception as e:
                result.error = f"Failed to get depot info: {e}"
                return result

            # Filter to numeric depots that have manifest data
            numeric_depots = {}
            for depot_id_str, depot_data in depots.items():
                if not isinstance(depot_data, dict):
                    continue
                manifests = depot_data.get("manifests", {})
                if not manifests:
                    continue
                try:
                    numeric_depots[int(depot_id_str)] = depot_data
                except ValueError:
                    continue

            if not numeric_depots:
                result.error = f"No depots with manifests found for app {app_id}"
                return result

            applied = 0
            for depot_id, depot_data in numeric_depots.items():
                manifests = depot_data.get("manifests", {})
                branch = manifests.get("public") or manifests.get("windows") or next(iter(manifests.values()), None)

                if not branch:
                    continue

                manifest_gid = int(branch["gid"])

                # Get manifest request code
                try:
                    request_code = cdn.get_manifest_request_code(app_id, depot_id, manifest_gid)
                except Exception as e:
                    result.error = f"Manifest code failed for depot {depot_id}: {e}"
                    continue

                # Download manifest
                try:
                    manifest = cdn.get_manifest(
                        app_id, depot_id, manifest_gid,
                        manifest_request_code=request_code,
                        decrypt=True,
                    )
                except Exception as e:
                    result.error = f"Manifest download failed for depot {depot_id}: {e}"
                    continue

                # Serialize to raw bytes (depotcache format)
                manifest_bytes = manifest.serialize(compress=False)
                manifest_name = f"{depot_id}_{manifest_gid}.manifest"

                # Write to both depotcache locations
                for dst_dir in (self.depotcache, self.sd_depotcache):
                    dst_dir.mkdir(parents=True, exist_ok=True)
                    dst = dst_dir / manifest_name
                    dst.write_bytes(manifest_bytes)
                    result.manifests.append(str(dst))

                applied += 1

            if applied == 0:
                result.error = "No manifests downloaded via Steam protocol"
                return result

            result.success = True
            return result

        finally:
            try:
                client.disconnect()
            except Exception:
                pass

    # ── Full flow: primary + fallback ───────────────────────────────────

    def unlock(self, app_id: int) -> UnlockResult:
        # Try Contrary API first
        api_error = None
        try:
            payload = self.download_payload(app_id)
            result = self._install_from_zip(app_id, payload)
            if result.success:
                return result
        except Exception as e:
            api_error = str(e)

        # Fall back to Steam protocol
        try:
            result = self._resolve_via_steam_protocol(app_id)
            if result.success:
                return result
        except Exception as e:
            # Combine errors
            combined = f"Contrary API failed: {api_error}; Steam protocol failed: {e}"
            return UnlockResult(app_id=app_id, success=False, error=combined)

        # Both failed
        if api_error:
            return UnlockResult(app_id=app_id, success=False, error=api_error)
        return UnlockResult(app_id=app_id, success=False, error="Both Contrary API and Steam protocol failed")

    # ── Verify ────────────────────────────────────────────────────────────

    def verify_installed(self, app_id: int) -> dict:
        """Check if files exist for this app."""
        lua = self.lua_dir / f"{app_id}.lua"
        manifests = []
        for d in (self.depotcache, self.sd_depotcache):
            if d.exists():
                for f in d.glob("*.manifest"):
                    # Manifest filename format: depotid_manifestgid.manifest
                    # Check if any manifest belongs to this app's depots
                    manifests.append(str(f))
        return {
            "lua_exists": lua.exists(),
            "lua_path": str(lua) if lua.exists() else None,
            "manifests": manifests,
        }

    # ── Search by Game Name ──────────────────────────────────────────────

    def search_games(self, query: str, limit: int = 10) -> list[tuple[int, str]]:
        """
        Search Steam store for games matching query.
        Returns list of (app_id, name) tuples.
        """
        import requests

        url = "https://store.steampowered.com/api/storesearch/"
        params = {"term": query, "cc": "us", "l": "en"}
        try:
            r = requests.get(url, params=params, timeout=15)
            r.raise_for_status()
            data = r.json()
        except Exception:
            return []

        results = []
        for item in data.get("items", [])[:limit]:
            app_id = item.get("id")
            name = item.get("name", "")
            if app_id and name:
                results.append((app_id, name))
        return results
