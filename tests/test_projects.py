import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.projects import ProjectResolver, git_toplevel


class RecordingGitRoot:
    def __init__(self, roots):
        self.roots, self.calls = roots, []

    def __call__(self, cwd):
        self.calls.append(cwd)
        return self.roots.get(cwd)


class ProjectResolverTest(unittest.TestCase):
    def test_uses_git_root(self):
        resolver = ProjectResolver(git_root=RecordingGitRoot({"/r/src": "/r"}))
        self.assertEqual(resolver.root_for("/r/src"), "/r")

    def test_falls_back_to_the_directory_outside_git(self):
        self.assertEqual(ProjectResolver(git_root=RecordingGitRoot({})).root_for("/w/byte"), "/w/byte")

    def test_empty_directory_never_runs_git(self):
        git_root = RecordingGitRoot({})
        self.assertEqual(ProjectResolver(git_root=git_root).root_for(""), "")
        self.assertEqual(git_root.calls, [])

    def test_caches_until_ttl_expires(self):
        now, git_root = [100.0], RecordingGitRoot({"/r/src": "/r"})
        resolver = ProjectResolver(git_root=git_root, ttl=60, clock=lambda: now[0])
        resolver.root_for("/r/src")
        now[0] = 159.0
        resolver.root_for("/r/src")
        self.assertEqual(len(git_root.calls), 1)
        now[0] = 160.0
        resolver.root_for("/r/src")
        self.assertEqual(len(git_root.calls), 2)


class RealGitIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(os.path.realpath(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_finding_the_repo_starts_no_process(self):
        (self.base / "pawpy" / ".git").mkdir(parents=True)
        with mock.patch("subprocess.Popen", side_effect=AssertionError("started a process")):
            self.assertEqual(git_toplevel(str(self.base / "pawpy")), str(self.base / "pawpy"))

    def test_a_worktree_inside_a_repo_resolves_to_the_worktree(self):
        (self.base / ".git").mkdir()
        worktree = self.base / ".worktrees" / "branch"
        (worktree / "src").mkdir(parents=True)
        (worktree / ".git").write_text("gitdir: elsewhere\n")  # a linked worktree's .git is a file
        self.assertEqual(git_toplevel(str(worktree / "src")), str(worktree))

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_subdirectory_of_a_repo_resolves_to_the_repo(self):
        repo = self.base / "pawpy"
        (repo / "src" / "deep").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        self.assertEqual(ProjectResolver().root_for(str(repo / "src" / "deep")), str(repo))
        os.symlink(repo / "src", self.base / "link")  # a path reached through a link resolves to the physical top, as git reports it
        self.assertEqual(ProjectResolver().root_for(str(self.base / "link" / "deep")), str(repo))

    def test_plain_directory_resolves_to_itself(self):
        self.assertEqual(ProjectResolver().root_for(str(self.base)), str(self.base))

    def test_missing_directory_resolves_to_itself(self):
        (self.base / ".git").mkdir()  # a repo above it, which a missing directory must not resolve to
        missing = str(self.base / "gone")
        self.assertIsNone(git_toplevel(missing))
        self.assertEqual(ProjectResolver().root_for(missing), missing)


if __name__ == "__main__":
    unittest.main()
