"""Teacher forcing for the exact full-reference streaming conditioning path.

Experimental local adaptation primitives. No adapter is enabled in production.
The frozen reference x-vector and tokenizer remain unchanged; every acoustic
codebook is supervised. Failed preparation must raise, never invent tokens.
"""


def teacher_forcing(runtime, text, codes):
    mx, model = runtime.mx, runtime.owner()
    groups = model.config.talker_config.num_code_groups
    if codes.ndim != 3 or codes.shape[:2] != (1, groups) or codes.shape[-1] < 1:
        raise ValueError('需要完整的单段多码本声音序列')
    prompt, _ = runtime._prompt(text)
    t = model.talker
    acoustic = t.get_input_embeddings()(codes[:, 0, :])
    for i in range(groups - 1):
        acoustic = acoustic + t.code_predictor.codec_embedding[i](codes[:, i + 1, :])
    # The last reference frame predicts target frame zero. Each complete target
    # frame predicts the next frame, and the final frame predicts natural EOS.
    inputs = mx.concatenate([prompt, acoustic + runtime.reference['pad']], axis=1)
    labels = mx.concatenate([codes[:, 0, :], mx.array(
        [[model.config.talker_config.codec_eos_token_id]], dtype=mx.int32)], axis=1)
    return inputs, labels, prompt.shape[1] - 1


def loss(talker, mx, nn, inputs, labels, offset, codes, residual_weight=.3):
    logits, hidden = talker(inputs)
    frames = codes.shape[-1]
    main_logits = logits[:, offset:offset + frames + 1, :]
    main = nn.losses.cross_entropy(main_logits.astype(mx.float32), labels, reduction='mean')
    predictor = talker.code_predictor
    # Batched time steps are independent sequences of 16 predictor positions:
    # [main hidden, codebook 0, codebook 1, ..., codebook 14]. Position 1 with
    # head 0 predicts codebook 1, through position 15/head 14/codebook 15.
    sequence = [hidden[:, offset:offset + frames, :].reshape(frames, 1, -1),
                talker.get_input_embeddings()(codes[:, 0, :]).reshape(frames, 1, -1)]
    for i in range(codes.shape[1] - 2):
        sequence.append(predictor.codec_embedding[i](codes[:, i + 1, :]).reshape(frames, 1, -1))
    predictor_inputs = mx.concatenate(sequence, axis=1)
    if predictor.small_to_mtp_projection is not None:
        predictor_inputs = predictor.small_to_mtp_projection(predictor_inputs)
    features = predictor.model(predictor_inputs)
    residual_logits = mx.stack([head(features[:, i + 1, :])
                               for i, head in enumerate(predictor.lm_head)], axis=1)
    residual_labels = mx.transpose(codes[:, 1:, :], (0, 2, 1)).reshape(frames, -1)
    residual = nn.losses.cross_entropy(residual_logits.astype(mx.float32), residual_labels, reduction='mean')
    return main + residual_weight * residual, main, residual
