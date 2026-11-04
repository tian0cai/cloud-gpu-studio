# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 tian0cai

import asyncio
import copy
import io
import json
import math
import os
import queue
import threading
import time
import uuid
from pathlib import Path

import aiohttp
import numpy as np
import requests
import torch
from PIL import Image

import folder_paths
import comfy.model_management
import comfy.utils
from comfy_api.latest import InputImpl

ENDPOINT = 'http://127.0.0.1:8189'
OVERRIDES = Path(os.environ.get('CLOUD_GPU_STUDIO_WORK_DIR',
                                Path.home() / '.cloud-gpu-studio')) / 'model-overrides.json'


def model_files(kind):
    defaults = {
        'qwen': {'unet': 'qwen_image_2.1_int8_convrot.safetensors',
                 'clip': 'qwen3vl_8b_int8_convrot.safetensors',
                 'vae': 'qwen_image_2.1_vae_bf16.safetensors'},
        'h3': {'unet': 'minimax_h3_fl2va_int8_convrot.safetensors',
               'clip': 'qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
               'video_vae': 'minimax_h3_video_vae_fp16.safetensors',
               'audio_vae': 'minimax_h3_audio_vae_fp32.safetensors', 'lora': None},
    }
    settings_path = OVERRIDES.parent / 'app-settings.json'
    settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
    selected = settings.get('image_model' if kind == 'qwen' else 'video_model')
    if selected is None:
        selected = 'local-qwen' if kind == 'qwen' and settings.get('model') == 'local' else (
            'local-h3' if kind == 'h3' and settings.get('model') == 'local' else kind)
    if selected == 'none' or (kind == 'qwen' and selected == 'checkpoint'):
        raise RuntimeError(f'{kind} model is not selected in Cloud GPU Studio.')
    if selected == 'local-' + kind and OVERRIDES.exists():
        return {**defaults[kind], **json.loads(OVERRIDES.read_text()).get(kind, {})}
    return defaults[kind]


def node(class_type, **inputs):
    return {'class_type': class_type, 'inputs': inputs}


def qwen_graph(prompt, negative_prompt, seed, steps, width, height, uploaded=None):
    files = model_files('qwen')
    graph = {
        '1': node('UNETLoader', unet_name=files['unet'], weight_dtype='default'),
        '2': node('CLIPLoader', clip_name=files['clip'], type='qwen_image', device='default'),
        '3': node('VAELoader', vae_name=files['vae']),
        '4': node('TextEncodeQwenImage21', clip=['2', 0], prompt=prompt, negative_prompt=negative_prompt, resolution=width),
        '5': node('EmptyLatentImage', width=width, height=height, batch_size=1),
        '6': node('KSampler', model=['1', 0], positive=['4', 0], negative=['4', 1], latent_image=['5', 0], seed=seed, steps=steps, cfg=3.0, sampler_name='euler', scheduler='simple', denoise=1.0),
        '7': node('VAEDecode', samples=['6', 0], vae=['3', 0]),
        '8': node('SaveImage', images=['7', 0], filename_prefix='cloud-gpu-studio/qwen'),
    }
    if uploaded:
        if isinstance(uploaded, str):
            uploaded = [uploaded]
        for index, filename in enumerate(uploaded, start=1):
            image_node_id = str(8 + index)
            graph[image_node_id] = node('LoadImage', image=filename)
            graph['4']['inputs'][f'images.image_{index}'] = [image_node_id, 0]
        graph['4']['inputs']['vae'] = ['3', 0]
        graph['6']['inputs']['latent_image'] = ['4', 2]
    return graph


