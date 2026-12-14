# -*- coding: utf-8 -*-
from collections import OrderedDict
import os
import tempfile
import unittest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "le_francais.settings.production")

import django
django.setup()

from django.test import override_settings
from whitenoise.compress import Compressor

from le_francais.settings import production


class GzipManifestStaticFilesStorageTests(unittest.TestCase):
    def test_production_settings_use_gzip_manifest_storage_and_skip_extensions(self):
        self.assertEqual(
            production.STATICFILES_STORAGE,
            "le_francais.storage.GzipManifestStaticFilesStorage",
        )
        self.assertFalse(production.WHITENOISE_KEEP_ONLY_HASHED_FILES)
        self.assertEqual(production.WHITENOISE_MAX_AGE, 31557600)
        skip_exts = set(getattr(production, "WHITENOISE_SKIP_COMPRESS_EXTENSIONS", ()))
        for ext in Compressor.SKIP_COMPRESS_EXTENSIONS:
            self.assertIn(ext, skip_exts)
        for ext in ("map", "mp3", "ogg", "m4a", "wav", "mp4", "webm", "pdf", "bcmap"):
            self.assertIn(ext, skip_exts)

    def test_post_process_writes_gz_for_hashed_and_unhashed_never_writes_br_and_skips_excluded_extensions(self):
        from le_francais.storage import GzipManifestStaticFilesStorage

        compressible_js = (b"function greet(name) { return 'Bonjour ' + name; }\n" * 120)
        compressible_css = (b".lesson-card { padding: 12px; margin: 8px; color: #222; }\n" * 120)
        compressible_map = (b'{"version":3,"sources":["app.js"],"mappings":"AAAA;AACA"}\n' * 120)
        compressible_other = (b"REPEATABLE-PAYLOAD-DATA-0123456789\n" * 120)

        rel_files = [
            ("js/app.js", compressible_js),
            ("css/site.css", compressible_css),
            ("js/app.js.map", compressible_map),
            ("docs/sample.pdf", compressible_other),
            ("cmaps/uni.bcmap", compressible_other),
            ("audio/clip.mp3", compressible_other),
            ("audio/clip.ogg", compressible_other),
            ("img/logo.png", compressible_other),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            for rel_path, content in rel_files:
                full_path = os.path.join(tmp, *rel_path.split("/"))
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "wb") as handle:
                    handle.write(content)

            with override_settings(
                STATIC_ROOT=tmp,
                WHITENOISE_KEEP_ONLY_HASHED_FILES=False,
                WHITENOISE_SKIP_COMPRESS_EXTENSIONS=production.WHITENOISE_SKIP_COMPRESS_EXTENSIONS,
            ):
                storage = GzipManifestStaticFilesStorage(location=tmp)
                paths = OrderedDict((rel, (storage, rel)) for rel, _ in rel_files)
                results = list(storage.post_process(paths))

            for _, _, processed in results:
                self.assertFalse(isinstance(processed, Exception), msg="Unexpected error: %r" % (processed,))

            all_files = []
            for dirpath, _, filenames in os.walk(tmp):
                for fname in filenames:
                    rel = os.path.relpath(os.path.join(dirpath, fname), tmp).replace("\\", "/")
                    all_files.append(rel)
            all_set = set(all_files)

            # Zero Brotli files generated even when brotlipy is installed
            br_files = [p for p in all_files if p.endswith(".br")]
            self.assertEqual(br_files, [])

            # Both unhashed and hashed JS/CSS files exist and have .gz companions
            self.assertIn("js/app.js", all_set)
            self.assertIn("js/app.js.gz", all_set)
            self.assertIn("css/site.css", all_set)
            self.assertIn("css/site.css.gz", all_set)

            hashed_js = [p for p in all_files if p.startswith("js/app.") and p.endswith(".js") and p != "js/app.js"]
            hashed_css = [p for p in all_files if p.startswith("css/site.") and p.endswith(".css") and p != "css/site.css"]
            self.assertEqual(len(hashed_js), 1)
            self.assertEqual(len(hashed_css), 1)
            self.assertIn(hashed_js[0] + ".gz", all_set)
            self.assertIn(hashed_css[0] + ".gz", all_set)

            # Excluded extensions never produce .gz or .br companions (neither unhashed nor hashed)
            for forbidden_ext in (".map", ".pdf", ".bcmap", ".mp3", ".ogg", ".png"):
                compressed_forbidden = [
                    p for p in all_files
                    if p.endswith(forbidden_ext + ".gz") or p.endswith(forbidden_ext + ".br")
                ]
                self.assertEqual(compressed_forbidden, [], msg="Should not compress %s" % forbidden_ext)


if __name__ == "__main__":
    unittest.main()
