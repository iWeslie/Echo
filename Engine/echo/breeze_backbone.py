"""Bounded compiled single-token Breeze backbone with explicit KV buffers."""
from collections import OrderedDict
import weakref


class _DecodeCache:
    def __init__(self, position, keys, values):
        self.offset=position
        self.keys,self.values=keys,values

    def update_and_fetch(self, keys, values):
        import mlx.core as mx
        start=self.offset.reshape(1)
        self.keys=mx.slice_update(self.keys,keys,start,[2])
        self.values=mx.slice_update(self.values,values,start,[2])
        return self.keys,self.values


class _BatchDecodeCache(_DecodeCache):
    def update_and_fetch(self, keys, values):
        import mlx.core as mx
        def write(buffer, incoming):
            return mx.concatenate([mx.slice_update(buffer[index:index+1],incoming[index:index+1],
                self.offset[index:index+1],[2]) for index in range(incoming.shape[0])],axis=0)
        self.keys,self.values=write(self.keys,keys),write(self.values,values)
        return self.keys,self.values


class Backbone:
    def __init__(self, model):
        self.owner=weakref.ref(model)
        self.kernels=OrderedDict()

    def clear(self):
        self.kernels.clear()

    def pair(self, embeds, left, right):
        """Share unchanged weights across conditional/unconditional guidance.

        Each prefix keeps its own position, RoPE and visibility mask. Joining
        the batch must never turn padding into attended audio context.
        """
        import mlx.core as mx
        groups=(left,right)
        if (embeds.shape[0]!=1 or embeds.shape[1]!=1 or any(
                not cache or cache[0].keys is None or cache[0].offset>=cache[0].keys.shape[2]
                or any(item.offset!=cache[0].offset or item.keys.shape[2]!=cache[0].keys.shape[2]
                       for item in cache) for cache in groups)):
            return self(embeds,left),self(embeds,right)
        capacity=max(cache[0].keys.shape[2] for cache in groups)
        key=(capacity,embeds.dtype,2,'positions')
        if key not in self.kernels:
            from .breeze_guidance import PairBlock
            owner=self.owner
            blocks=tuple(PairBlock(layer) for layer in owner().backbone_model.layers)
            def decode(hidden,buffers,offsets):
                raw=owner().backbone_model
                mask=mx.arange(capacity)[None,None,None,:]<=offsets[:,None,None,None]
                caches=[_BatchDecodeCache(offsets,keys,values) for keys,values in buffers]
                for block,state in zip(blocks,caches):
                    hidden=block(hidden,mask,state)
                return mx.concatenate([raw.norm(hidden[index:index+1]) for index in range(2)],axis=0),tuple((item.keys,item.values) for item in caches)
            self.kernels[key]=mx.compile(decode)
            while len(self.kernels)>3:self.kernels.popitem(last=False)
        self.kernels.move_to_end(key)
        def joined(index,name):
            values=[getattr(cache[index],name) for cache in groups]
            return mx.concatenate([mx.pad(value,[(0,0),(0,0),(0,capacity-value.shape[2]),(0,0)])
                                   for value in values],axis=0)
        buffers=tuple((joined(index,'keys'),joined(index,'values')) for index in range(len(left)))
        positions=mx.array([cache[0].offset for cache in groups],mx.int32)
        result,updated=self.kernels[key](mx.concatenate([embeds,embeds],axis=0),buffers,positions)
        for index,(keys,values) in enumerate(updated):
            for batch,cache in enumerate(groups):
                cache[index].keys,cache[index].values=keys[batch:batch+1],values[batch:batch+1]
                cache[index].offset+=1
        return result[:1],result[1:]

    def __call__(self, embeds, cache):
        import mlx.core as mx
        model=self.owner()
        position=cache[0].offset
        capacity=cache[0].keys.shape[2] if cache[0].keys is not None else 0
        if (embeds.shape[1]!=1 or not capacity or position>=capacity
                or any(item.offset!=position or item.keys.shape[2]!=capacity for item in cache)):
            return model.backbone_model(input_embeddings=embeds,cache=cache)
        key=(capacity,embeds.dtype,embeds.shape[0])
        if key not in self.kernels:
            owner=self.owner
            def decode(hidden,buffers,offset):
                raw=owner().backbone_model
                mask=mx.arange(capacity)<=offset
                caches=[_DecodeCache(offset,keys,values) for keys,values in buffers]
                for layer,state in zip(raw.layers,caches):
                    hidden=layer(hidden,mask,state)
                return raw.norm(hidden),tuple((item.keys,item.values) for item in caches)
            self.kernels[key]=mx.compile(decode)
            while len(self.kernels)>3:self.kernels.popitem(last=False)
        self.kernels.move_to_end(key)
        buffers=tuple((item.keys,item.values) for item in cache)
        result,updated=self.kernels[key](embeds,buffers,mx.array(position,mx.int32))
        for item,(keys,values) in zip(cache,updated):
            item.keys,item.values=keys,values
            item.offset=position+1
        return result
