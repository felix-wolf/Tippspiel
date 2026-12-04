"""Run the real deployment script's preflight in an isolated checkout."""
import os
import io
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import tempfile
import tarfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "deploy_production.sh"


class ProductionPreflightTests(unittest.TestCase):
    def run_preflight(self, *, database="existing", bundle="complete", sudo_exit=0,
                      full=False, health_exit=0, migration_exit=0, legacy_layout=False,
                      missing_web_root=False, real_current_directory=False):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "scripts").mkdir()
            (root / "frontend").mkdir()
            (root / "backend").mkdir()
            web_root = root / "web"
            initial = web_root / "releases/initial"
            (initial / "assets").mkdir(parents=True)
            (initial / "index.html").write_text("old frontend")
            (initial / "assets/old.js").write_text("old asset")
            if real_current_directory:
                (web_root / "current").mkdir()
            elif legacy_layout:
                shutil.copytree(initial / "assets", web_root / "assets")
            else:
                (web_root / "current").symlink_to("releases/initial")
            script = root / "scripts/deploy_production.sh"
            script.write_text(SCRIPT.read_text())
            archive = root / "frontend.tar.gz"
            if bundle != "missing":
                with tarfile.open(archive, "w:gz") as output:
                    for asset in ("index.html", "firebase-messaging-sw.js",
                                  "assets/icon-192x192.png", "assets/icon-512x512.png"):
                        if bundle == "incomplete" and asset == "index.html":
                            continue
                        entry = tarfile.TarInfo(asset)
                        entry.size = 4
                        output.addfile(entry, io.BytesIO(b"test"))
            database_path = root / "private-database.db"
            if database == "existing":
                with sqlite3.connect(database_path) as connection:
                    connection.execute("CREATE TABLE fixture (value TEXT)")
                    connection.execute("INSERT INTO fixture VALUES ('preserved')")
            if database == "relative":
                database_path = Path("private-database.db")
            config = root / "backend.env"
            config.write_text(
                'TIPPSPIEL_SECRET_KEY=private-signing-key\n'
                'TIPPSPIEL_PASSWORD_SALT=private-salt\n'
                f'TIPPSPIEL_DB_PATH={shlex.quote(str(database_path))}\n'
                f'TIPPSPIEL_WEB_ROOT={shlex.quote(str(root / "missing-web" if missing_web_root else web_root))}\n'
            )
            systemctl = root / "systemctl"
            systemctl.write_text('#!/bin/bash\n[[ "$*" == "is-active --quiet tippspiel_backend" ]]\n')
            systemctl.chmod(0o700)
            # Redirect only the server config read. All preflight checks and
            # their ordering still execute in the real, unmodified script.
            harness = root / "harness.sh"
            harness.write_text(
                'source() {\n'
                '  if [[ "$1" == /etc/tippspiel/backend.env ]]; then\n'
                '    builtin source "$TEST_BACKEND_CONFIG"\n'
                '  else builtin source "$@"; fi\n'
                '}\n'
                'sudo() {\n'
                '  for action in stop start; do\n'
                '    if [[ "$*" == "-n -l -- $TEST_SYSTEMCTL $action tippspiel_backend" ]]; then\n'
                '      echo "permission:$action" >> "$TEST_CALLS"\n'
                f'      return {sudo_exit}\n'
                '    elif [[ "$*" == "-n $TEST_SYSTEMCTL $action tippspiel_backend" ]]; then\n'
                '      echo "service:$action" >> "$TEST_CALLS"; return 0\n'
                '    fi\n'
                '  done\n'
                '  echo forbidden-sudo >> "$TEST_CALLS"; return 95\n'
                '}\n'
                'uv() {\n'
                '  if [[ "$1" == sync ]]; then\n'
                '    echo dependencies >> "$TEST_CALLS"\n'
                '    [[ "$TEST_FULL_DEPLOY" == 1 ]] || exit 99\n'
                '  elif [[ "$4" == - ]]; then shift 3; command python3 "$@"\n'
                '  else\n'
                '    echo migrate >> "$TEST_CALLS"\n'
                f'    return {migration_exit}\n'
                '  fi\n'
                '}\n'
                'git() { [[ "$*" == "rev-parse HEAD" ]] && printf "%040d\\n" 1; }\n'
                'npm() { echo npm >> "$TEST_CALLS"; exit 99; }\n'
                f'curl() {{ return {health_exit}; }}\n'
                'flock() { :; }\n'
                'sleep() { :; }\n'
                # macOS mv lacks GNU -T; use the same rename syscall semantics.
                'if [[ "$(uname -s)" == Darwin ]]; then\n'
                '  mv() {\n'
                '    if [[ "$1" == -Tf ]]; then\n'
                '      command python3 -c "import os,sys; os.replace(sys.argv[1], sys.argv[2])" "$2" "$3"\n'
                '    else command mv "$@"; fi\n'
                '  }\n'
                'fi\n'
            )
            result = subprocess.run(
                ["bash", str(script), str(archive)], text=True, capture_output=True,
                env={**os.environ, "BASH_ENV": str(harness),
                     "PATH": f"{root}:{os.environ['PATH']}",
                     "TEST_SYSTEMCTL": str(systemctl),
                     "TEST_FULL_DEPLOY": "1" if full else "0",
                     "TEST_BACKEND_CONFIG": str(config),
                     "TEST_CALLS": str(root / "calls")},
            )
            output = result.stdout + result.stderr
            for value in (str(database_path), "private-signing-key", "private-salt"):
                self.assertNotIn(value, output)
            calls = (root / "calls").read_text() if (root / "calls").exists() else ""
            if full:
                self.assertNotIn("forbidden-sudo", calls)
                self.assertNotIn("npm", calls)
                with sqlite3.connect(next((root / ".git/database-backups").glob("*.db"))) as backup:
                    self.assertEqual(backup.execute("SELECT value FROM fixture").fetchone(),
                                     ("preserved",))
                if health_exit == 0 and migration_exit == 0:
                    self.assertEqual((web_root / "current/index.html").read_text(), "test")
                    self.assertEqual((web_root / "current/assets/old.js").read_text(), "old asset")
                    self.assertNotEqual(os.readlink(web_root / "current"), "releases/initial")
                else:
                    self.assertEqual(os.readlink(web_root / "current"), "releases/initial")
                    self.assertEqual((web_root / "current/index.html").read_text(), "old frontend")
                self.assertTrue((initial / "index.html").exists())
            return result, calls

    def test_relative_database_path_reports_actionable_error(self):
        result, calls = self.run_preflight(database="relative")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("TIPPSPIEL_DB_PATH must be an absolute path", result.stderr)
        self.assertEqual(calls, "")

    def test_missing_database_reports_actionable_error(self):
        result, calls = self.run_preflight(database="missing")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Production database does not exist", result.stderr)
        self.assertEqual(calls, "")

    def test_missing_bundle_reports_actionable_error(self):
        result, calls = self.run_preflight(bundle="missing")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Missing uploaded frontend bundle", result.stderr)
        self.assertEqual(calls, "")

    def test_incomplete_bundle_is_rejected_before_dependency_changes(self):
        result, calls = self.run_preflight(bundle="incomplete")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing index.html", result.stderr)
        self.assertEqual(calls, "")

    def test_missing_release_directory_fails_before_sudo_or_dependency_changes(self):
        result, calls = self.run_preflight(missing_web_root=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Frontend release directory must exist", result.stderr)
        self.assertEqual(calls, "")

    def test_current_directory_is_not_overwritten(self):
        result, calls = self.run_preflight(real_current_directory=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Frontend current path must be a symlink", result.stderr)
        self.assertEqual(calls, "")

    def test_sudo_failure_reports_actionable_error_before_dependency_changes(self):
        result, calls = self.run_preflight(sudo_exit=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Passwordless service permission check failed", result.stderr)
        self.assertEqual(calls, "permission:stop\n")

    def test_valid_bundle_needs_no_server_frontend_config_or_npm(self):
        result, calls = self.run_preflight()
        self.assertEqual(result.returncode, 99)
        self.assertEqual(calls, "permission:stop\npermission:start\ndependencies\n")

    def test_deployment_backs_up_database_and_publishes_with_only_service_sudo(self):
        result, calls = self.run_preflight(full=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, "permission:stop\npermission:start\ndependencies\nservice:stop\nmigrate\nservice:start\n")

    def test_failed_health_check_preserves_current_frontend(self):
        result, _ = self.run_preflight(full=True, health_exit=1)
        self.assertNotEqual(result.returncode, 0)

    def test_first_release_retains_assets_from_existing_static_directory(self):
        result, _ = self.run_preflight(full=True, legacy_layout=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_failed_migration_preserves_frontend_and_does_not_restart_backend(self):
        result, calls = self.run_preflight(full=True, migration_exit=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("service:start", calls)
