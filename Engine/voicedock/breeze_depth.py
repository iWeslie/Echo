"""Read-only packed projections for Breeze's serial depth decoder.

Concatenates complete quantized rows, preserving all eight-bit values, scales,
LoRA updates and sixteen codebooks. Fewer small matrix submissions are useful
on Apple GPUs; this is not requantization or approximate decoding.
"""
import numpy as np


class PackedProjection:
    def __init__(self, projections):
        import mlx.core as mx
        import mlx.nn as nn
        self.projections = tuple(projections)
        bases = [getattr(value, 'linear', value) for value in projections]
        self.packed = None
        if not all(isinstance(value, nn.QuantizedLinear) for value in bases):
            return
        config = [(value.group_size, value.bits, value.mode, value.weight.shape[1]) for value in bases]
        if len(set(config)) != 1:
            return
        biases = [getattr(value, 'biases', None) for value in bases]
        if any(value is None for value in biases) and not all(value is None for value in biases):
            return
        self.config = config[0][:3]
        self.splits = np.cumsum([value.weight.shape[0] for value in bases]).tolist()[:-1]
        self.packed = (mx.concatenate([value.weight for value in bases], axis=0),
                       mx.concatenate([value.scales for value in bases], axis=0),
                       None if biases[0] is None else mx.concatenate(biases, axis=0))
        mx.eval(self.packed)
        # The same immutable rows also back the individual projections. Avoid
        # retaining a second full copy merely to combine dispatches.
        start=0
        for base in bases:
            end=start+base.weight.shape[0]
            base.weight=self.packed[0][start:end]
            base.scales=self.packed[1][start:end]
            if self.packed[2] is not None:
                base.biases=self.packed[2][start:end]
            start=end

    def __call__(self, inputs):
        import mlx.core as mx
        if self.packed is None:
            return tuple(value(inputs) for value in self.projections)
        group_size, bits, mode = self.config
        values = mx.quantized_matmul(inputs, *self.packed, transpose=True,
                                    group_size=group_size, bits=bits, mode=mode)
        outputs = mx.split(values, self.splits, axis=-1)
        result = []
        for output, projection in zip(outputs, self.projections):
            base = getattr(projection, 'linear', projection)
            if 'bias' in base:
                output = output+base.bias
            if hasattr(projection, 'lora_a'):
                update = (projection.dropout(inputs) @ projection.lora_a) @ projection.lora_b
                output = output+(projection.scale*update).astype(inputs.dtype)
            result.append(output)
        return tuple(result)


class DepthBlock:
    def __init__(self, layer):
        self.layer = layer
        attention = layer.self_attn
        self.qkv = PackedProjection((attention.q_proj, attention.k_proj, attention.v_proj))
        self.gate_up = PackedProjection((layer.mlp.gate_proj, layer.mlp.up_proj))

    def __call__(self, inputs, mask, cache):
        from mlx_audio.lm.models.base import scaled_dot_product_attention
        from mlx_audio.lm.models.activations import swiglu
        layer, attention = self.layer, self.layer.self_attn
        batch, length, _ = inputs.shape
        queries, keys, values = self.qkv(layer.input_layernorm(inputs))
        queries = queries.reshape(batch, length, attention.n_heads, -1)
        keys = keys.reshape(batch, length, attention.n_kv_heads, -1)
        if hasattr(attention,'q_norm'):
            queries,keys=attention.q_norm(queries),attention.k_norm(keys)
        queries,keys=queries.transpose(0,2,1,3),keys.transpose(0,2,1,3)
        values = values.reshape(batch, length, attention.n_kv_heads, -1).transpose(0, 2, 1, 3)
        queries, keys = attention.rope(queries, offset=cache.offset), attention.rope(keys, offset=cache.offset)
        keys, values = cache.update_and_fetch(keys, values)
        value = scaled_dot_product_attention(queries, keys, values, cache=cache,
                                            scale=attention.scale, mask=mask)
        hidden = inputs+attention.o_proj(value.transpose(0, 2, 1, 3).reshape(batch, length, -1))
        gate, up = self.gate_up(layer.post_attention_layernorm(hidden))
        return hidden+layer.mlp.down_proj(swiglu(gate, up))
