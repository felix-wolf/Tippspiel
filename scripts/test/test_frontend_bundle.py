"""Check production packaging without real credentials or an npm installation."""
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "build_frontend_ci.sh"
SETTINGS = (
    "VITE_FIREBASE_API_KEY", "VITE_FIREBASE_AUTH_DOMAIN",
    "VITE_FIREBASE_PROJECT_ID", "VITE_FIREBASE_STORAGE_BUCKET",
    "VITE_FIREBASE_MESSAGING_SENDER_ID", "VITE_FIREBASE_APP_ID",
    "VITE_FIREBASE_MEASUREMENT_ID",
)


class FrontendBundleTests(unittest.TestCase):
    def run_build(self, missing=None):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "scripts").mkdir()
            (root / "frontend/src/assets/icons").mkdir(parents=True)
            script = root / "scripts/build_frontend_ci.sh"
            script.write_text(SCRIPT.read_text())
            for name in ("icon-192x192.png", "icon-512x512.png"):
                (root / "frontend/src/assets/icons" / name).write_bytes(b"icon")
            (root / "frontend/firebase-messaging-sw.js").write_text("// worker")
            (root / "frontend/.env.local").write_text("DO_NOT_PACKAGE=private-value")
            npm = root / "npm"
            npm.write_text(
                '#!/bin/bash\nset -eu\n'
                '[[ "$*" == "run build" ]]\n'
                'mkdir -p dist/assets\n'
                'echo "<html></html>" > dist/index.html\n'
                'echo "// application" > dist/assets/app.js\n'
            )
            npm.chmod(0o700)
            env = {
                **os.environ,
                **{name: "browser-setting" for name in SETTINGS},
                "PATH": f"{root}:{os.environ['PATH']}",
                "RUNNER_TEMP": temporary,
            }
            if missing:
                env.pop(missing)
            result = subprocess.run(["bash", str(script)], env=env,
                                    capture_output=True, text=True)
            archive = root / "frontend.tar.gz"
            members = set()
            if archive.exists():
                with tarfile.open(archive) as bundle:
                    members = {member.name.removeprefix("./") for member in bundle
                               if member.isfile()}
            self.assertNotIn("browser-setting", result.stdout + result.stderr)
            return result, members

    def test_bundle_includes_website_worker_and_icons_without_env_files(self):
        result, members = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(members, {"index.html", "assets/app.js",
                                  "firebase-messaging-sw.js", "assets/icon-192x192.png",
                                  "assets/icon-512x512.png"})

    def test_missing_browser_setting_stops_before_packaging(self):
        result, members = self.run_build(missing="VITE_FIREBASE_PROJECT_ID")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("VITE_FIREBASE_PROJECT_ID", result.stderr)
        self.assertEqual(members, set())
