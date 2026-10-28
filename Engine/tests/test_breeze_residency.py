from types import SimpleNamespace
import numpy as np
import pytest


def test_idle_encoder_uses_original_lazy_weights_and_new_text_stays_identical(tmp_path):
    import mlx.core as mx
    import mlx.nn as nn
    from mlx.utils import tree_flatten
    from voicedock.breeze_residency import defer_text_encoder
    encoder=nn.Sequential(nn.Linear(64,128),nn.SiLU(),nn.Linear(128,64))
    encoder.set_dtype(mx.bfloat16);encoder.eval()
    before=dict(tree_flatten(encoder.parameters()))
    mx.eval(before)
    mx.save_safetensors(str(tmp_path/'model.safetensors'),
        {'text_encoder.'+key:value for key,value in before.items()})
    model=SimpleNamespace(text_encoder=encoder,_vd_checkpoint_path=str(tmp_path))
    inputs=mx.random.normal((1,8,64)).astype(mx.bfloat16)
    expected=encoder(inputs);mx.eval(expected)
    assert defer_text_encoder(model)
    assert model._vd_text_encoder_deferred
    assert not defer_text_encoder(model)  # Repeated preparation does not reread.
    actual=encoder(inputs);mx.eval(actual)
    np.testing.assert_array_equal(np.asarray(expected.astype(mx.float32)),np.asarray(actual.astype(mx.float32)))
    for key,value in tree_flatten(encoder.parameters()):
        assert mx.array_equal(value,before[key]).item()


@pytest.mark.parametrize('kind',['missing','wrong_shape','wrong_dtype'])
def test_invalid_optional_residency_source_leaves_encoder_unchanged(tmp_path,kind):
    import mlx.core as mx
    import mlx.nn as nn
    from voicedock.breeze_residency import defer_text_encoder
    encoder=nn.Linear(32,64,bias=False)
    original=encoder.weight
    if kind!='missing':
        value=mx.zeros((32,64)) if kind=='wrong_shape' else original.astype(mx.float16)
        mx.save_safetensors(str(tmp_path/'model.safetensors'),{'text_encoder.weight':value})
    model=SimpleNamespace(text_encoder=encoder,_vd_checkpoint_path=str(tmp_path))
    assert not defer_text_encoder(model)
    assert encoder.weight is original
    assert not getattr(model,'_vd_text_encoder_deferred',False)