def custom_checkpoint_graph(prompt, negative_prompt, seed, steps, width, height):
    settings_path = OVERRIDES.parent / 'app-settings.json'
    settings = json.loads(settings_path.read_text())
    if settings.get('image_model', 'checkpoint' if settings.get('model') == 'custom' else None) != 'checkpoint' or not settings.get('custom_model'):
        raise RuntimeError('请先在桌面端选择并部署 Hugging Face checkpoint。')
    filename = Path(settings['custom_model']['destination']).name
    return {
        '1': node('CheckpointLoaderSimple', ckpt_name=filename),
        '2': node('CLIPTextEncode', text=prompt, clip=['1', 1]),
        '3': node('CLIPTextEncode', text=negative_prompt, clip=['1', 1]),
        '4': node('EmptyLatentImage', width=width, height=height, batch_size=1),
        '5': node('KSampler', model=['1', 0], positive=['2', 0], negative=['3', 0],
                  latent_image=['4', 0], seed=seed, steps=steps, cfg=7.0,
                  sampler_name='euler', scheduler='normal', denoise=1.0),
        '6': node('VAEDecode', samples=['5', 0], vae=['1', 2]),
        '7': node('SaveImage', images=['6', 0], filename_prefix='cloud/custom'),
    }


def h3_graph(prompt, seed, steps, width, height, frames, uploaded=None, lora_strength=0.0, mode='fl2va'):
    files = model_files('h3')
    graph = {
        '1': node('UNETLoader', unet_name=files['unet'], weight_dtype='default'),
        '2': node('CLIPLoader', clip_name=files['clip'], type='minimax', device='default'),
        '3': node('VAELoader', vae_name=files['video_vae']),
        '4': node('VAELoader', vae_name=files['audio_vae']),
        '5': node('MiniMaxH3ImageToVideo', clip=['2', 0], vae=['3', 0], prompt=prompt, width=width, height=height, length=frames),
        '6': node('RandomNoise', noise_seed=seed),
        '7': node('BasicGuider', model=['1', 0], conditioning=['5', 0]),
        '8': node('KSamplerSelect', sampler_name='res_multistep'),
        '9': node('BasicScheduler', model=['1', 0], scheduler='simple', steps=steps, denoise=1.0),
        '10': node('SamplerCustomAdvanced', noise=['6', 0], guider=['7', 0], sampler=['8', 0], sigmas=['9', 0], latent_image=['5', 1]),
        '11': node('VAEDecode', samples=['10', 0], vae=['3', 0]),
        '12': node('VAEDecodeAudio', samples=['10', 0], vae=['4', 0]),
        '13': node('CreateVideo', images=['11', 0], audio=['12', 0], fps=24.0),
        '14': node('SaveVideo', video=['13', 0], filename_prefix='cloud-gpu-studio/h3', format='mp4', **{'format.codec': 'h264'}),
    }
    if uploaded:
        graph['15'] = node('LoadImage', image=uploaded)
        graph['5']['inputs']['first_frame'] = ['15', 0]
    if lora_strength > 0:
        if not files.get('lora'):
            raise ValueError('Choose a video LoRA in local model overrides before increasing its strength.')
        graph['16'] = node('LoraLoaderModelOnly', model=['1', 0],
                           lora_name=files['lora'], strength_model=lora_strength)
        graph['7']['inputs']['model'] = ['16', 0]
        graph['9']['inputs']['model'] = ['16', 0]
    settings_path = OVERRIDES.parent / 'app-settings.json'
    settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
    if settings.get('h3_sampling') == 'pika-flex':
        if lora_strength > 0:
            raise ValueError('Pika H3 Flex 暂不支持叠加自定义 LoRA；请将 lora_strength 设为 0。')
        graph['16'] = node('LoraLoaderModelOnly', model=['1', 0],
                           lora_name=f'pika_h3_flex_{mode}_v1_bf16.safetensors',
                           strength_model=1.0)
        graph['7']['inputs']['model'] = ['16', 0]
        graph['8'] = node('KSamplerSelect', sampler_name='lcm')
        graph['9'] = node('ManualSigmas',
                          sigmas='1.0, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0.0')
    if settings.get('h3_attention') == 'sol-attn':
        model = graph['7']['inputs']['model']
        graph['17'] = node('BlockSparseAttention', model=model,
                           selection='sol-attn', **{'selection.tau': 1.3},
                           start_percent=0.2, end_percent=1.0, dense_blocks='',
                           min_tokens=12288, extra_tokens=256,
                           sink_conditioning='exact_kv_and_rows', verbose=True)
        graph['7']['inputs']['model'] = ['17', 0]
        if graph['9']['class_type'] == 'BasicScheduler':
            graph['9']['inputs']['model'] = ['17', 0]
    return graph


