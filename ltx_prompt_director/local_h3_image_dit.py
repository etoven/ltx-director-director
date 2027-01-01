# SPDX-License-Identifier: Apache-2.0
# Adapted from ModelScope DiffSynth-Studio 6bca5727541b64d80af11476bd028b6a172892a4.
# Modified for Director's pinned engine and image-edit worker. See assets/DiffSynth-LICENSE.txt.
"""Pruned INT8 image transformer with six fused prediction heads."""
import torch
from torch import nn
from diffsynth.core.gradient import gradient_checkpoint_forward
from diffsynth.models.minimax_h3_dit import MINIMAX_H3_ADALN_MODALITY_NUM, _modulate_scale_shift
from diffsynth.models.minimax_h3_dit_comfy import MiniMaxH3DiTComfyPruned


def image_keys(state):
    return {key: state[key] for key in state if not key.endswith(".comfy_attention.config")}


def _parameter_dtype(module: nn.Module) -> torch.dtype:
    # VRAM management replaces the projections with wrappers that compute in `computation_dtype`, which can differ from
    # the dtype the parameters were stored in (a disk-offloaded fp32 projection is still computed in bf16). Prefer the
    # wrapper's compute dtype so that inputs are aligned with the weights the matmul actually sees.
    computation_dtype = getattr(module, "computation_dtype", None)
    if computation_dtype is not None and not isinstance(computation_dtype, str):
        return computation_dtype
    # The dtype of the module's first parameter, i.e. what a projection in it was loaded as. The release is
    # mixed-precision (fp32 patch/time/output projections, bf16 blocks), so every input is aligned with the dtype of the
    # projection it enters instead of a single global dtype.
    for parameter in module.parameters():
        return parameter.dtype
    return torch.float32


class H3ImageTransformer(MiniMaxH3DiTComfyPruned):
    """Reuse the native H3 blocks and curve embedding, with image-only inputs and outputs."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        del self.audio_patch_proj, self.final_layer.audio_out
        self.pdd_steps = 6
        self.final_layer.video_out = nn.Linear(self.hidden_size, self.final_layer.video_out.out_features * self.pdd_steps)

    def _embed(self, *, x, prompt_embeds, seq_len, img_pos, text_pos, device):
        # The checkpoint is mixed-precision: `video_patch_proj` is float32 and `condition_proj` + the block stack are
        # bfloat16. Align every input with its own projection's dtype; the text stream then sets the dtype of the
        # packed sequence.
        image_embeds = self.video_patch_proj(x.to(_parameter_dtype(self.video_patch_proj)))
        text_embeds = self.condition_proj(prompt_embeds.to(_parameter_dtype(self.condition_proj)))
        text_embeds = self.token_refiner(
            text_embeds,
            cu_seqlens=torch.tensor([0, text_embeds.shape[0]], dtype=torch.int32, device=device),
            max_seqlen=text_embeds.shape[0],
        )

        embeddings = text_embeds.new_zeros((seq_len, self.hidden_size))
        embeddings.index_copy_(0, text_pos, text_embeds[: text_pos.shape[0]].to(embeddings.dtype))
        embeddings.index_copy_(0, img_pos, image_embeds[: img_pos.shape[0]].to(embeddings.dtype))
        return embeddings

    def forward(
        self,
        x,
        prompt_embeds,
        position_ids,
        unique_timesteps,
        timestep_indices,
        token_tags,
        img_pos,
        text_pos,
        pdd_step_index: int = 0,
        use_gradient_checkpointing: bool = False,
        use_gradient_checkpointing_offload: bool = False,
    ) -> torch.Tensor:
        """Select the fused prediction head for this step and return only the image rows."""
        device = x.device
        seq_len = int(position_ids.shape[1])
        img_pos = img_pos.view(-1).to(device=device, dtype=torch.long)
        text_pos = text_pos.view(-1).to(device=device, dtype=torch.long)
        timestep_indices = timestep_indices.view(-1).to(device=device, dtype=torch.long)
        token_tags = token_tags.view(-1).to(device=device, dtype=torch.long)
        unique_timesteps = unique_timesteps.view(-1).to(device=device)

        rope_freqs = self.rope(position_ids.to(device))
        hidden = self._embed(
            x=x, prompt_embeds=prompt_embeds, seq_len=seq_len,
            img_pos=img_pos, text_pos=text_pos, device=device,
        )

        t_emb = self.time_embedder(unique_timesteps, dtype=hidden.dtype)

        combined_indices = (timestep_indices * MINIMAX_H3_ADALN_MODALITY_NUM + token_tags.clamp(min=0)).to(device)
        cu_seqlens = torch.tensor([0, seq_len], dtype=torch.int32, device=device)

        for block in self.blocks:
            hidden = gradient_checkpoint_forward(
                block,
                use_gradient_checkpointing,
                use_gradient_checkpointing_offload,
                hidden,
                t_emb=t_emb,
                combined_indices=combined_indices,
                rope_freqs=rope_freqs,
                cu_seqlens=cu_seqlens,
                max_seqlen=seq_len,
            )

        shift, scale = self.final_layer.adaln_proj(t_emb)
        hidden = _modulate_scale_shift(self.final_layer.norm(hidden), shift, scale, timestep_indices)

        heads = self.final_layer.video_out(hidden.to(_parameter_dtype(self.final_layer.video_out)))
        heads = heads.view(heads.shape[0], self.pdd_steps, -1)
        output = heads[:, 0] if pdd_step_index == 0 else heads[:, 0] + heads[:, pdd_step_index]
        return output.index_select(0, img_pos)
