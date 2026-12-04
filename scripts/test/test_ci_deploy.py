"""Exercise the SSH boundary without accessing a server or real secrets."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "ci_deploy.sh"


class DeploymentBoundaryTests(unittest.TestCase):
    def run_deploy(self, *, ssh_exit=0, ssh_output=None, **overrides):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ssh = root / "ssh"
            ssh.write_text(
                '#!/bin/bash\n'
                'printf "%s\\n" ' + shlex.quote(ssh_output or
                    'connection failed for private-host.example with private-key') + ' >&2\n'
                'if [[ "$*" == *"bash -s"* ]]; then\n'
                '  cat > "$RUNNER_TEMP/remote-script"\n'
                'else cat > "$RUNNER_TEMP/uploaded-bundle"; fi\n'
                f'exit {ssh_exit}\n'
            )
            ssh.chmod(0o700)
            archive = root / "frontend.tar.gz"
            archive.write_bytes(b"mock frontend archive")
            env = {
                **os.environ,
                "PATH": f"{root}:{os.environ['PATH']}",
                "RUNNER_TEMP": temporary,
                "SSH_HOST": "private-host.example",
                "SSH_USER": "deployer",
                "SSH_PRIVATE_KEY": "private-key",
                "SSH_KNOWN_HOSTS": "private-host.example ssh-ed25519 fake-host-key",
                "DEPLOY_REPO_PATH": "/srv/tippspiel",
                "GITHUB_SHA": "a" * 40,
                "DEPLOY_FRONTEND_ARCHIVE": str(archive),
                **overrides,
            }
            result = subprocess.run(
                ["bash", str(SCRIPT)], env=env, text=True, capture_output=True,
            )
            self.assertNotIn("private-host.example", result.stdout + result.stderr)
            self.assertNotIn("private-key", result.stdout + result.stderr)
            self.assertEqual(list(root.glob("tippspiel-deploy.*")), [])
            if result.returncode == 0:
                self.assertEqual((root / "uploaded-bundle").read_bytes(), archive.read_bytes())
                self.assertIn('".git/frontend-builds/$2.tar.gz"',
                              (root / "remote-script").read_text())
            called = (root / "uploaded-bundle").exists() or (root / "remote-script").exists()
            return result, called

    def test_ssh_failure_does_not_disclose_connection_details(self):
        result, called = self.run_deploy(ssh_exit=255)
        self.assertTrue(called)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Connection details withheld", result.stderr)

    def test_success_does_not_forward_remote_output(self):
        result, called = self.run_deploy()
        self.assertTrue(called)
        self.assertEqual(result.returncode, 0)
        self.assertIn("completed", result.stdout)

    def test_injected_settings_are_rejected_before_ssh(self):
        for setting, value in [
            ("SSH_HOST", "server\nProxyCommand malicious"),
            ("DEPLOY_REPO_PATH", "/srv/project'; touch /tmp/injected; '"),
            ("SSH_USER", "-oProxyCommand=malicious"),
            ("GITHUB_SHA", "main; malicious"),
        ]:
            with self.subTest(setting=setting):
                result, called = self.run_deploy(**{setting: value})
                self.assertFalse(called)
                self.assertNotEqual(result.returncode, 0)

    def test_missing_secret_fails_before_ssh(self):
        result, called = self.run_deploy(SSH_PRIVATE_KEY="")
        self.assertFalse(called)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SSH_PRIVATE_KEY", result.stderr)

    def test_missing_bundle_fails_before_ssh(self):
        result, called = self.run_deploy(DEPLOY_FRONTEND_ARCHIVE="")
        self.assertFalse(called)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Missing frontend bundle", result.stderr)

    def test_authentication_failure_has_a_safe_diagnostic(self):
        result, _ = self.run_deploy(
            ssh_exit=255,
            ssh_output="deployer@private-host.example: Permission denied (publickey).",
        )
        self.assertIn("SSH authentication failed", result.stderr)

    def test_host_key_failure_has_a_safe_diagnostic(self):
        result, _ = self.run_deploy(
            ssh_exit=255,
            ssh_output="Host key verification failed for private-host.example",
        )
        self.assertIn("SSH host verification failed", result.stderr)

    def test_remote_stage_is_reported_without_forwarding_other_output(self):
        result, _ = self.run_deploy(
            ssh_exit=1,
            ssh_output="TIPPSPIEL_DEPLOY_STAGE=checkout\nprivate-host.example private-key",
        )
        self.assertIn("Server checkout preparation failed", result.stderr)

    def test_unknown_stage_cannot_forward_secrets(self):
        result, _ = self.run_deploy(
            ssh_exit=1,
            ssh_output="TIPPSPIEL_DEPLOY_STAGE=private-host.example private-key",
        )
        self.assertNotEqual(result.returncode, 0)

    def test_other_failure_categories_stay_private(self):
        cases = [
            ('Load key "private-key": error in libcrypto',
             "SSH private key could not be loaded"),
            ('ssh: connect to host private-host.example port 22: Connection timed out',
             "SSH connection could not be established"),
            ('TIPPSPIEL_DEPLOY_STAGE=checkout\nTIPPSPIEL_DEPLOY_STAGE=repository',
             "Server repository update failed"),
            ('TIPPSPIEL_DEPLOY_STAGE=repository\nTIPPSPIEL_DEPLOY_STAGE=deployment',
             "Server deployment script failed"),
        ]
        for output, expected in cases:
            with self.subTest(expected=expected):
                result, _ = self.run_deploy(ssh_exit=1, ssh_output=output)
                self.assertIn(expected, result.stderr)
