from types import SimpleNamespace
import numpy as np
import pytest

from voicedock.voice_adapter import teacher_forcing, loss


def fixture():
    tables = [lambda ids, i=i: (ids + 10*(i+1))[..., None].astype(np.float32) for i in range(15)]
    main = lambda ids: ids[..., None].astype(np.float32)
    owner = SimpleNamespace(config=SimpleNamespace(talker_config=SimpleNamespace(
        num_code_groups=16, codec_eos_token_id=2048)), talker=SimpleNamespace(
        get_input_embeddings=lambda: main, code_predictor=SimpleNamespace(codec_embedding=tables)))
    prompt = np.array([[[4.], [5.], [6.]]])
    runtime = SimpleNamespace(mx=SimpleNamespace(concatenate=np.concatenate, array=np.array, int32=np.int32),
        owner=lambda: owner, reference={'pad': np.array([[[.5]]])}, _prompt=lambda text: (prompt, []))
    return runtime, np.arange(16*3, dtype=np.int32).reshape(1,16,3), prompt


def test_first_frame_is_not_skipped_and_last_frame_predicts_eos():
    runtime, codes, prompt = fixture()
    inputs, labels, offset = teacher_forcing(runtime, '完整原文', codes)
    np.testing.assert_array_equal(inputs[:, :3], prompt)
    np.testing.assert_array_equal(labels, [[0,1,2,2048]])
    assert offset == 2 and inputs.shape[1] - offset == labels.shape[1]


def test_every_codebook_contributes_to_the_next_frame_input():
    runtime, codes, _ = fixture()
    baseline, _, _ = teacher_forcing(runtime, '完整原文', codes)
    for group in range(16):
        changed = codes.copy(); changed[0,group,1] += 1
        inputs, _, _ = teacher_forcing(runtime, '完整原文', changed)
        delta = inputs-baseline
        assert delta[0,4,0] == 1 and np.count_nonzero(delta) == 1


@pytest.mark.parametrize('shape', [(1,1,3),(2,16,3),(1,16,0),(16,3)])
def test_incomplete_codes_fail_instead_of_training_on_placeholders(shape):
    runtime, _, _ = fixture()
    with pytest.raises(ValueError):
        teacher_forcing(runtime, '完整原文', np.zeros(shape,dtype=np.int32))


def test_loss_supervises_fifteen_distinct_residual_targets_without_eos_leakage():
    runtime, codes, _ = fixture()
    owner = runtime.owner()
    inputs, labels, offset = teacher_forcing(runtime, '完整原文', codes)
    observed = []
    class Talker:
        code_predictor = owner.talker.code_predictor
        get_input_embeddings = staticmethod(owner.talker.get_input_embeddings)
        def __call__(self, x):
            return np.zeros((1,x.shape[1],64),np.float32), np.zeros_like(x)
    talker = Talker()
    talker.code_predictor.small_to_mtp_projection = None
    talker.code_predictor.model = lambda x: x
    talker.code_predictor.lm_head = [lambda x: np.zeros((len(x),64),np.float32) for _ in range(15)]
    def cross_entropy(logits, targets, reduction):
        observed.append((logits.shape,targets.copy()))
        return np.float32(0)
    mx = SimpleNamespace(float32=np.float32,concatenate=np.concatenate,transpose=np.transpose,stack=np.stack)
    loss(talker,mx,SimpleNamespace(losses=SimpleNamespace(cross_entropy=cross_entropy)),inputs,labels,offset,codes)
    assert observed[0][0] == (1,4,64)
    np.testing.assert_array_equal(observed[0][1],[[0,1,2,2048]])
    assert observed[1][0] == (3,15,64)
    np.testing.assert_array_equal(observed[1][1],codes[0,1:,:].T)
