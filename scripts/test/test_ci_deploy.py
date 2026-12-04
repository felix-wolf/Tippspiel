"""Exercise the SSH boundary without accessing a server or real secrets."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "ci_deploy.sh"


class DeploymentBoundaryTests(unittest.TestCase):
    def run_deploy(self, *, ssh_exit=0, **overrides):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ssh = root / "ssh"
            ssh.write_text(
                '#!/bin/bash\n'
                'echo "connection failed for private-host.example with private-key" >&2\n'
                'cat > "$RUNNER_TEMP/remote-script"\n'
                f'exit {ssh_exit}\n'
            )
            ssh.chmod(0o700)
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
                **overrides,
            }
            result = subprocess.run(
                ["bash", str(SCRIPT)], env=env, text=True, capture_output=True,
            )
            self.assertNotIn("private-host.example", result.stdout + result.stderr)
            self.assertNotIn("private-key", result.stdout + result.stderr)
            self.assertEqual(list(root.glob("tippspiel-deploy.*")), [])
            return result, (root / "remote-script").exists()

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
