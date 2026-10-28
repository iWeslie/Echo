"""Float32 CPU codec, using the original evaluated decoder weights.

The architecture follows mlx-audio's MIT Qwen3 speech tokenizer (Prince
Canuma and contributors). This only decodes the original sixteen codebooks;
it does not sample speech, select a voice, or change acoustic weights.
"""
import numpy as np


class _Layer:
    def __init__(self, raw, context, kind):
        self.context, self.kind = context, kind
        self.weight = context.tensor(raw.weight)
        self.bias = context.tensor(raw.bias) if 'bias' in raw else None
        for key in ('stride', 'padding', 'dilation', 'groups', 'output_padding', 'eps'):
            if hasattr(raw, key):
                setattr(self, key, getattr(raw, key))
        if kind == 'conv':
            self.weight = self.weight.permute(0, 2, 1).contiguous()
        elif kind == 'transpose':
            self.weight = self.weight.permute(2, 0, 1).contiguous()

    def __call__(self, value):
        torch, functional = self.context.torch, self.context.functional
        if self.kind == 'embedding':
            return functional.embedding(value.to(torch.int64), self.weight)
        if self.kind == 'linear':
            return functional.linear(value, self.weight, self.bias)
        if self.kind == 'norm':
            return functional.layer_norm(value, (self.weight.numel(),), self.weight, self.bias, self.eps)
        value = value.permute(0, 2, 1).contiguous()
        if self.kind == 'conv':
            result = functional.conv1d(value, self.weight, self.bias, stride=self.stride,
                padding=self.padding, dilation=self.dilation, groups=self.groups)
        else:
            result = functional.conv_transpose1d(value, self.weight, self.bias, stride=self.stride,
                padding=self.padding, output_padding=self.output_padding,
                dilation=self.dilation)
        return result.permute(0, 2, 1)


class _Causal:
    def __init__(self, raw, context):
        self.context = context
        self.conv = _Layer(raw.conv, context, 'conv')
        self.padding = raw.padding if hasattr(raw, 'padding') else raw.kernel_size - 1
        self.buffer = None
        context.states.append(self)

    def __call__(self, value):
        if self.padding:
            value = self.context.torch.cat([self.buffer, value], dim=1) if self.buffer is not None else self.context.functional.pad(value, (0, 0, self.padding, 0))
            self.buffer = value[:, -self.padding:, :]
        return self.conv(value)

    def reset(self):
        self.buffer = None


class _Upsample:
    def __init__(self, raw, context):
        self.context = context
        self.conv = _Layer(raw.conv, context, 'transpose')
        self.trim = raw.trim_right
        self.overflow = None
        context.states.append(self)

    def __call__(self, value):
        result = self.conv(value)
        if self.overflow is not None:
            size = self.overflow.shape[1]
            overlap = result[:, :size, :] + self.overflow
            if self.conv.bias is not None:
                overlap = overlap - self.conv.bias
            result = self.context.torch.cat([overlap, result[:, size:, :]], dim=1)
        if self.trim:
            self.overflow = result[:, -self.trim:, :]
            result = result[:, :-self.trim, :]
        return result

    def reset(self):
        self.overflow = None


class _Snake:
    def __init__(self, raw, context):
        self.context = context
        self.alpha, self.beta = context.tensor(raw.alpha), context.tensor(raw.beta)
        self.eps = raw.eps

    def __call__(self, value):
        torch = self.context.torch
        return value + (1 / (torch.exp(self.beta) + self.eps)) * torch.pow(torch.sin(value * torch.exp(self.alpha)), 2)


class _Residual:
    def __init__(self, raw, context):
        self.act1, self.act2 = _Snake(raw.act1, context), _Snake(raw.act2, context)
        self.conv1, self.conv2 = _Causal(raw.conv1, context), _Causal(raw.conv2, context)

    def __call__(self, value):
        return self.conv2(self.act2(self.conv1(self.act1(value)))) + value


class _DecoderBlock:
    def __init__(self, raw, context):
        self.layers = [_Snake(raw.block[0], context), _Upsample(raw.block[1], context),
                       *[_Residual(unit, context) for unit in raw.block[2:]]]

    def __call__(self, value):
        for layer in self.layers:
            value = layer(value)
        return value