def h3_reference_graph(prompt, seed, steps, width, height, frames, uploaded,
                       negative_prompt='', negative_cfg=2.0):
    if not uploaded:
        raise ValueError('Ref2VA requires at least one reference image.')
    if len(uploaded) > 9:
        raise ValueError('Ref2VA accepts at most nine reference images.')
    graph = h3_graph(prompt, seed, steps, width, height, frames, mode='ref2va')
    if negative_prompt.strip() and graph['9']['class_type'] == 'ManualSigmas':
        raise ValueError('Pika H3 Flex 与实验性负面引导尚未联合验证；请清空 negative_prompt 或改用标准采样。')
    graph['1']['inputs']['unet_name'] = 'minimax_h3_ref2va_pruned_int8_convrot.safetensors'
    conditioning = graph['5']
    conditioning['class_type'] = 'MiniMaxH3ReferenceToVideo'
    conditioning['inputs']['audio_vae'] = ['4', 0]
    conditioning['inputs']['ref_image_size'] = 'match'
    # Keep reference image IDs away from the optional LoRA and attention nodes.
    for index, filename in enumerate(uploaded):
        key = str(20 + index)
        graph[key] = node('LoadImage', image=filename)
        conditioning['inputs'][f'ref_images.ref_image_{index}'] = [key, 0]
    graph['14']['inputs']['filename_prefix'] = 'cloud-gpu-studio/h3-ref2va'
    if negative_prompt.strip():
        if not math.isfinite(negative_cfg) or not 1.0 < negative_cfg <= 5.0:
            raise ValueError('Ref2VA 负面引导 CFG 需要大于 1 且不超过 5；建议从 2 开始。')
        # Both branches must encode the same reference presentation. A plain
        # text-only negative loses the reference token layout and geometry.
        graph['30'] = copy.deepcopy(graph['5'])
        graph['30']['inputs']['prompt'] = negative_prompt
        model = graph['7']['inputs']['model']
        if '17' in graph:
            # Sparse positive/negative branch composition still needs a
            # Blackwell validation. Use the tested dense path for this option.
            model = graph.pop('17')['inputs']['model']
            print('Ref2VA experimental negative guidance uses dense attention; Sol-Attn is bypassed for this task.', flush=True)
        graph['31'] = node('H3NegativeCompilerCompatibility',
                           model=model, enabled=True)
        graph['7'] = node('CFGGuider', model=['31', 0], positive=['5', 0],
                          negative=['30', 0], cfg=negative_cfg)
        graph['9']['inputs']['model'] = ['31', 0]
    return graph


def video_mode():
    path = OVERRIDES.parent / 'app-settings.json'
    return json.loads(path.read_text()).get('video_mode', 'ref2va') if path.exists() else 'ref2va'


class CloudConnectionError(RuntimeError):
    """A temporary failure reaching the SSH-forwarded cloud ComfyUI."""


def reference_dimensions(source_width, source_height, video_width, video_height):
    """Match MiniMaxH3ReferenceToVideo's downscale for ref_image_size=match."""
    scale = min(1.0, math.sqrt((video_width * video_height) / (source_width * source_height)))
    return (max(32, round(source_width * scale / 32) * 32),
            max(32, round(source_height * scale / 32) * 32))


