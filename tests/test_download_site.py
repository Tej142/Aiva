import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import aiva_server
from scripts import release as release_script


class TestPublicDownloadSite(unittest.TestCase):
    def setUp(self):
        aiva_server.app.config["TESTING"] = True
        self.client = aiva_server.app.test_client()
        self.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_root_serves_public_download_page_with_security_headers(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Your AI Work Assistant", html)
        self.assertIn("Download for Windows", html)
        self.assertIn("Android: coming soon", html)
        self.assertIn('aria-disabled="true"', html)
        self.assertNotIn("fonts.googleapis.com", html)
        self.assertNotIn("fonts.gstatic.com", html)
        self.assertNotIn("cdn.jsdelivr.net", html)
        self.assertIn("no-cache", resp.headers.get("Cache-Control", ""))
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)

    def test_static_assets_and_self_hosted_fonts_serve_cleanly(self):
        for path in ("/styles.css", "/app.js", "/favicon.svg"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, msg=f"Missing static asset {path}")
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("max-age=", resp.headers.get("Cache-Control", ""))
            resp.close()

        css_resp = self.client.get("/styles.css")
        css = css_resp.get_data(as_text=True)
        css_resp.close()
        self.assertNotIn("fonts.googleapis.com", css)
        self.assertIn("--bg-page", css)

        font_resp = self.client.get("/fonts/Outfit-Light.woff2")
        self.assertEqual(font_resp.status_code, 200)
        self.assertIn("immutable", font_resp.headers.get("Cache-Control", ""))
        self.assertGreater(len(font_resp.data), 1000)
        font_resp.close()

        inter_resp = self.client.get("/fonts/Inter-Regular.woff2")
        self.assertEqual(inter_resp.status_code, 200)
        self.assertGreater(len(inter_resp.data), 1000)
        inter_resp.close()

    def test_releases_latest_endpoints_match_real_binary(self):
        exe_path = os.path.join(self.root, "storage", "downloads", "AIVA-Setup.exe")
        self.assertTrue(os.path.isfile(exe_path), "AIVA-Setup.exe should exist in storage/downloads")

        expected_size = os.path.getsize(exe_path)
        digest = hashlib.sha256()
        with open(exe_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        expected_sha256 = digest.hexdigest()

        apk_path = next(
            (p for p in (
                os.path.join(self.root, "storage", "downloads", "AIVA-Android.apk"),
                os.path.join(self.root, "storage", "downloads", "AIVA.apk"),
            ) if os.path.isfile(p)),
            None,
        )
        apk_expected_size = os.path.getsize(apk_path) if apk_path else None
        apk_expected_sha = None
        if apk_path:
            apk_digest = hashlib.sha256()
            with open(apk_path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    apk_digest.update(chunk)
            apk_expected_sha = apk_digest.hexdigest()

        for endpoint in ("/api/releases/latest", "/latest.json", "/releases.json"):
            resp = self.client.get(endpoint)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("no-cache", resp.headers.get("Cache-Control", ""))
            payload = resp.get_json()
            win = payload["platforms"]["windows"]
            android = payload["platforms"]["android"]
            self.assertEqual(win["url"], "/downloads/AIVA-Setup.exe")
            self.assertEqual(win["size_bytes"], expected_size)
            self.assertEqual(win["sha256"], expected_sha256)
            if apk_path:
                apk_name = os.path.basename(apk_path)
                self.assertEqual(android["url"], f"/downloads/{apk_name}")
                self.assertEqual(android["size_bytes"], apk_expected_size)
                self.assertEqual(android["sha256"], apk_expected_sha)
            else:
                self.assertIsNone(android["url"])

    def test_dynamic_release_fallback_when_latest_json_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            sample_exe = os.path.join(tmpdir, "AIVA-Setup.exe")
            payload = b"MZ-AIVA-TEST-BINARY"
            with open(sample_exe, "wb") as fh:
                fh.write(payload)
            expected_sha = hashlib.sha256(payload).hexdigest()

            with patch.object(aiva_server, "DOWNLOADS_DIR", tmpdir):
                resp = self.client.get("/api/releases/latest")
                self.assertEqual(resp.status_code, 200)
                data = resp.get_json()
                win = data["platforms"]["windows"]
                self.assertEqual(win["size_bytes"], len(payload))
                self.assertEqual(win["sha256"], expected_sha)
                self.assertEqual(win["url"], "/downloads/AIVA-Setup.exe")
                self.assertIsNone(data["platforms"]["android"]["url"])

    def test_downloads_route_streams_attachment_and_blocks_traversal(self):
        resp = self.client.get("/downloads/AIVA-Setup.exe")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("no-store", resp.headers.get("Cache-Control", ""))
        self.assertEqual(
            int(resp.headers.get("Content-Length", "0")),
            os.path.getsize(os.path.join(self.root, "storage", "downloads", "AIVA-Setup.exe")),
        )
        resp.close()

        bad = self.client.get("/downloads/../../aiva_server.py")
        self.assertEqual(bad.status_code, 404)
        wrong_ext = self.client.get("/downloads/latest.json")
        self.assertEqual(wrong_ext.status_code, 404)

    def test_existing_download_and_health_apis_and_old_ui_preserved(self):
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        status = self.client.get("/api/status")
        self.assertEqual(status.status_code, 200)
        legacy_dl = self.client.get("/download/windows-agent")
        self.assertEqual(legacy_dl.status_code, 200)
        self.assertIn("attachment", legacy_dl.headers.get("Content-Disposition", ""))
        legacy_dl.close()

        for old_rel in ("ui/index.html", "ui/app.js", "ui/style.css", "ui/tokens.css", "ui/voice-manager.js"):
            self.assertTrue(os.path.isfile(os.path.join(self.root, old_rel)), msg=f"Expected old HUD file preserved: {old_rel}")

    def test_release_script_publish_release_updates_manifest(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_exe = os.path.join(tmpdir, "build.exe")
            apk_src = os.path.join(tmpdir, "build.apk")
            with open(src_exe, "wb") as fh:
                fh.write(b"win-binary-123")
            with open(apk_src, "wb") as fh:
                fh.write(b"apk-binary-456")

            dl_dir = os.path.join(tmpdir, "downloads")
            manifest_file = os.path.join(dl_dir, "latest.json")
            with patch.object(release_script, "DOWNLOADS_DIR", dl_dir), patch.object(release_script, "LATEST_JSON_PATH", manifest_file):
                e1 = release_script.publish_release(
                    platform="windows",
                    src_file=src_exe,
                    version="2.1.0",
                    filename="AIVA-Setup.exe",
                    release_date="2026-12-03",
                )
                self.assertEqual(e1["version"], "2.1.0")
                with open(manifest_file, "r", encoding="utf-8") as fh:
                    m1 = json.load(fh)
                self.assertEqual(m1["platforms"]["windows"]["version"], "2.1.0")
                self.assertIsNone(m1["platforms"]["android"]["url"])

                e2 = release_script.publish_release(
                    platform="android",
                    src_file=apk_src,
                    version="1.2.0",
                    filename="AIVA-Android.apk",
                    release_date="2026-12-03",
                )
                self.assertEqual(e2["version"], "1.2.0")
                with open(manifest_file, "r", encoding="utf-8") as fh:
                    m2 = json.load(fh)
                self.assertEqual(m2["platforms"]["android"]["version"], "1.2.0")
                self.assertEqual(m2["platforms"]["android"]["url"], "/downloads/AIVA-Android.apk")
                self.assertEqual(m2["platforms"]["windows"]["version"], "2.1.0")


if __name__ == "__main__":
    unittest.main()
