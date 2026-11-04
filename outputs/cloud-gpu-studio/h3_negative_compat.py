# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 tian0cai
"""Scope H3 negative-guidance compiler compatibility to one sampler call."""
import threading

from comfy.cli_args import args
from comfy.patcher_extension import WrappersMP

_COMPILER_LOCK = threading.RLock()
_WRAPPER_KEY = 'cloud_gpu_studio.h3_negative_compiler_compat'


def sample_without_compiler(executor, *positional, **keywords):
    # H3's allocation graph may abort while freeing tensors created by an
    # attention patch. Keep CUDA, quantization and dynamic VRAM enabled, and
    # restore the compiler setting even when sampling fails or is cancelled.
    with _COMPILER_LOCK:
        previous = args.disable_comfy_compiler
        args.disable_comfy_compiler = True
        try:
            return executor(*positional, **keywords)
        finally:
            args.disable_comfy_compiler = previous


class H3NegativeCompilerCompatibility:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'model': ('MODEL',), 'enabled': ('BOOLEAN', {'default': True})}}

    RETURN_TYPES = ('MODEL',)
    FUNCTION = 'patch'
    CATEGORY = 'Cloud GPU Studio/compatibility'
    DESCRIPTION = 'Disable the Comfy model compiler during this model sampler call only.'

    def patch(self, model, enabled=True):
        if not enabled:
            return (model,)
        patched = model.clone()
        if hasattr(patched, 'remove_wrappers_with_key'):
            patched.remove_wrappers_with_key(WrappersMP.OUTER_SAMPLE, _WRAPPER_KEY)
        patched.add_wrapper_with_key(WrappersMP.OUTER_SAMPLE, _WRAPPER_KEY, sample_without_compiler)
        return (patched,)


NODE_CLASS_MAPPINGS = {'H3NegativeCompilerCompatibility': H3NegativeCompilerCompatibility}
NODE_DISPLAY_NAME_MAPPINGS = {'H3NegativeCompilerCompatibility': 'Cloud · H3 Negative Guidance Compatibility'}
