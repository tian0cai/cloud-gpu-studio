import ast
import json
import tempfile
import unittest
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / 'outputs/cloud-gpu-studio/comfyui_cloud_bridge/__init__.py'


class H3ReferenceGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.settings = Path(cls.temp.name) / 'app-settings.json'
        tree = ast.parse(SOURCE.read_text())
        selected = [item for item in tree.body if isinstance(item, ast.FunctionDef)
                    and item.name in {'node', 'h3_graph', 'h3_reference_graph'}]
        namespace = {'json': json, 'OVERRIDES': Path(cls.temp.name) / 'model-overrides.json',
                     'model_files': lambda kind: {
            'unet': 'fl2va.safetensors', 'clip': 'encoder.safetensors',
            'video_vae': 'video-vae.safetensors', 'audio_vae': 'audio-vae.safetensors',
            'lora': 'fl2va-lora.safetensors'}}
        exec(compile(ast.Module(body=selected, type_ignores=[]), str(SOURCE), 'exec'), namespace)
        cls.reference_graph = staticmethod(namespace['h3_reference_graph'])

    def test_two_images_use_native_autogrow_reference_slots(self):
        graph = self.reference_graph('Use <Picture 1> and <Picture 2>', 1, 20,
                                     768, 768, 124, ['one.png', 'two.png'])
        self.assertEqual(graph['1']['inputs']['unet_name'],
                         'minimax_h3_ref2va_pruned_int8_convrot.safetensors')
        self.assertEqual(graph['5']['class_type'], 'MiniMaxH3ReferenceToVideo')
        self.assertEqual(graph['5']['inputs']['ref_images.ref_image_0'], ['20', 0])
        self.assertEqual(graph['5']['inputs']['ref_images.ref_image_1'], ['21', 0])
        self.assertEqual(graph['21']['inputs']['image'], 'two.png')
        self.assertNotIn('first_frame', graph['5']['inputs'])
        self.assertNotIn('17', graph)

    def test_reference_count_is_bounded(self):
        with self.assertRaisesRegex(ValueError, 'at least one'):
            self.reference_graph('prompt', 1, 20, 768, 768, 124, [])
        with self.assertRaisesRegex(ValueError, 'at most nine'):
            self.reference_graph('prompt', 1, 20, 768, 768, 124, ['x'] * 10)

    def test_sol_attn_patches_both_sampler_model_inputs(self):
        self.settings.write_text('{"h3_attention":"sol-attn"}')
        self.addCleanup(self.settings.unlink)
        graph = self.reference_graph('prompt', 1, 20, 768, 768, 124, ['one.png'])
        self.assertEqual(graph['17']['class_type'], 'BlockSparseAttention')
        self.assertEqual(graph['17']['inputs']['selection'], 'sol-attn')
        self.assertEqual(graph['17']['inputs']['selection.tau'], 1.3)
        self.assertEqual(graph['17']['inputs']['sink_conditioning'], 'exact_kv_and_rows')
        self.assertEqual(graph['7']['inputs']['model'], ['17', 0])
        self.assertEqual(graph['9']['inputs']['model'], ['17', 0])
        self.assertEqual(graph['20']['class_type'], 'LoadImage')

    def test_nine_references_do_not_replace_attention_node(self):
        self.settings.write_text('{"h3_attention":"sol-attn"}')
        self.addCleanup(self.settings.unlink)
        graph = self.reference_graph('prompt', 1, 20, 768, 768, 124,
                                     [f'{index}.png' for index in range(9)])
        self.assertEqual(graph['17']['class_type'], 'BlockSparseAttention')
        self.assertEqual({graph[str(index)]['class_type'] for index in range(20, 29)}, {'LoadImage'})

    def test_pika_reference_uses_matching_adapter_and_released_schedule(self):
        self.settings.write_text('{"h3_sampling":"pika-flex","h3_attention":"sol-attn"}')
        self.addCleanup(self.settings.unlink)
        graph = self.reference_graph('prompt', 1, 50, 768, 768, 124, ['one.png', 'two.png'])
        self.assertEqual(graph['16']['inputs']['lora_name'],
                         'pika_h3_flex_ref2va_v1_bf16.safetensors')
        self.assertEqual(graph['16']['inputs']['strength_model'], 1.0)
        self.assertEqual(graph['8']['inputs']['sampler_name'], 'lcm')
        self.assertEqual(graph['9']['class_type'], 'ManualSigmas')
        sigmas = [float(x) for x in graph['9']['inputs']['sigmas'].split(',')]
        self.assertEqual(sigmas, [1.0, .972973, .923077, .8, .571429, .333333, 0.0])
        self.assertEqual(graph['7']['inputs']['model'], ['17', 0])
        self.assertEqual(graph['17']['inputs']['model'], ['16', 0])
        self.assertNotIn('model', graph['9']['inputs'])
        self.assertEqual(graph['7']['class_type'], 'BasicGuider')
        self.assertEqual(graph['5']['inputs']['ref_images.ref_image_1'], ['21', 0])

    def test_pika_does_not_silently_combine_untested_negative_guidance(self):
        self.settings.write_text('{"h3_sampling":"pika-flex"}')
        self.addCleanup(self.settings.unlink)
        with self.assertRaisesRegex(ValueError, 'Pika H3 Flex'):
            self.reference_graph('prompt', 1, 20, 768, 768, 124, ['one.png'],
                                 negative_prompt='unwanted detail')

    def test_pika_first_frame_has_its_own_adapter_and_no_reference_conditioning(self):
        self.settings.write_text('{"h3_sampling":"pika-flex"}')
        self.addCleanup(self.settings.unlink)
        graph = self.reference_graph.__globals__['h3_graph']('prompt', 1, 20, 768, 768, 124, 'first.png')
        self.assertEqual(graph['16']['inputs']['lora_name'],
                         'pika_h3_flex_fl2va_v1_bf16.safetensors')
        self.assertEqual(graph['5']['class_type'], 'MiniMaxH3ImageToVideo')
        self.assertEqual(graph['5']['inputs']['first_frame'], ['15', 0])
        self.assertNotIn('17', graph)
        self.assertEqual(graph['7']['inputs']['model'], ['16', 0])
        with self.assertRaises(ValueError):
            self.reference_graph.__globals__['h3_graph']('prompt', 1, 20, 768, 768, 124,
                                                         lora_strength=.5)


if __name__ == '__main__':
    unittest.main()