class _ConvNext:
    def __init__(self, raw, context):
        self.context = context
        self.dwconv = _Causal(raw.dwconv, context)
        self.norm = _Layer(raw.norm, context, 'norm')
        self.first = _Layer(raw.pwconv1, context, 'linear')
        self.last = _Layer(raw.pwconv2, context, 'linear')
        self.gamma = context.tensor(raw.gamma)

    def __call__(self, value):
        x = self.first(self.norm(self.dwconv(value)))
        x = x * (1 + self.context.torch.erf(x / (2 ** .5))) / 2
        return value + self.gamma * self.last(x)


class _RMSNorm:
    def __init__(self, raw, context):
        self.context, self.weight, self.eps = context, context.tensor(raw.weight), raw.eps

    def __call__(self, value):
        normalized = value * self.context.torch.rsqrt((value ** 2).mean(dim=-1, keepdim=True) + self.eps)
        return self.weight * normalized


class _Attention:
    def __init__(self, raw, context):
        self.context = context
        self.heads, self.kv_heads, self.dim = raw.num_heads, raw.num_kv_heads, raw.head_dim
        self.scale = raw.scale
        self.q, self.k, self.v, self.o = [_Layer(getattr(raw, name + '_proj'), context, 'linear') for name in ('q', 'k', 'v', 'o')]
        self.keys = self.values = None
        context.states.append(self)

    def __call__(self, value, cosine, sine, mask):
        torch = self.context.torch
        batch, length, _ = value.shape
        q = self.q(value).reshape(batch, length, self.heads, self.dim).permute(0, 2, 1, 3)
        k = self.k(value).reshape(batch, length, self.kv_heads, self.dim).permute(0, 2, 1, 3)
        v = self.v(value).reshape(batch, length, self.kv_heads, self.dim).permute(0, 2, 1, 3)
        def rotate(x):
            return torch.cat([-x[..., self.dim // 2:], x[..., :self.dim // 2]], dim=-1)
        q, k = q * cosine + rotate(q) * sine, k * cosine + rotate(k) * sine
        self.keys = k if self.keys is None else torch.cat([self.keys, k], dim=2)
        self.values = v if self.values is None else torch.cat([self.values, v], dim=2)
        output = self.context.functional.scaled_dot_product_attention(q, self.keys, self.values,
            attn_mask=mask, scale=self.scale, enable_gqa=self.heads != self.kv_heads)
        return self.o(output.permute(0, 2, 1, 3).reshape(batch, length, -1))

    def reset(self):
        self.keys = self.values = None


class _TransformerLayer:
    def __init__(self, raw, context):
        self.context = context
        self.attention = _Attention(raw.self_attn, context)
        self.norm1, self.norm2 = _RMSNorm(raw.input_layernorm, context), _RMSNorm(raw.post_attention_layernorm, context)
        self.scale1, self.scale2 = context.tensor(raw.self_attn_layer_scale.scale), context.tensor(raw.mlp_layer_scale.scale)
        self.gate, self.up, self.down = [_Layer(getattr(raw.mlp, name + '_proj'), context, 'linear') for name in ('gate', 'up', 'down')]

    def __call__(self, value, cosine, sine, mask):
        value = value + self.scale1 * self.attention(self.norm1(value), cosine, sine, mask)
        normalized = self.norm2(value)
        gate = self.gate(normalized)
        return value + self.scale2 * self.down(gate * self.context.torch.sigmoid(gate) * self.up(normalized))


class _Transformer:
    def __init__(self, raw, context):
        self.context = context
        self.input, self.output = _Layer(raw.input_proj, context, 'linear'), _Layer(raw.output_proj, context, 'linear')
        self.norm = _RMSNorm(raw.norm, context)
        self.frequency = context.tensor(raw.rotary_emb._inv_freq)
        self.layers = [_TransformerLayer(layer, context) for layer in raw.layers]
        self.position = 0
        context.states.append(self)

    def __call__(self, value):
        torch = self.context.torch
        value = self.input(value)
        length = value.shape[1]
        positions = torch.arange(self.position, self.position + length).to(torch.float32)
        frequencies = (self.frequency[None, :, None] * positions[None, None, :]).permute(0, 2, 1)
        angles = torch.cat([frequencies, frequencies], dim=-1)[:, None, :, :]
        cosine, sine = torch.cos(angles), torch.sin(angles)
        mask = None
        if length > 1:
            total = self.position + length
            mask = (torch.arange(total)[:, None] < torch.arange(total)[None, :]).to(torch.float32) * torch.finfo(torch.float32).min
            mask = mask[-length:]
        for layer in self.layers:
            value = layer(value, cosine, sine, mask)
        self.position += length
        return self.output(self.norm(value))

    def reset(self):
        self.position = 0


class _Quantizer:
    def __init__(self, raw, context):
        self.context = context
        self.layers = [(_Layer(layer.codebook.embed, context, 'embedding'),
                        _Layer(layer.project_out, context, 'linear') if layer.project_out is not None else None)
                       for layer in raw.vq.layers]
        self.dim = raw.vq.layers[0].codebook.dim
        self.output = _Layer(raw.output_proj, context, 'conv') if raw.output_proj is not None else None

    def __call__(self, codes):
        quantized = self.context.torch.zeros((codes.shape[0], codes.shape[2], self.dim))
        for index, (embed, projection) in enumerate(self.layers[:codes.shape[1]]):
            value = embed(codes[:, index, :])
            quantized = quantized + (projection(value) if projection is not None else value)
        return self.output(quantized) if self.output is not None else quantized


class CPUCodec:
    """One session's independent buffers; no original module is mutated."""
    def __init__(self, raw):
        import torch
        import torch.nn.functional as functional
        import mlx.core as mx
        self.torch, self.functional, self.states = torch, functional, []
        self.tensor = lambda value: torch.from_numpy(np.asarray(value.astype(mx.float32)).copy())
        self.codebooks = raw.config.num_quantizers
        self.semantic_count = raw.quantizer.n_q_semantic
        self.first, self.rest = _Quantizer(raw.quantizer.rvq_first, self), _Quantizer(raw.quantizer.rvq_rest, self)
        self.pre_conv, self.transformer = _Causal(raw.pre_conv, self), _Transformer(raw.pre_transformer, self)
        self.upsample = [[_Upsample(group[0], self), _ConvNext(group[1], self)] for group in raw.upsample]
        self.layers = [_Causal(raw.decoder[0], self), *[_DecoderBlock(layer, self) for layer in raw.decoder[1:-2]],
                       _Snake(raw.decoder[-2], self), _Causal(raw.decoder[-1], self)]

    def reset(self):
        for state in self.states:
            state.reset()

    def fork(self):
        """Independent streaming state sharing read-only CPU weight tensors."""
        import copy
        memo = {id(self.torch): self.torch, id(self.functional): self.functional}
        seen = set()
        def retain(value):
            if id(value) in seen:
                return
            seen.add(id(value))
            if isinstance(value, self.torch.Tensor):
                memo[id(value)] = value
            elif isinstance(value, (list, tuple)):
                for item in value:
                    retain(item)
            elif type(value).__module__ == __name__:
                for item in vars(value).values():
                    retain(item)
        retain(self)
        result = copy.deepcopy(self, memo)
        result.reset()
        return result

    def __call__(self, codes):
        if codes.ndim != 3 or codes.shape[0] != 1 or codes.shape[1] != self.codebooks or not 1 <= codes.shape[2] <= 16:
            raise ValueError('Invalid original codec packet shape')
        with self.torch.inference_mode():
            codes = self.torch.as_tensor(codes, dtype=self.torch.int64)
            hidden = self.first(codes[:, :self.semantic_count, :]) + self.rest(codes[:, self.semantic_count:, :])
            hidden = self.transformer(self.pre_conv(hidden))
            for group in self.upsample:
                for layer in group:
                    hidden = layer(hidden)
            for layer in self.layers:
                hidden = layer(hidden)
            return self.torch.clamp(hidden.permute(0, 2, 1), -1, 1).numpy().copy()
