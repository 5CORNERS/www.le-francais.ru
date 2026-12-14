# -*- coding: utf-8 -*-
import importlib.util
import os
import subprocess
import unittest


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_pre_deploy_module():
    module_path = os.path.join(BASE_DIR, "bin", "pre_deploy.py")
    spec = importlib.util.spec_from_file_location("le_francais_pre_deploy", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _prod_env():
    return {
        "IS_PULL_REQUEST": "false",
        "RENDER_SERVICE_ID": "srv-cg4vrp7dvk4n2c1ivpig",
        "STATIC_SYNC_ALLOWED_SERVICE_ID": "srv-cg4vrp7dvk4n2c1ivpig",
    }


class PreDeployOrchestratorTests(unittest.TestCase):
    def test_skips_pull_request_preview_without_running_migrate_or_sync(self):
        mod = _load_pre_deploy_module()
        migrate_calls = []
        sync_calls = []

        def fake_runner(cmd, **kwargs):
            migrate_calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        def fake_sync(environ=None):
            sync_calls.append(environ)
            return 0

        env = _prod_env()
        env["IS_PULL_REQUEST"] = "true"
        rc = mod.run_pre_deploy(environ=env, runner=fake_runner, sync_fn=fake_sync)

        self.assertEqual(rc, 0)
        self.assertEqual(migrate_calls, [])
        self.assertEqual(sync_calls, [])

    def test_skips_non_production_service_id_without_running_migrate_or_sync(self):
        mod = _load_pre_deploy_module()
        migrate_calls = []
        sync_calls = []

        def fake_runner(cmd, **kwargs):
            migrate_calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        def fake_sync(environ=None):
            sync_calls.append(environ)
            return 0

        env = _prod_env()
        env["RENDER_SERVICE_ID"] = "srv-cj2gs318g3n1jkilouhg"
        rc = mod.run_pre_deploy(environ=env, runner=fake_runner, sync_fn=fake_sync)

        self.assertEqual(rc, 0)
        self.assertEqual(migrate_calls, [])
        self.assertEqual(sync_calls, [])

    def test_fails_closed_when_service_id_missing_or_unset_before_migrate(self):
        mod = _load_pre_deploy_module()
        migrate_calls = []
        sync_calls = []

        def fake_runner(cmd, **kwargs):
            migrate_calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        def fake_sync(environ=None):
            sync_calls.append(environ)
            return 0

        env_no_allowed = _prod_env()
        env_no_allowed.pop("STATIC_SYNC_ALLOWED_SERVICE_ID")
        self.assertEqual(mod.run_pre_deploy(environ=env_no_allowed, runner=fake_runner, sync_fn=fake_sync), 1)

        env_no_current = _prod_env()
        env_no_current.pop("RENDER_SERVICE_ID")
        self.assertEqual(mod.run_pre_deploy(environ=env_no_current, runner=fake_runner, sync_fn=fake_sync), 1)

        self.assertEqual(migrate_calls, [])
        self.assertEqual(sync_calls, [])

    def test_force_flags_allow_manual_override(self):
        mod = _load_pre_deploy_module()
        for force_key in ("PRE_DEPLOY_FORCE", "STATIC_SYNC_FORCE"):
            events = []

            def fake_runner(cmd, **kwargs):
                events.append(("migrate", cmd))
                return subprocess.CompletedProcess(cmd, 0)

            def fake_sync(environ=None):
                events.append(("sync", environ))
                return 0

            env = {force_key: "1"}
            rc = mod.run_pre_deploy(
                environ=env,
                runner=fake_runner,
                sync_fn=fake_sync,
                python_executable="/opt/venv/bin/python3",
                manage_py_path="/app/manage.py",
            )
            self.assertEqual(rc, 0)
            self.assertEqual([e[0] for e in events], ["migrate", "sync"])

    def test_pre_deploy_force_propagates_static_sync_force_without_mutating_env(self):
        mod = _load_pre_deploy_module()
        observed_sync_env = []

        def ok_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0)

        def capture_sync(environ=None):
            observed_sync_env.append(environ)
            return 0

        env = {"PRE_DEPLOY_FORCE": "1"}
        rc = mod.run_pre_deploy(
            environ=env,
            runner=ok_runner,
            sync_fn=capture_sync,
            python_executable="/opt/venv/bin/python3",
            manage_py_path="/app/manage.py",
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(observed_sync_env), 1)
        self.assertEqual(observed_sync_env[0].get("STATIC_SYNC_FORCE"), "1")
        self.assertNotIn("STATIC_SYNC_FORCE", env)

    def test_aborts_before_static_sync_when_migrate_returns_nonzero_or_raises(self):
        mod = _load_pre_deploy_module()
        sync_calls = []

        def fake_sync(environ=None):
            sync_calls.append(environ)
            return 0

        def failing_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 2)

        rc_nonzero = mod.run_pre_deploy(environ=_prod_env(), runner=failing_runner, sync_fn=fake_sync)
        self.assertEqual(rc_nonzero, 1)
        self.assertEqual(sync_calls, [])

        def exploding_runner(cmd, **kwargs):
            raise OSError("python executable not found")

        rc_exc = mod.run_pre_deploy(environ=_prod_env(), runner=exploding_runner, sync_fn=fake_sync)
        self.assertEqual(rc_exc, 1)
        self.assertEqual(sync_calls, [])

    def test_propagates_static_sync_failure_after_successful_migrate(self):
        mod = _load_pre_deploy_module()
        events = []

        def ok_runner(cmd, **kwargs):
            events.append("migrate")
            return subprocess.CompletedProcess(cmd, 0)

        def fail_sync(environ=None):
            events.append("sync")
            return 1

        rc = mod.run_pre_deploy(environ=_prod_env(), runner=ok_runner, sync_fn=fail_sync)
        self.assertEqual(rc, 1)
        self.assertEqual(events, ["migrate", "sync"])

    def test_runs_migrate_then_static_sync_and_returns_zero(self):
        mod = _load_pre_deploy_module()
        events = []

        def ok_runner(cmd, **kwargs):
            events.append(("migrate", cmd, kwargs))
            return subprocess.CompletedProcess(cmd, 0)

        def ok_sync(environ=None):
            events.append(("sync", environ))
            return 0

        env = _prod_env()
        rc = mod.run_pre_deploy(
            environ=env,
            runner=ok_runner,
            sync_fn=ok_sync,
            python_executable="/app/.heroku/python/bin/python3",
            manage_py_path="/app/manage.py",
        )
        self.assertEqual(rc, 0)
        self.assertEqual([e[0] for e in events], ["migrate", "sync"])
        self.assertEqual(
            events[0][1],
            ["/app/.heroku/python/bin/python3", "/app/manage.py", "migrate", "--noinput"],
        )
        self.assertEqual(events[1][1], env)

    def test_default_sync_loader_resolves_bin_sync_static_run_sync(self):
        mod = _load_pre_deploy_module()
        default_sync = mod._load_default_sync_fn()
        self.assertTrue(callable(default_sync))
        self.assertEqual(default_sync.__name__, "run_sync")


if __name__ == "__main__":
    unittest.main()
