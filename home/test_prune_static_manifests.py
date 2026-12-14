# -*- coding: utf-8 -*-
import importlib.util
import os
import tempfile
import unittest


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_pruner_module():
    module_path = os.path.join(BASE_DIR, "ops", "proxy_static", "prune_static_manifests.py")
    spec = importlib.util.spec_from_file_location("prune_static_manifests", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_file(path, content, mtime):
    parent = os.path.dirname(path)
    if not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "wb") as handle:
        handle.write(content)
    os.utime(path, (mtime, mtime))


class PruneStaticManifestsTests(unittest.TestCase):
    def test_bootstrap_with_ten_or_fewer_manifests_deletes_nothing(self):
        mod = _load_pruner_module()
        now_ts = 1734200000
        old_ts = now_ts - 86400 * 30

        with tempfile.TemporaryDirectory() as tmp:
            orphan = os.path.join(tmp, "js", "orphan.aaaaaaaaaaaa.js")
            _write_file(orphan, b"old", old_ts)
            for idx in range(10):
                mpath = os.path.join(tmp, ".deploy-manifests", "%d-commit%02d.txt" % (1734100000 + idx, idx))
                _write_file(mpath, b"staticfiles.json\n", old_ts)

            summary = mod.prune_app_dir(tmp, keep_manifests=10, grace_seconds=86400, now_fn=lambda: now_ts)
            self.assertEqual(summary["deleted_files"], 0)
            self.assertEqual(summary["deleted_manifests"], 0)
            self.assertTrue(os.path.isfile(orphan))

    def test_retains_union_of_latest_ten_manifests_plus_grace_window_and_prunes_old_orphans(self):
        mod = _load_pruner_module()
        now_ts = 1734200000
        old_ts = now_ts - 86400 * 10
        fresh_ts = now_ts - 3600

        with tempfile.TemporaryDirectory() as tmp:
            # Active unchanged font referenced in oldest retained manifest (index 9)
            font = os.path.join(tmp, "fonts", "fa.111111111111.woff2")
            # Orphan from deploy #0 (manifest #11, dropped)
            old_bundle = os.path.join(tmp, "js", "old", "app.000000000000.js")
            # Fresh file not yet in any manifest (within 24h grace window)
            fresh_file = os.path.join(tmp, "js", "inflight.999999999999.js")
            _write_file(font, b"font", old_ts)
            _write_file(old_bundle, b"old-js", old_ts)
            _write_file(fresh_file, b"fresh-js", fresh_ts)

            # 12 manifests total: 0 and 1 should be dropped, 2..11 kept
            for idx in range(12):
                mpath = os.path.join(tmp, ".deploy-manifests", "%d-sha%02d.txt" % (1734100000 + idx, idx))
                if idx == 0:
                    body = b"js/old/app.000000000000.js\n"
                elif idx == 2:
                    body = b"fonts/fa.111111111111.woff2\n"
                else:
                    body = b"staticfiles.json\n"
                _write_file(mpath, body, old_ts)

            summary = mod.prune_app_dir(tmp, keep_manifests=10, grace_seconds=86400, now_fn=lambda: now_ts)
            self.assertEqual(summary["kept_manifests"], 10)
            self.assertEqual(summary["deleted_manifests"], 2)
            self.assertEqual(summary["deleted_files"], 1)
            self.assertTrue(os.path.isfile(font))
            self.assertTrue(os.path.isfile(fresh_file))
            self.assertFalse(os.path.exists(old_bundle))
            self.assertFalse(os.path.exists(os.path.join(tmp, "js", "old")))

    def test_rejects_traversal_and_prunes_orphaned_gz_companions(self):
        mod = _load_pruner_module()
        now_ts = 1734200000
        old_ts = now_ts - 86400 * 10

        with tempfile.TemporaryDirectory() as outer:
            app_dir = os.path.join(outer, "courses")
            outside_secret = os.path.join(outer, "outside.txt")
            _write_file(outside_secret, b"do-not-touch", old_ts)

            old_js = os.path.join(app_dir, "bundle.aaaaaaaaaaaa.js")
            old_gz = os.path.join(app_dir, "bundle.aaaaaaaaaaaa.js.gz")
            old_br = os.path.join(app_dir, "bundle.aaaaaaaaaaaa.js.br")
            kept_js = os.path.join(app_dir, "bundle.bbbbbbbbbbbb.js")
            kept_gz = os.path.join(app_dir, "bundle.bbbbbbbbbbbb.js.gz")
            for p in (old_js, old_gz, old_br, kept_js, kept_gz):
                _write_file(p, b"data", old_ts)

            for idx in range(11):
                mpath = os.path.join(app_dir, ".deploy-manifests", "%d-sha%02d.txt" % (1734100000 + idx, idx))
                if idx == 0:
                    body = b"bundle.aaaaaaaaaaaa.js\nbundle.aaaaaaaaaaaa.js.gz\nbundle.aaaaaaaaaaaa.js.br\n"
                else:
                    body = (
                        b"../outside.txt\n"
                        b"/etc/passwd\n"
                        b"bundle.bbbbbbbbbbbb.js\n"
                        b"bundle.bbbbbbbbbbbb.js.gz\n"
                    )
                _write_file(mpath, body, old_ts)

            summary = mod.prune_app_dir(app_dir, keep_manifests=10, grace_seconds=86400, now_fn=lambda: now_ts)
            self.assertEqual(summary["deleted_manifests"], 1)
            self.assertEqual(summary["deleted_files"], 3)
            self.assertTrue(os.path.isfile(outside_secret))
            self.assertTrue(os.path.isfile(kept_js))
            self.assertTrue(os.path.isfile(kept_gz))
            self.assertFalse(os.path.exists(old_js))
            self.assertFalse(os.path.exists(old_gz))
            self.assertFalse(os.path.exists(old_br))

    def test_aborts_pruning_if_retained_manifests_protect_zero_assets_and_ignores_txt_dirs(self):
        mod = _load_pruner_module()
        now_ts = 1734200000
        old_ts = now_ts - 86400 * 10

        with tempfile.TemporaryDirectory() as tmp:
            live_asset = os.path.join(tmp, "js", "live.1234567890ab.js")
            _write_file(live_asset, b"live", old_ts)
            os.makedirs(os.path.join(tmp, ".deploy-manifests", "9999999999-weird.txt"))
            for idx in range(11):
                mpath = os.path.join(tmp, ".deploy-manifests", "%d-empty%02d.txt" % (1734100000 + idx, idx))
                _write_file(mpath, b"\n", old_ts)

            summary = mod.prune_app_dir(tmp, keep_manifests=10, grace_seconds=86400, now_fn=lambda: now_ts)
            self.assertEqual(summary["deleted_files"], 0)
            self.assertEqual(summary["deleted_manifests"], 0)
            self.assertTrue(os.path.isfile(live_asset))


if __name__ == "__main__":
    unittest.main()
