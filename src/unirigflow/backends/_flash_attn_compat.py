"""Pure-PyTorch fallback for the tiny part of flash_attn used by UniRigSkin.

Upstream `src/model/unirig_skin.py` imports `MHA` from `flash_attn.modules.mha`
even when flash-attn is not installed. flash-attn is optional in UniRigFlow
(building it needs nvcc and is slow), so when it is missing we register this
module as `flash_attn.modules.mha`. Parameter names (Wq/Wkv/out_proj for
cross-attention) and the attention math follow flash-attn 2.7's non-flash
`MHA`/`CrossAttention` code path, which keeps the upstream checkpoint compatible.
"""

from __future__ import annotations

import math

import torch
from torch import nn


class MHA(nn.Module):
    """Minimal drop-in for torch/flash_attn MHA (eval inference, cross + self attention)."""

    def __init__(
        self,
        embed_dim: int,
        num_heads: int,
        num_heads_kv: int | None = None,
        cross_attn: bool = False,
        qkv_proj_bias: bool = True,
        out_proj_bias: bool = True,
        dropout: float = 0.0,
        softmax_scale: float | None = None,
        causal: bool = False,
        return_residual: bool = False,
        device=None,
        dtype=None,
        **kwargs,
    ) -> None:
        super().__init__()
        factory = {"device": device, "dtype": dtype}
        self.embed_dim = embed_dim
        self.num_heads = num_heads
        self.num_heads_kv = num_heads_kv if num_heads_kv is not None else num_heads
        if embed_dim % num_heads != 0:
            raise ValueError("embed_dim must be divisible by num_heads")
        self.head_dim = embed_dim // num_heads
        self.cross_attn = cross_attn
        self.causal = causal
        self.softmax_scale = softmax_scale
        self.return_residual = return_residual
        self.use_flash_attn = False
        self.drop = nn.Dropout(dropout)
        if cross_attn:
            kv_dim = 2 * self.head_dim * self.num_heads_kv
            self.Wq = nn.Linear(embed_dim, embed_dim, bias=qkv_proj_bias, **factory)
            self.Wkv = nn.Linear(embed_dim, kv_dim, bias=qkv_proj_bias, **factory)
        else:
            qkv_dim = self.head_dim * (self.num_heads + 2 * self.num_heads_kv)
            self.Wqkv = nn.Linear(embed_dim, qkv_dim, bias=qkv_proj_bias, **factory)
        self.out_proj = nn.Linear(embed_dim, embed_dim, bias=out_proj_bias, **factory)

    def _scores(self, q: torch.Tensor, k: torch.Tensor, key_padding_mask: torch.Tensor | None) -> torch.Tensor:
        # q: (B, H, Sq, D), k: (B, H, Sk, D)
        scale = self.softmax_scale or 1.0 / math.sqrt(q.shape[-1])
        scores = torch.einsum("bhqd,bhkd->bhqk", q, k * scale)
        if key_padding_mask is not None:
            padding = torch.full(key_padding_mask.shape, -10000.0, dtype=scores.dtype, device=scores.device)
            padding.masked_fill_(key_padding_mask, 0.0)
            scores = scores + padding[:, None, None, :]
        if self.causal:
            sq, sk = q.shape[-2], k.shape[-2]
            row = torch.arange(sq, device=q.device).view(sq, 1)
            col = torch.arange(sk, device=q.device).view(1, sk)
            scores = scores.masked_fill(col > row + sk - sq, -10000.0)
        return scores

    def _attend(self, q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, key_padding_mask: torch.Tensor | None) -> torch.Tensor:
        scores = self._scores(q, k, key_padding_mask)
        attention = torch.softmax(scores, dim=-1, dtype=v.dtype)
        attention = self.drop(attention)
        return torch.einsum("bhqk,bhkd->bhqd", attention, v)

    def forward(self, x: torch.Tensor, x_kv: torch.Tensor | None = None, key_padding_mask=None, **kwargs) -> torch.Tensor:
        batch, seqlen = x.shape[:2]
        if self.cross_attn:
            q = self.Wq(x).view(batch, seqlen, self.num_heads, self.head_dim).transpose(1, 2)
            source = x_kv if x_kv is not None else x
            sk = source.shape[1]
            kv = self.Wkv(source).view(batch, sk, 2, self.num_heads_kv, self.head_dim)
            if self.num_heads_kv != self.num_heads:
                kv = kv.repeat_interleave(self.num_heads // self.num_heads_kv, dim=3)
            k, v = kv.unbind(dim=2)
            k = k.transpose(1, 2)
            v = v.transpose(1, 2)
        else:
            qkv = self.Wqkv(x).view(batch, seqlen, 3, self.num_heads, self.head_dim)
            q, k, v = (t.transpose(1, 2) for t in qkv.unbind(dim=2))
        context = self._attend(q, k, v, key_padding_mask)  # (B, H, S, D)
        context = context.transpose(1, 2).reshape(batch, seqlen, self.embed_dim)
        out = self.out_proj(context)
        return (out, x) if self.return_residual else out


__all__ = ["MHA"]
