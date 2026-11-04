"""Validate reference topology and the disabled-by-default negative branch."""
import ast
import copy
import math
import pathlib
import unittest

SOURCE = pathlib.Path(__file__).parents[1] / 'outputs/cloud-gpu-studio/comfyui_cloud_bridge/__init__.py'


def node(kind, **inputs):
    return {'class_type': kind, 'inputs': inputs}


class ReferenceNegativeGraphTests(unittest.TestCase):
    def make_graph(self, sparse=False, count=2, negative='', cfg=2.0):
        def base(*args, **kwargs):
            graph = {'1': node('UNETLoader'),
                     '5': node('MiniMaxH3ImageToVideo', prompt='positive'),
                     '7': node('BasicGuider', model=['17' if sparse else '1', 0]),
                     '9': node('BasicScheduler', model=['17' if sparse else '1', 0]),
                     '14': node('SaveVideo')}
            if sparse:
                graph['17'] = node('BlockSparseAttention', model=['1', 0])
            return graph
        tree = ast.parse(SOURCE.read_text())
        definition = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                          and n.name == 'h3_reference_graph')
        namespace = {'h3_graph': base, 'node': node, 'copy': copy, 'math': math}
        exec(compile(ast.Module(body=[definition], type_ignores=[]), str(SOURCE), 'exec'), namespace)
        return namespace['h3_reference_graph']('positive', 42, 8, 384, 256, 124,
                                               [f'ref-{n}.png' for n in range(count)],
                                               negative_prompt=negative, negative_cfg=cfg)

    def test_empty_negative_retains_original_sparse_path(self):
        graph = self.make_graph(sparse=True, negative='  ')
        self.assertEqual(graph['7']['class_type'], 'BasicGuider')
        self.assertIn('17', graph)
        self.assertNotIn('30', graph)
        self.assertNotIn('31', graph)

    def test_negative_uses_matching_reference_geometry_and_files(self):
        graph = self.make_graph(count=9, negative='unwanted detail')
        positive = graph['5']['inputs']
        negative = graph['30']['inputs']
        self.assertEqual({k: v for k, v in positive.items() if k != 'prompt'},
                         {k: v for k, v in negative.items() if k != 'prompt'})
        self.assertEqual(negative['prompt'], 'unwanted detail')
        self.assertEqual(len([k for k in negative if k.startswith('ref_images.')]), 9)
        self.assertEqual(graph['7']['inputs']['negative'], ['30', 0])
        self.assertEqual(graph['7']['inputs']['positive'], ['5', 0])
        self.assertEqual(graph['7']['inputs']['cfg'], 2.0)
        self.assertEqual(graph['31']['class_type'], 'H3NegativeCompilerCompatibility')
        self.assertEqual(graph['9']['inputs']['model'], ['31', 0])

    def test_experimental_negative_does_not_silently_enable_untested_sparse_branch(self):
        graph = self.make_graph(sparse=True, negative='unwanted detail')
        self.assertNotIn('17', graph)
        self.assertEqual(graph['31']['inputs']['model'], ['1', 0])

    def test_invalid_or_inert_cfg_is_rejected(self):
        for cfg in (0.0, 1.0, 5.1, float('nan'), float('inf')):
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                self.make_graph(negative='unwanted detail', cfg=cfg)


if __name__ == '__main__':
    unittest.main()