class RemoteClient:
    def __init__(self):
        self.session = requests.Session()
        self.session.trust_env = False

    def request(self, method, path, **kwargs):
        # GETs are safe to repeat while the desktop app reopens a dropped SSH
        # tunnel. Do not repeat POST /prompt here: that could create two jobs.
        is_history_poll = method.upper() == 'GET' and path.startswith('/history/')
        is_cancel_request = method.upper() == 'POST' and path in ('/queue', '/interrupt')
        # History is polled from the node's execution thread. Long retries here
        # prevent ComfyUI from noticing a local cancel and block later prompts.
        # Let the caller retry on the next poll instead of blocking this thread.
        attempts = 1 if is_history_poll or is_cancel_request else (6 if method.upper() == 'GET' else 1)
        # Uploads can wait behind a busy cloud ComfyUI event loop. Keep the
        # longer read timeout limited to this repeatable endpoint.
        if method.upper() == 'POST' and path == '/upload/image':
            timeout = (10, 300)
        elif is_history_poll:
            timeout = (3, 8)
        elif is_cancel_request:
            timeout = (3, 5)
        else:
            timeout = (10, 120)
        for attempt in range(attempts):
            try:
                response = self.session.request(method, ENDPOINT + path,
                                                timeout=timeout, **kwargs)
                break
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
                if attempt + 1 == attempts:
                    raise CloudConnectionError('云端 ComfyUI 连接中断或请求超时，请检查 SSH 隧道。') from error
                time.sleep(5)
        if not response.ok:
            raise RuntimeError(f'Cloud GPU HTTP {response.status_code}: {response.text[:2000]}')
        return response

    def upload(self, image, reference_size=None):
        if image is None:
            return None
        buffer = io.BytesIO()
        pixels = np.clip(image[0].cpu().numpy() * 255, 0, 255).astype(np.uint8)
        prepared = Image.fromarray(pixels)
        if reference_size is not None:
            target = reference_dimensions(prepared.width, prepared.height, *reference_size)
            if target[0] * target[1] < prepared.width * prepared.height:
                prepared = prepared.resize(target, Image.Resampling.LANCZOS)
        prepared.save(buffer, format='PNG')
        filename = f'local_{uuid.uuid4().hex}.png'
        payload = buffer.getvalue()
        for attempt in range(3):
            started = time.monotonic()
            try:
                data = self.request('POST', '/upload/image',
                                    files={'image': (filename, payload, 'image/png')},
                                    data={'type': 'input'}).json()
                print(f'Cloud image upload complete: {len(payload)} bytes, '
                      f'{time.monotonic() - started:.1f}s, attempt {attempt + 1}', flush=True)
                break
            except CloudConnectionError as error:
                print(f'Cloud image upload interrupted: {len(payload)} bytes, '
                      f'{time.monotonic() - started:.1f}s, attempt {attempt + 1}: {error}',
                      flush=True)
                if attempt == 2:
                    raise
                time.sleep(5)
        return '/'.join(filter(None, [data.get('subfolder'), data['name']]))

    def run(self, graph, extension, steps, node_id=None):
        client_id = uuid.uuid4().hex
        with ProgressRelay(client_id, steps, node_id) as progress:
            result = self.request('POST', '/prompt', json={'prompt': graph, 'client_id': client_id}).json()
            prompt_id = result['prompt_id']
            started = time.monotonic()
            while time.monotonic() - started < 7200:
                progress.drain(prompt_id)
                try:
                    comfy.model_management.throw_exception_if_processing_interrupted()
                except comfy.model_management.InterruptProcessingException:
                    # Local cancellation must release the ComfyUI execution
                    # slot even if the cloud API has become unreachable.
                    for path, payload in (
                            ('/queue', {'delete': [prompt_id]}),
                            ('/interrupt', {'prompt_id': prompt_id})):
                        try:
                            self.request('POST', path, json=payload)
                        except Exception as error:
                            print(f'Cloud cancellation request {path} failed: {error}', flush=True)
                    raise
                try:
                    history = self.request('GET', '/history/' + prompt_id).json().get(prompt_id)
                except CloudConnectionError as error:
                    # Recheck the local interrupt on the next iteration. A
                    # transient tunnel loss should not strand the execution
                    # thread or make the local cancel wait through long retries.
                    print(f'Cloud history poll failed; will retry: {error}', flush=True)
                    time.sleep(2)
                    continue
                if history:
                    status = history.get('status', {})
                    if status.get('status_str') == 'error':
                        raise RuntimeError(f'Cloud task {prompt_id} failed: {status.get("messages")}')
                    if status.get('completed'):
                        progress.finish()
                        for output in history.get('outputs', {}).values():
                            for key in ('images', 'videos', 'gifs'):
                                for item in output.get(key, []):
                                    if Path(item['filename']).suffix.lower() != extension:
                                        continue
                                    filename = f'{prompt_id}{extension}'
                                    dest = Path(folder_paths.get_output_directory()) / 'cloud-gpu-studio' / filename
                                    dest.parent.mkdir(parents=True, exist_ok=True)
                                    response = self.request('GET', '/view', params={k: item[k] for k in ('filename', 'subfolder', 'type') if k in item}, stream=True)
                                    partial = dest.with_suffix(extension + '.part')
                                    with partial.open('wb') as f:
                                        for chunk in response.iter_content(1024 * 1024):
                                            f.write(chunk)
                                    partial.replace(dest)
                                    return dest, {'filename': filename, 'subfolder': 'cloud-gpu-studio', 'type': 'output'}
                        raise RuntimeError(f'Task {prompt_id} completed without a {extension} output')
                time.sleep(2)
            self.request('POST', '/queue', json={'delete': [prompt_id]})
            self.request('POST', '/interrupt', json={'prompt_id': prompt_id})
            raise TimeoutError(f'Task {prompt_id} exceeded 2 hours; cancellation requested.')


