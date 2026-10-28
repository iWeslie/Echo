"""QA-only batching with original MLX operators and unchanged 8-bit weights.

Native batched matrix reductions can differ from scalar BF16 rounding. This
path must be checked separately for probability/numerical errors and quality;
it is not the bit-identical scalar verifier and is never auto-installed.
"""
from breeze_scalar_verifier import PrefixVerifier


class NativePrefix(PrefixVerifier):
    def __init__(self,*args,native_attention=False,**kw):
        super().__init__(*args,**kw);self.native_attention=native_attention
    def projection(self,value,layer):return layer(value)
    def packed(self,value,projection):return projection(value)
    def norm(self,value,function):return function(value)


class SharedPrefix(NativePrefix):
    """Share immutable target matrix reads, keep native attention/normalization."""
    from breeze_scalar_verifier import ScalarVerifier
    projection=ScalarVerifier.projection
    packed=ScalarVerifier.packed
