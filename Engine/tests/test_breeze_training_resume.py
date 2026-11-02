"""Paused Breeze training resumes to exactly the weights of an uninterrupted run.

breeze_training.train saves LoRA weights and Adam state at every epoch end and reloads them
with --resume; this checks the same save/restore mechanics on a tiny model with layer lists.
"""
def test_lora_and_adam_state_round_trip_gives_identical_training(tmp_path):
    import mlx.core as mx, mlx.nn as nn, mlx.optimizers as optim, tempfile, os
    from mlx.utils import tree_flatten, tree_unflatten
    from mlx_lm.tuner.lora import LoRALinear
    class Block(nn.Module):
        def __init__(s): super().__init__(); s.q=nn.Linear(8,8)
    class M(nn.Module):
        def __init__(s): super().__init__(); s.layers=[Block() for _ in range(4)]
        def __call__(s,x):
            for l in s.layers: x=l.q(x)
            return x
    def build():
        mx.random.seed(0); m=M(); m.freeze(); mx.random.seed(8849)
        for l in m.layers[2:]:
            w=LoRALinear.from_base(l.q,r=2,scale=2); w.linear.freeze(); l.q=w
        return m
    X=mx.random.normal((16,8),key=mx.random.key(1)); Y=mx.random.normal((16,8),key=mx.random.key(2))
    def run(m,opt,steps):
        g=nn.value_and_grad(m,lambda: ((m(X)-Y)**2).mean())
        for _ in range(steps):
            v,gr=g(); opt.update(m,gr); mx.eval(m.trainable_parameters(),opt.state)
    a=build(); oa=optim.Adam(learning_rate=1e-2); run(a,oa,10)
    b=build(); ob=optim.Adam(learning_rate=1e-2); run(b,ob,5)
    d=str(tmp_path); mx.save_safetensors(d+'/w.safetensors',dict(tree_flatten(b.trainable_parameters()))); mx.save_safetensors(d+'/o.safetensors',dict(tree_flatten(ob.state)))
    c=build(); c.load_weights(list(mx.load(d+'/w.safetensors').items()),strict=False)
    oc=optim.Adam(learning_rate=1e-2); oc.init(c.trainable_parameters()); oc.state=tree_unflatten(list(mx.load(d+'/o.safetensors').items())); run(c,oc,5)
    fa=dict(tree_flatten(a.trainable_parameters())); fc=dict(tree_flatten(c.trainable_parameters()))
    assert all(mx.array_equal(fa[k], fc[k]).item() for k in fa) and float(oc.state['step']) == 10
