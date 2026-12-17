# -*- coding: utf-8 -*-
"""本地 .env / .env.local 加载测试：零依赖、不覆盖进程已有变量、本地文件优先。"""
import os
import tempfile
import unittest
from pathlib import Path

import local_env


class LocalEnvTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pvom-local-env-"))
        self.old_root = local_env.ROOT
        self.old_loaded = local_env.LOADED
        local_env.ROOT = self.tmp
        local_env.LOADED = False

    def tearDown(self):
        local_env.ROOT = self.old_root
        local_env.LOADED = self.old_loaded

    def test_local_file_overrides_dotenv(self):
        (self.tmp / ".env").write_text("PVOM_TEST_A=from-env\nPVOM_TEST_B=dotenv\n", encoding="utf-8")
        (self.tmp / ".env.local").write_text("PVOM_TEST_B=local\n", encoding="utf-8")
        local_env.load()
        self.assertEqual(os.environ["PVOM_TEST_A"], "from-env")
        self.assertEqual(os.environ["PVOM_TEST_B"], "local")

    def test_existing_process_env_wins(self):
        os.environ["PVOM_TEST_PRECEDENCE"] = "process"
        (self.tmp / ".env").write_text("PVOM_TEST_PRECEDENCE=file\n", encoding="utf-8")
        local_env.load()
        self.assertEqual(os.environ["PVOM_TEST_PRECEDENCE"], "process")


if __name__ == "__main__":
    unittest.main(verbosity=2)