class ProgressRelay:
    """Forward cloud WebSocket sampler progress to the local ComfyUI node."""
    def __init__(self, client_id, steps, node_id):
        self.client_id = client_id
        self.bar = comfy.utils.ProgressBar(steps, node_id=node_id)
        self.events = queue.SimpleQueue()
        self.ready = threading.Event()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.listen, daemon=True)

    async def listen_async(self):
        try:
            async with aiohttp.ClientSession(trust_env=False) as session:
                async with session.ws_connect(ENDPOINT + '/ws', params={'clientId': self.client_id}, heartbeat=20) as ws:
                    self.ready.set()
                    while not self.stop.is_set():
                        try:
                            msg = await ws.receive(timeout=2)
                        except asyncio.TimeoutError:
                            continue
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            event = json.loads(msg.data)
                            if event.get('type') == 'progress':
                                data = event.get('data', {})
                                self.events.put((data.get('prompt_id'), data.get('value'), data.get('max')))
                        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
        except (aiohttp.ClientError, OSError, ValueError):
            pass  # History polling still delivers the result if progress events are unavailable.
        finally:
            self.ready.set()

    def listen(self):
        asyncio.run(self.listen_async())

    def __enter__(self):
        self.bar.update_absolute(0)
        self.thread.start()
        self.ready.wait(timeout=5)
        return self

    def drain(self, prompt_id):
        while not self.events.empty():
            event_prompt, value, total = self.events.get()
            if event_prompt == prompt_id and isinstance(value, int) and isinstance(total, int) and total > 0:
                self.bar.update_absolute(value, total)

    def finish(self):
        self.bar.update_absolute(self.bar.total)

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join(timeout=3)


def common_inputs():
    return {
        'prompt': ('STRING', {'multiline': True, 'default': 'A small wooden boat on a calm mountain lake at sunrise, cinematic natural light.'}),
        'seed': ('INT', {'default': 42, 'min': 0, 'max': 0xffffffffffffffff}),
        'steps': ('INT', {'default': 20, 'min': 1, 'max': 100}),
        'width': ('INT', {'default': 768, 'min': 256, 'max': 2048, 'step': 32}),
        'height': ('INT', {'default': 768, 'min': 256, 'max': 2048, 'step': 32}),
    }


