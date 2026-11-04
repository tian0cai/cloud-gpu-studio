"""The compatibility switch must never leak into subsequent sampler jobs."""
import importlib.util
import pathlib
import sys
import types
import unittest
from unittest.mock import patch

SOURCE = pathlib.Path(__file__).parents[1] / 'outputs/cloud-gpu-studio/h3_negative_compat.py'


class NegativeCompilerScopeTests(unittest.TestCase):
    def load_module(self, original=False):
        settings = types.SimpleNamespace(disable_comfy_compiler=original)
        fake_cli = types.ModuleType('comfy.cli_args')
        fake_cli.args = settings
        fake_patcher = types.ModuleType('comfy.patcher_extension')
        fake_patcher.WrappersMP = types.SimpleNamespace(OUTER_SAMPLE='outer_sample')
        with patch.dict(sys.modules, {'comfy': types.ModuleType('comfy'),
                                     'comfy.cli_args': fake_cli,
                                     'comfy.patcher_extension': fake_patcher}):
            spec = importlib.util.spec_from_file_location('h3_negative_compat_test', SOURCE)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module, settings

    def test_scope_restores_state_on_success(self):
        module, settings = self.load_module()
        def sample(value):
            self.assertTrue(settings.disable_comfy_compiler)
            return value
        self.assertEqual(module.sample_without_compiler(sample, 42), 42)
        self.assertFalse(settings.disable_comfy_compiler)

    def test_scope_restores_state_after_cancel_or_failure(self):
        module, settings = self.load_module()
        def cancelled():
            self.assertTrue(settings.disable_comfy_compiler)
            raise RuntimeError('sampling interrupted')
        with self.assertRaisesRegex(RuntimeError, 'sampling interrupted'):
            module.sample_without_compiler(cancelled)
        self.assertFalse(settings.disable_comfy_compiler)

    def test_nested_scope_preserves_an_existing_disabled_setting(self):
        module, settings = self.load_module(original=True)
        self.assertTrue(module.sample_without_compiler(
            lambda: module.sample_without_compiler(lambda: settings.disable_comfy_compiler)))
        self.assertTrue(settings.disable_comfy_compiler)


if __name__ == '__main__':
    unittest.main()
