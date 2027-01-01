"""Bounded, host-only conditioning for one retained H3-Image pipeline."""
from collections import OrderedDict
from hashlib import sha256
import os

import torch
from transformers import DynamicCache

from .local_protocol import progress, emit

_MIB = 1024 ** 2


def picture_key(image):
    # Job folders and filenames change even when the actual input is identical.
    return image.size, image.mode, sha256(image.tobytes()).digest()


def budget():
    """Leave RAM for the OS and streaming checkpoint pages on small hosts."""
    try:
        with open('/proc/meminfo') as info:
            available = next(int(line.split()[1]) * 1024 for line in info if line.startswith('MemAvailable:'))
    except (OSError, StopIteration, ValueError):
        try:
            available = os.sysconf('SC_AVPHYS_PAGES') * os.sysconf('SC_PAGE_SIZE')
        except (AttributeError, OSError, ValueError):
            return 128 * _MIB
    return min(1024 * _MIB, max(0, available - 2 * 1024 * _MIB) // 6)


class PicturePrefix(DynamicCache):
    """Stream a Qwen3-VL causal prefix one layer at a time, never retaining CUDA tensors."""
    def __init__(self, length, limit):
        super().__init__()
        self.length = length
        self.remaining = limit
        self.saved = {}
        self.replay = False

    def get_seq_length(self, layer_idx=0):
        return self.length if self.replay else 0

    def get_query_offset(self, layer_idx=0):
        return self.get_seq_length()

    def get_mask_sizes(self, query_length, layer_idx=0):
        return self.get_seq_length() + query_length, 0

    def update(self, key_states, value_states, layer_idx, *args, **kwargs):
        if self.replay:
            k, v = self.saved[layer_idx]
            return (torch.cat((k.to(key_states), key_states), dim=-2),
                    torch.cat((v.to(value_states), value_states), dim=-2))
        if self.remaining > 0:
            pair = (key_states[..., :self.length, :], value_states[..., :self.length, :])
            self.remaining -= sum(t.nbytes for t in pair)
            if self.remaining < 0:
                self.saved.clear()
            else:
                self.saved[layer_idx] = tuple(t.detach().to('cpu', copy=True) for t in pair)
        return key_states, value_states


class ImageConditioning:
    def __init__(self):
        self.posteriors = OrderedDict()
        self.clear_prompt()
        self.limit = 0
        self.hits = 0

    def clear_prompt(self):
        self.inputs = self.words = self.embedding = self.tags = self.prefix = self.delta = None

    def begin(self):
        self.hits = 0
        limit = budget()
        if limit < self.limit:
            # Keep the previous allowance when small fluctuations are due to
            # our own cached tensors. Still release promptly under pressure.
            if limit < self.limit * .8:
                self.clear_prompt()
                self.posteriors.clear()
            else:
                return
        self.limit = limit

    def posterior(self, key, encode, device):
        if key in self.posteriors:
            self.hits += 1
            self.posteriors.move_to_end(key)
            return tuple(t.to(device) for t in self.posteriors[key])
        result = encode()
        pair = result.mean, result.std
        size = sum(t.nbytes for t in pair)
        if size <= self.limit // 8:
            while sum(t.nbytes for row in self.posteriors.values() for t in row) + size > self.limit // 8:
                self.posteriors.popitem(last=False)
            self.posteriors[key] = tuple(t.detach().to('cpu', copy=True) for t in pair)
        return pair

    def prompt(self, pipe, images, words, max_length, build_tokens):
        encoder = pipe.text_encoder
        identity = (tuple(picture_key(image) for image in images), max_length)
        text_ids = pipe.tokenizer(words, add_special_tokens=False)['input_ids'][:max_length]
        if identity != self.inputs:
            self.clear_prompt()
        if self.embedding is not None and self.words == text_ids:
            progress('Reusing H3-Image prompt and pictures…', 10)
            return self.embedding.to(pipe.device, copy=True), self.tags.clone()

        if (self.prefix is not None and text_ids and
                not {encoder.image_token_id, encoder.video_token_id}.intersection(text_ids)):
            # The picture tokens precede the instruction. Causal attention makes
            # their hidden states independent of all following text. M-RoPE
            # positions for trailing text advance from the image grid's end.
            progress('Reusing H3-Image pictures · encoding new instruction…', 8)
            count = self.prefix.length
            ids = torch.tensor([text_ids], device=pipe.device)
            positions = torch.arange(count, count + len(text_ids), device=pipe.device) + self.delta
            mask = ids.new_ones((1, count + len(text_ids)))
            tail = encoder(input_ids=ids, attention_mask=mask, past_key_values=self.prefix,
                           position_ids=positions.view(1, 1, -1).expand(3, 1, -1))
            embedding = torch.cat((self.embedding[:count].to(pipe.device), tail.to(pipe.torch_dtype)))
            tags = torch.cat((self.tags[:count], self.tags.new_ones(len(text_ids))))
        else:
            self.clear_prompt()
            tokens, types, pixels, grid = build_tokens(pipe, images, max_length)
            count = len(tokens)
            ids = torch.tensor([tokens + text_ids], dtype=torch.long, device=pipe.device)
            tags = torch.tensor(types + [1] * len(text_ids), dtype=torch.long)
            config = encoder.model.config.text_config
            # Avoid starting a partial cache for a large set of references.
            required = 2 * count * config.num_hidden_layers * config.num_key_value_heads * config.head_dim * 2
            room = 3 * self.limit // 4
            prefix = PicturePrefix(count, room) if 0 < required <= room else None
            embedding = encoder(input_ids=ids, attention_mask=torch.ones_like(ids),
                                pixel_values=pixels.to(pipe.device, encoder.model.dtype),
                                image_grid_thw=grid.to(pipe.device), past_key_values=prefix).to(pipe.torch_dtype)
            delta = getattr(encoder.model, 'rope_deltas', None)
            if (prefix is not None and len(prefix.saved) == config.num_hidden_layers
                    and delta is not None and delta.numel() == 1):
                prefix.replay = True
                self.prefix, self.delta = prefix, int(delta.item())
            elif count:
                emit('log', message='H3-Image · picture prefix not cached. Identical edits can still reuse prompt embeddings.')

        if embedding.nbytes + tags.nbytes <= self.limit // 8:
            self.inputs, self.words = identity, text_ids
            self.embedding = embedding.detach().to('cpu', copy=True)
            self.tags = tags.clone()
        else:
            self.clear_prompt()
        return embedding, tags