class CloudQwenImage:
    @classmethod
    def INPUT_TYPES(cls):
        required = common_inputs()
        required['steps'][1]['default'] = 25
        required['width'][1]['default'] = 1024
        required['height'][1]['default'] = 1024
        required['negative_prompt'] = ('STRING', {'multiline': True, 'default': ''})
        return {'required': required, 'optional': {
                    **{f'reference_image{("_" + str(index)) if index > 1 else ""}': ('IMAGE',)
                       for index in range(1, 17)},
                },
                'hidden': {'unique_id': 'UNIQUE_ID'}}

    RETURN_TYPES = ('IMAGE', 'STRING')
    RETURN_NAMES = ('image', 'local_path')
    FUNCTION = 'generate'
    CATEGORY = 'Cloud GPU Studio'
    OUTPUT_NODE = True

    def generate(self, prompt, seed, steps, width, height, negative_prompt='',
                 reference_image=None, unique_id=None, **references):
        client = RemoteClient()
        uploaded = []
        images = [reference_image] + [references.get(f'reference_image_{index}')
                                      for index in range(2, 17)]
        for image in images:
            if image is not None:
                uploaded.append(client.upload(image))
        graph = qwen_graph(prompt, negative_prompt, seed, steps, width, height, uploaded)
        dest, saved = client.run(graph, '.png', steps, unique_id)
        with Image.open(dest) as image:
            tensor = torch.from_numpy(np.asarray(image.convert('RGB')).astype(np.float32) / 255.0)[None]
        return {'ui': {'images': [saved]}, 'result': (tensor, str(dest))}


class CloudCheckpointImage:
    @classmethod
    def INPUT_TYPES(cls):
        required = common_inputs()
        required['negative_prompt'] = ('STRING', {'multiline': True, 'default': ''})
        return {'required': required, 'hidden': {'unique_id': 'UNIQUE_ID'}}

    RETURN_TYPES = ('IMAGE', 'STRING')
    RETURN_NAMES = ('image', 'local_path')
    FUNCTION = 'generate'
    CATEGORY = 'Cloud GPU Studio'
    OUTPUT_NODE = True

    def generate(self, prompt, seed, steps, width, height, negative_prompt='', unique_id=None):
        graph = custom_checkpoint_graph(prompt, negative_prompt, seed, steps, width, height)
        dest, saved = RemoteClient().run(graph, '.png', steps, unique_id)
        with Image.open(dest) as image:
            tensor = torch.from_numpy(np.asarray(image.convert('RGB')).astype(np.float32) / 255.0)[None]
        return {'ui': {'images': [saved]}, 'result': (tensor, str(dest))}


class CloudH3Video:
    @classmethod
    def INPUT_TYPES(cls):
        required = common_inputs()
        required['frames'] = ('INT', {'default': 124, 'min': 5, 'max': 362, 'step': 17})
        required['lora_strength'] = ('FLOAT', {'default': 0.0, 'min': 0.0, 'max': 1.0, 'step': 0.05})
        optional = {'first_frame': ('IMAGE',)}
        optional.update({f'reference_{index}': ('IMAGE',) for index in range(2, 10)})
        return {'required': required, 'optional': optional,
                'hidden': {'unique_id': 'UNIQUE_ID'}}

    RETURN_TYPES = ('VIDEO', 'STRING')
    RETURN_NAMES = ('video', 'local_path')
    FUNCTION = 'generate'
    CATEGORY = 'Cloud GPU Studio'
    OUTPUT_NODE = True

    def generate(self, prompt, seed, steps, width, height, frames, lora_strength=0.0,
                 first_frame=None, unique_id=None, **references):
        client = RemoteClient()
        negative_prompt = references.pop('negative_prompt', '')
        negative_cfg = references.pop('negative_cfg', 2.0)
        images = [first_frame] + [references.get(f'reference_{index}') for index in range(2, 10)]
        if video_mode() == 'ref2va':
            if lora_strength > 0:
                raise ValueError('当前 LoRA 仅用于 FL2VA；Ref2VA 模式请将 LoRA 强度设为 0。')
            uploaded = [client.upload(image, reference_size=(width, height))
                        for image in images if image is not None]
            graph = h3_reference_graph(prompt, seed, steps, width, height, frames, uploaded,
                                       negative_prompt=negative_prompt, negative_cfg=negative_cfg)
        else:
            if any(image is not None for image in images[1:]):
                raise ValueError('多参考图需要先在桌面端下载 Ref2VA 主模型并切换模式。')
            graph = h3_graph(prompt, seed, steps, width, height, frames, client.upload(first_frame),
                             lora_strength)
        effective_steps = 6 if graph['9']['class_type'] == 'ManualSigmas' else steps
        dest, saved = client.run(graph, '.mp4', effective_steps, unique_id)
        return {'ui': {'images': [saved], 'animated': (True,)}, 'result': (InputImpl.VideoFromFile(str(dest)), str(dest))}


