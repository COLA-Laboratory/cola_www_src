"""Exercise deploy.sh with local Git remotes only; no GitHub access is allowed."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


DEPLOY_SCRIPT = Path(__file__).resolve().parents[1] / "deploy.sh"


class DeployTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cola deploy test ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.public = self.source / "public"
        self.publisher = self.root / "publisher"
        self.site_remote = self.root / "site.git"
        self.source_remote = self.root / "source.git"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "GIT_ALLOW_PROTOCOL": "file",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Deployment Test",
            "GIT_AUTHOR_EMAIL": "deploy@example.invalid",
            "GIT_COMMITTER_NAME": "Deployment Test",
            "GIT_COMMITTER_EMAIL": "deploy@example.invalid",
            "GIT_TERMINAL_PROMPT": "0",
        }
        for remote in (self.site_remote, self.source_remote):
            self.git(self.root, "init", "--bare", "--initial-branch=main", str(remote))
        self.git(self.root, "clone", str(self.site_remote), str(self.publisher))
        (self.publisher / "index.html").write_text("original site\n")
        self.commit(self.publisher, "Initial site")
        self.git(self.publisher, "push", "origin", "main")

        self.source.mkdir()
        self.git(self.source, "init", "--initial-branch=main")
        self.git(self.source, "remote", "add", "origin", str(self.source_remote))
        self.git(self.source, "submodule", "add", str(self.site_remote), "public")
        shutil.copy2(DEPLOY_SCRIPT, self.source / "deploy.sh")
        (self.source / "site.txt").write_text("original site\n")
        self.commit(self.source, "Initial source")
        self.git(self.source, "push", "origin", "main")
        hugo = self.bin / "hugo"
        hugo.write_text(
            '#!/bin/sh\n'
            'set -eu\n'
            '[ "${FAIL_HUGO:-0}" != 1 ] || exit 42\n'
            'cp site.txt public/index.html\n'
            'if [ -d static ]; then cp -R static/. public/; fi\n'
        )
        hugo.chmod(0o755)

    def run_command(self, cwd, *args, check=True):
        result = subprocess.run(
            args, cwd=cwd, env=self.env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        if check and result.returncode:
            self.fail(f"{args} failed ({result.returncode}):\n{result.stdout}")
        return result

    def git(self, cwd, *args):
        return self.run_command(cwd, "git", *args).stdout.strip()

    def commit(self, cwd, message):
        self.git(cwd, "add", "-A")
        self.git(cwd, "commit", "-m", message)

    def deploy(self, check=True):
        # Run outside the source directory, including spaces in its absolute path.
        return self.run_command(
            self.root, "sh", str(self.source / "deploy.sh"), "Test deployment", check=check
        )

    def prepare_dirty_behind(self):
        (self.publisher / "index.html").write_text("remote site update\n")
        assets = self.publisher / "academicons" / "academicons-1.9.0"
        assets.mkdir(parents=True)
        for name in (".gitattributes", "README.md"):
            (assets / name).write_text(f"remote {name}\n")
        (self.publisher / "remote-only.txt").write_text("preserve this remote file\n")
        self.commit(self.publisher, "Remote updates with new tracked files")
        self.git(self.publisher, "push", "origin", "main")
        self.remote_update = self.git(self.publisher, "rev-parse", "HEAD")

        (self.source / "site.txt").write_text("latest source build\n")
        source_assets = self.source / "static" / "academicons" / "academicons-1.9.0"
        source_assets.mkdir(parents=True)
        for name in (".gitattributes", "README.md"):
            (source_assets / name).write_text(f"local {name}\n")
        self.run_command(self.source, "hugo")

    def assert_deployed(self):
        self.assertEqual(
            self.git(self.site_remote, "show", "main:index.html"), "latest source build"
        )
        self.assertEqual(self.git(self.public, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.source, "status", "--porcelain"), "")
        self.assertEqual(
            self.git(self.source_remote, "rev-parse", "main:public"),
            self.git(self.site_remote, "rev-parse", "main"),
        )

    def test_dirty_public_behind_remote_with_untracked_collisions(self):
        self.prepare_dirty_behind()
        # Existing stashes must not be dropped or mistaken for the new backup.
        self.git(self.public, "stash", "push", "--include-untracked", "-m", "older backup")
        older_backup = self.git(self.public, "rev-parse", "refs/stash")
        self.run_command(self.source, "hugo")
        self.git(self.public, "add", "index.html")
        (self.public / "index.html").write_text("additional unstaged output\n")
        (self.public / "local-only.txt").write_text("recoverable local file\n")

        result = self.deploy()
        self.assertIn("Saved public changes", result.stdout)
        self.assert_deployed()
        self.git(self.public, "merge-base", "--is-ancestor", self.remote_update, "HEAD")
        self.assertEqual(
            (self.public / "remote-only.txt").read_text(), "preserve this remote file\n"
        )
        self.assertEqual(
            (self.public / "academicons/academicons-1.9.0/README.md").read_text(),
            "local README.md\n",
        )
        self.assertEqual(
            self.git(self.public, "show", "stash@{0}:index.html"), "additional unstaged output"
        )
        self.assertEqual(
            self.git(self.public, "show", "stash@{0}^2:index.html"), "latest source build"
        )
        self.assertEqual(
            self.git(self.public, "show", "stash@{0}^3:local-only.txt"), "recoverable local file"
        )
        self.assertEqual(self.git(self.public, "rev-parse", "stash@{1}"), older_backup)
        self.assertIn("Everything up-to-date", self.deploy().stdout)
        self.assertEqual(len(self.git(self.public, "stash", "list").splitlines()), 2)

    def test_dirty_current_public_does_not_need_a_backup(self):
        (self.source / "site.txt").write_text("latest source build\n")
        self.run_command(self.source, "hugo")
        self.deploy()
        self.assert_deployed()
        self.assertEqual(self.git(self.public, "stash", "list"), "")

    def test_detached_public_is_attached_before_deployment(self):
        self.prepare_dirty_behind()
        self.git(self.public, "checkout", "--detach")
        self.deploy()
        self.assert_deployed()
        self.assertEqual(self.git(self.public, "branch", "--show-current"), "main")

    def test_retry_preserves_local_commits_after_a_failed_push(self):
        (self.source / "site.txt").write_text("latest source build\n")
        self.run_command(self.source, "hugo")
        self.commit(self.public, "Previously unpushed build")
        previous_commit = self.git(self.public, "rev-parse", "HEAD")
        self.deploy()
        self.assert_deployed()
        self.assertEqual(self.git(self.site_remote, "rev-parse", "main"), previous_commit)

    def test_diverged_public_stops_without_stashing_or_publishing(self):
        self.prepare_dirty_behind()
        self.commit(self.public, "Diverged local build")
        (self.public / "index.html").write_text("keep this work\n")
        before = self.git(self.public, "status", "--porcelain")
        result = self.deploy(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("has diverged", result.stdout)
        self.assertEqual(self.git(self.public, "status", "--porcelain"), before)
        self.assertEqual(self.git(self.public, "stash", "list"), "")
        self.assertEqual(self.git(self.site_remote, "rev-parse", "main"), self.remote_update)

    def test_failed_push_check_does_not_touch_local_changes(self):
        self.prepare_dirty_behind()
        before = self.git(self.public, "status", "--porcelain")
        self.git(self.source, "remote", "set-url", "--push", "origin", str(self.root / "missing.git"))
        result = self.deploy(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git(self.public, "status", "--porcelain"), before)
        self.assertEqual(self.git(self.public, "stash", "list"), "")

    def test_failed_build_keeps_backup_and_does_not_publish(self):
        self.prepare_dirty_behind()
        source_tip = self.git(self.source_remote, "rev-parse", "main")
        self.env["FAIL_HUGO"] = "1"
        result = self.deploy(check=False)
        self.assertEqual(result.returncode, 42)
        self.assertIn("Saved public changes", result.stdout)
        self.assertEqual(self.git(self.site_remote, "rev-parse", "main"), self.remote_update)
        self.assertEqual(self.git(self.source_remote, "rev-parse", "main"), source_tip)
        self.assertEqual(
            self.git(self.public, "show", "stash@{0}:index.html"), "latest source build"
        )
        self.assertEqual(
            self.git(self.public, "show", "stash@{0}^3:academicons/academicons-1.9.0/README.md"),
            "local README.md",
        )

    def test_non_main_source_branch_stops_before_publishing(self):
        self.git(self.source, "switch", "-c", "preview")
        result = self.deploy(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("source repository's main branch", result.stdout)


if __name__ == "__main__":
    unittest.main()
