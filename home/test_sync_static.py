# -*- coding: utf-8 -*-
import base64
import importlib.util
import os
import shlex
import subprocess
import tempfile
import unittest


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_sync_static_module():
    module_path = os.path.join(BASE_DIR, "bin", "sync_static.py")
    spec = importlib.util.spec_from_file_location("le_francais_sync_static", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_fake_staticfiles(root_dir):
    with open(os.path.join(root_dir, "staticfiles.json"), "wb") as handle:
        handle.write(b'{"paths": {}}')
    js_dir = os.path.join(root_dir, "conjugation", "js")
    os.makedirs(js_dir)
    raw = os.path.join(js_dir, "conjugation-sw.js")
    gz = raw + ".gz"
    br = raw + ".br"
    with open(raw, "wb") as handle:
        handle.write(b"self.addEventListener('fetch', function() {});")
    with open(gz, "wb") as handle:
        handle.write(b"gz-bytes")
    with open(br, "wb") as handle:
        handle.write(b"br-bytes")
    os.utime(raw, (1700000000, 1700000000))
    os.utime(gz, (1700000400, 1700000400))
    os.utime(br, (1700000800, 1700000800))
    return raw, gz, br


def _base_env(source_dir):
    key_b64 = base64.b64encode(b"-----BEGIN OPENSSH PRIVATE KEY-----\nTESTKEY").decode("ascii")
    kh_b64 = base64.b64encode(b"77.216.249.9 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST").decode("ascii")
    return {
        "IS_PULL_REQUEST": "false",
        "RENDER_SERVICE_ID": "srv-cg4vrp7dvk4n2c1ivpig",
        "RENDER_GIT_COMMIT": "3e7a3a2b9988776655443322",
        "STATIC_SYNC_ALLOWED_SERVICE_ID": "srv-cg4vrp7dvk4n2c1ivpig",
        "STATIC_SYNC_TARGETS": "static-sync@192.144.36.6,static-sync@77.216.249.9",
        "STATIC_SYNC_SSH_KEY_B64": key_b64,
        "STATIC_SYNC_KNOWN_HOSTS_B64": kh_b64,
        "STATIC_SYNC_SOURCE_DIR": source_dir,
    }


class LeFrancaisSyncStaticTests(unittest.TestCase):
    def test_skips_pull_request_preview(self):
        mod = _load_sync_static_module()
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            env = _base_env(tmp)
            env["IS_PULL_REQUEST"] = "true"
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])

    def test_skips_non_production_service_id(self):
        mod = _load_sync_static_module()
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            env = _base_env(tmp)
            env["RENDER_SERVICE_ID"] = "srv-cj2gs318g3n1jkilouhg"
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])

    def test_fails_closed_when_service_id_unset_without_force(self):
        mod = _load_sync_static_module()
        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            env.pop("RENDER_SERVICE_ID")
            rc = mod.run_sync(environ=env, runner=lambda *a, **k: None, sleep_fn=lambda _: None)
        self.assertEqual(rc, 1)

    def test_fails_closed_when_required_env_or_staticfiles_manifest_missing(self):
        mod = _load_sync_static_module()
        with tempfile.TemporaryDirectory() as tmp:
            env = _base_env(tmp)
            self.assertEqual(mod.run_sync(environ=env, runner=lambda *a, **k: None, sleep_fn=lambda _: None), 1)

            _make_fake_staticfiles(tmp)
            for key in ("STATIC_SYNC_SSH_KEY_B64", "STATIC_SYNC_KNOWN_HOSTS_B64", "STATIC_SYNC_TARGETS"):
                bad_env = dict(env)
                bad_env[key] = ""
                self.assertEqual(mod.run_sync(environ=bad_env, runner=lambda *a, **k: None, sleep_fn=lambda _: None), 1)

    def test_decodes_wrapped_b64_and_enforces_trailing_newline(self):
        mod = _load_sync_static_module()
        observed = {}

        def fake_runner(cmd, **kwargs):
            ssh_cmd = cmd[cmd.index("-e") + 1]
            tokens = shlex.split(ssh_cmd)
            key_path = tokens[tokens.index("-i") + 1]
            kh_arg = [t for t in tokens if t.startswith("UserKnownHostsFile=")][0]
            kh_path = kh_arg.split("=", 1)[1]
            with open(key_path, "r", encoding="utf-8") as handle:
                observed["key"] = handle.read()
            with open(kh_path, "r", encoding="utf-8") as handle:
                observed["kh"] = handle.read()
            observed["tmp_dir"] = os.path.dirname(key_path)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            raw_key = b"-----BEGIN OPENSSH PRIVATE KEY-----\nNO_TRAILING_NL"
            wrapped = base64.b64encode(raw_key).decode("ascii")
            env["STATIC_SYNC_SSH_KEY_B64"] = " " + wrapped[:14] + "\r\n" + wrapped[14:]
            raw_kh = b"77.216.249.9 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST"
            kh_wrapped = base64.b64encode(raw_kh).decode("ascii")
            env["STATIC_SYNC_KNOWN_HOSTS_B64"] = kh_wrapped[:10] + "\n" + kh_wrapped[10:]
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None, now_fn=lambda: 1734160200)

        self.assertEqual(rc, 0)
        self.assertTrue(observed["key"].endswith("\n"))
        self.assertTrue(observed["kh"].endswith("\n"))
        self.assertFalse(os.path.exists(observed["tmp_dir"]))

    def test_aligns_precompressed_gz_and_br_mtime_with_source_and_writes_manifest(self):
        mod = _load_sync_static_module()

        def fake_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            raw, gz, br = _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=fake_runner, sleep_fn=lambda _: None, now_fn=lambda: 1734160250)

            self.assertEqual(rc, 0)
            self.assertEqual(int(os.stat(gz).st_mtime), int(os.stat(raw).st_mtime))
            self.assertEqual(int(os.stat(br).st_mtime), int(os.stat(raw).st_mtime))

            manifest = os.path.join(tmp, ".deploy-manifests", "1734160250-3e7a3a2b9988.txt")
            self.assertTrue(os.path.isfile(manifest))
            with open(manifest, "r", encoding="utf-8") as handle:
                lines = handle.read().splitlines()
            self.assertEqual(
                lines,
                [
                    "conjugation/js/conjugation-sw.js",
                    "conjugation/js/conjugation-sw.js.br",
                    "conjugation/js/conjugation-sw.js.gz",
                    "staticfiles.json",
                ],
            )

    def test_cleans_up_ephemeral_keys_on_exception(self):
        mod = _load_sync_static_module()
        captured_dirs = []

        def exploding_runner(cmd, **kwargs):
            ssh_cmd = cmd[cmd.index("-e") + 1]
            tokens = shlex.split(ssh_cmd)
            key_path = tokens[tokens.index("-i") + 1]
            captured_dirs.append(os.path.dirname(key_path))
            raise OSError("ssh missing")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=exploding_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 1)
        self.assertTrue(len(captured_dirs) >= 1)
        for path in captured_dirs:
            self.assertFalse(os.path.exists(path))

    def test_retries_transient_failure_then_succeeds(self):
        mod = _load_sync_static_module()
        attempts = {}
        sleeps = []

        def flaky_runner(cmd, **kwargs):
            target = cmd[-1]
            attempts[target] = attempts.get(target, 0) + 1
            if target.startswith("static-sync@192.144.36.6") and attempts[target] == 1:
                return subprocess.CompletedProcess(cmd, 255, "", "Temporary network error")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=flaky_runner, sleep_fn=lambda s: sleeps.append(s))

        self.assertEqual(rc, 0)
        self.assertEqual(attempts["static-sync@192.144.36.6:"], 2)
        self.assertEqual(attempts["static-sync@77.216.249.9:"], 1)
        self.assertEqual(sleeps, [5])

    def test_fails_closed_if_one_of_two_targets_fails_all_retries(self):
        mod = _load_sync_static_module()
        attempts = {}

        def partial_fail_runner(cmd, **kwargs):
            target = cmd[-1]
            attempts[target] = attempts.get(target, 0) + 1
            if target.startswith("static-sync@77.216.249.9"):
                return subprocess.CompletedProcess(cmd, 255, "", "Permission denied (publickey)")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            rc = mod.run_sync(environ=env, runner=partial_fail_runner, sleep_fn=lambda _: None)

        self.assertEqual(rc, 1)
        self.assertEqual(attempts["static-sync@192.144.36.6:"], 1)
        self.assertEqual(attempts["static-sync@77.216.249.9:"], 3)

    def test_dockerfile_runner_stage_installs_rsync_and_ssh_before_nonroot_user(self):
        with open(os.path.join(BASE_DIR, "Dockerfile"), "r", encoding="utf-8") as handle:
            text = handle.read()
        runner_idx = text.index("AS runner")
        runner_section = text[runner_idx:]
        apt_idx = runner_section.index("openssh-client")
        rsync_idx = runner_section.index("rsync")
        user_root_idx = runner_section.index("USER root")
        user_1000_idx = runner_section.index("USER 1000:1000")
        self.assertTrue(user_root_idx < rsync_idx < user_1000_idx)
        self.assertTrue(user_root_idx < apt_idx < user_1000_idx)
        self.assertTrue(os.path.isfile(os.path.join(BASE_DIR, "bin", "sync_static.py")))

    def test_dockerfile_multistage_runtime_and_cron_compatibility_invariants(self):
        with open(os.path.join(BASE_DIR, "Dockerfile"), "r", encoding="utf-8") as handle:
            text = handle.read()

        self.assertIn("FROM python:3.9.25-slim-bookworm AS geoip", text)
        self.assertIn("FROM python:3.9.25-slim-bookworm AS builder", text)
        self.assertIn("FROM python:3.9.25-slim-bookworm AS runner", text)
        self.assertNotIn("bullseye", text)
        self.assertNotIn("heroku-app-builder", text)
        self.assertNotIn("heroku-app-runner", text)
        self.assertNotIn("ARG DATABASE_URL", text)
        self.assertNotIn("ARG EMAIL_URL", text)

        builder_idx = text.index("AS builder")
        runner_idx = text.index("AS runner")
        builder_section = text[builder_idx:runner_idx]
        runner_section = text[runner_idx:]

        # Requirements and wagtail patch installed before full repo COPY for Docker layer caching
        req_copy_idx = builder_section.index("COPY requirements.txt bin/wagtail_nbsp.patch")
        repo_copy_idx = builder_section.index("COPY . /app")
        self.assertLess(req_copy_idx, repo_copy_idx)
        self.assertIn('grep -q "form-feeds"', builder_section)
        self.assertIn("compileall", builder_section)
        self.assertIn("PYTHONDONTWRITEBYTECODE=1", builder_section)
        self.assertLess(builder_section.index("PYTHONDONTWRITEBYTECODE=1"), repo_copy_idx)
        self.assertIn("rm -f /app/GeoIP.conf", builder_section)
        self.assertIn('collectstatic --noinput --ignore "*.map"', builder_section)

        # Runner stage preserves OpenSSH UID 1000 passwd entry, PEP 405 venv symlink, Cron Job python3 path, ffmpeg, Pillow/psycopg2 libs, and Gunicorn concurrency
        for required_token in (
            "groupadd -g 1000 appuser",
            "useradd -m -u 1000 -g 1000",
            "ffmpeg",
            "libpq5",
            "libjpeg62-turbo",
            "libfreetype6",
            "libwebp7",
            "libwebpmux3",
            "libwebpdemux2",
            "libtiff6",
            "ln -s /opt/venv /app/.heroku/python",
            "/app/.heroku/python/bin/python3",
            "WEB_CONCURRENCY=4",
            'CMD ["gunicorn", "le_francais.wsgi", "--log-file", "-"]',
        ):
            self.assertIn(required_token, runner_section)
        self.assertNotIn("ln -s /opt/venv/bin/python3", runner_section)

        env_path_idx = runner_section.index("ENV PATH=")
        smoke_check_idx = runner_section.index("/app/.heroku/python/bin/python3 -c")
        self.assertLess(env_path_idx, smoke_check_idx)
        self.assertIn("PYTHONDONTWRITEBYTECODE=1", runner_section[env_path_idx:smoke_check_idx])

        # No active ENTRYPOINT so Render Cron Job dockerCommand overrides run directly
        active_lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
        self.assertFalse(any(line.startswith("ENTRYPOINT") for line in active_lines))
        self.assertTrue(os.path.isfile(os.path.join(BASE_DIR, "bin", "pre_deploy.py")))

    def test_dockerignore_preserves_generate_certs_and_render_secret_files(self):
        dockerignore_path = os.path.join(BASE_DIR, ".dockerignore")
        self.assertTrue(os.path.isfile(dockerignore_path))
        with open(dockerignore_path, "r", encoding="utf-8") as handle:
            lines = [line.strip() for line in handle.read().splitlines() if line.strip() and not line.strip().startswith("#")]

        for ignored in (".git", "node_modules", "static_src", "forum_editor_src", "docs", "tools/*", "**/*.pyc", "**/__pycache__"):
            self.assertIn(ignored, lines)

        self.assertIn("!tools/generate_certs.py", lines)
        self.assertGreater(lines.index("!tools/generate_certs.py"), lines.index("tools/*"))

        for secret_pattern in ("GeoIP.conf", "*.pem", "le_francais.pem", "courses_public.pem"):
            self.assertNotIn(secret_pattern, lines)

    def test_rejects_corrupt_base64_and_quotes_ssh_paths_with_spaces(self):
        mod = _load_sync_static_module()
        with tempfile.TemporaryDirectory() as tmp:
            _make_fake_staticfiles(tmp)
            env = _base_env(tmp)
            env["STATIC_SYNC_SSH_KEY_B64"] = "-----BEGIN OPENSSH PRIVATE KEY-----"
            self.assertEqual(mod.run_sync(environ=env, runner=lambda *a, **k: None, sleep_fn=lambda _: None), 1)

            bad_utf8 = _base_env(tmp)
            bad_utf8["STATIC_SYNC_SSH_KEY_B64"] = base64.b64encode(b"\xff\xfe\xfd").decode("ascii")
            self.assertEqual(mod.run_sync(environ=bad_utf8, runner=lambda *a, **k: None, sleep_fn=lambda _: None), 1)

            seen_ssh = []

            def capture_runner(cmd, **kwargs):
                seen_ssh.append(cmd[cmd.index("-e") + 1])
                return subprocess.CompletedProcess(cmd, 0, "", "")

            ok_target, ok, _ = mod.sync_one_target(
                "static-sync@192.144.36.6",
                tmp,
                "/tmp/dir with spaces/id_ed25519",
                "/tmp/dir with spaces/known_hosts",
                capture_runner,
                lambda _: None,
            )
            self.assertTrue(ok)
            self.assertEqual(ok_target, "static-sync@192.144.36.6")
            tokens = shlex.split(seen_ssh[0])
            self.assertEqual(tokens[tokens.index("-i") + 1], "/tmp/dir with spaces/id_ed25519")
            self.assertIn("UserKnownHostsFile=/tmp/dir with spaces/known_hosts", tokens)


if __name__ == "__main__":
    unittest.main()