class CloudH3FirstFrameVideo(CloudH3Video):
    @classmethod
    def INPUT_TYPES(cls):
        required = common_inputs()
        required['frames'] = ('INT', {'default': 124, 'min': 5, 'max': 362, 'step': 17})
        required['lora_strength'] = ('FLOAT', {'default': 0.0, 'min': 0.0, 'max': 1.0, 'step': 0.05})
        required['first_frame'] = ('IMAGE',)
        return {'required': required, 'hidden': {'unique_id': 'UNIQUE_ID'}}

    def generate(self, prompt, seed, steps, width, height, frames, first_frame,
                 lora_strength=0.0, unique_id=None):
        if video_mode() != 'fl2va':
            raise ValueError('单图首帧工作流需要先在桌面端切换到 FL2VA 模式。')
        return super().generate(prompt, seed, steps, width, height, frames,
                                lora_strength, first_frame, unique_id)


class CloudH3ReferenceVideo(CloudH3Video):
    @classmethod
    def INPUT_TYPES(cls):
        required = common_inputs()
        required['frames'] = ('INT', {'default': 124, 'min': 5, 'max': 362, 'step': 17})
        required['reference_1'] = ('IMAGE',)
        optional = {f'reference_{index}': ('IMAGE',) for index in range(2, 10)}
        optional['negative_prompt'] = ('STRING', {
            'multiline': True, 'default': '',
            'tooltip': '实验性 Ref2VA 负面引导。留空沿用原流程；启用会增加计算量，暂不叠加 Sol-Attn，不能保证排除指定内容。'})
        optional['negative_cfg'] = ('FLOAT', {
            'default': 2.0, 'min': 1.01, 'max': 5.0, 'step': 0.1,
            'tooltip': '仅在填写 negative_prompt 后生效；建议从 2 开始。H3 是 CFG 蒸馏模型，高值可能损害画质。'})
        return {'required': required, 'optional': optional,
                'hidden': {'unique_id': 'UNIQUE_ID'}}

    def generate(self, prompt, seed, steps, width, height, frames, reference_1,
                 unique_id=None, negative_prompt='', negative_cfg=2.0, **references):
        if video_mode() != 'ref2va':
            raise ValueError('多图参考工作流需要先在桌面端切换到 Ref2VA 模式。')
        return super().generate(prompt, seed, steps, width, height, frames,
                                0.0, reference_1, unique_id, negative_prompt=negative_prompt,
                                negative_cfg=negative_cfg, **references)


NODE_CLASS_MAPPINGS = {'CloudQwenImage': CloudQwenImage, 'CloudH3Video': CloudH3Video,
                       'CloudH3FirstFrameVideo': CloudH3FirstFrameVideo,
                       'CloudH3ReferenceVideo': CloudH3ReferenceVideo,
                       'CloudCheckpointImage': CloudCheckpointImage}
NODE_DISPLAY_NAME_MAPPINGS = {'CloudQwenImage': 'Cloud · Qwen Image 2.1',
                              'CloudH3Video': 'Cloud · MiniMax H3 INT8',
                              'CloudH3FirstFrameVideo': 'Cloud · H3 单图首帧（FL2VA）',
                              'CloudH3ReferenceVideo': 'Cloud · H3 多图参考（Ref2VA）',
                              'CloudCheckpointImage': 'Cloud · Hugging Face Checkpoint'}
