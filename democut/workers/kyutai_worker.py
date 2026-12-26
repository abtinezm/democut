"""Kyutai TTS 1.6B through MLX (Apple Silicon): speak every block of a job.

    kyutai_worker.py job.json answer.json

Follows Kyutai's own ``tts_mlx.py`` example, with the model kept loaded between
blocks and the live playback left out.
"""

import json
import os
import sys
import wave


def load(quantize):
    import mlx.core as mx
    import mlx.nn as nn
    import sentencepiece
    from moshi_mlx import models
    from moshi_mlx.models.tts import (DEFAULT_DSM_TTS_REPO,
                                      DEFAULT_DSM_TTS_VOICE_REPO, TTSModel)
    from moshi_mlx.utils.loaders import hf_get

    repo = DEFAULT_DSM_TTS_REPO
    with open(hf_get(hf_get("config.json", repo)), encoding="utf-8") as handle:
        config = json.load(handle)
    mimi_weights = hf_get(config["mimi_name"], repo)
    weights = hf_get(config.get("moshi_name", "model.safetensors"), repo)
    tokenizer = hf_get(config["tokenizer_name"], repo)
    lm_config = models.LmConfig.from_config_dict(config)
    # moshi_mlx <= 0.3.0 mishandles the ring cache; Kyutai's own workaround.
    lm_config.transformer.max_seq_len = lm_config.transformer.context
    model = models.Lm(lm_config)
    model.set_dtype(mx.bfloat16)
    model.load_pytorch_weights(str(weights), lm_config, strict=True)
    if quantize:
        nn.quantize(model.depformer, bits=quantize)
        for layer in model.transformer.layers:
            nn.quantize(layer.self_attn, bits=quantize)
            nn.quantize(layer.gating, bits=quantize)
    mimi = models.mimi.Mimi(models.mimi_202407(lm_config.generated_codebooks))
    mimi.load_pytorch_weights(str(mimi_weights), strict=True)
    return TTSModel(model, mimi, sentencepiece.SentencePieceProcessor(str(tokenizer)),
                    voice_repo=DEFAULT_DSM_TTS_VOICE_REPO, temp=0.6, cfg_coef=1,
                    max_padding=8, initial_padding=2, final_padding=2,
                    padding_bonus=0, raw_config=config)


def speak(model, voice, text, wav, seed, conditioning):
    import mlx.core as mx
    import numpy

    mx.random.seed(seed)
    model.mimi.reset_state()
    pieces = []

    def on_frame(frame):
        if not (frame == -1).any():
            pcm = model.mimi.decode_step(frame[:, :, None])
            pieces.append(numpy.array(mx.clip(pcm[0, 0], -1, 1)))

    voices = [model.get_voice_path(voice)] if model.multi_speaker else []
    plain = not model.valid_cfg_conditionings
    model.generate([model.prepare_script([text])],
                   [model.make_condition_attributes(voices, conditioning)],
                   cfg_is_no_prefix=plain, cfg_is_no_text=plain, on_frame=on_frame)
    samples = (numpy.concatenate(pieces, -1) * 32767).astype("<i2")
    with wave.open(wav, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(int(model.mimi.sample_rate))
        out.writeframes(samples.tobytes())


def main(job_path, answer_path):
    with open(job_path, encoding="utf-8") as handle:
        job = json.load(handle)
    if not job.get("online"):
        os.environ["HF_HUB_OFFLINE"] = "1"
    answer = {"blocks": []}
    try:
        model = load(int(job.get("quantize", 8)))
        conditioning = None
        if model.valid_cfg_conditionings:
            conditioning, model.cfg_coef = model.cfg_coef, 1.0
        for block in job["blocks"]:
            speak(model, job["voice"], block["text"], block["wav"],
                  int(job.get("seed", 299792458)), conditioning)
            answer["blocks"].append(block["wav"])
    except Exception as exc:  # the caller has no other way to know
        answer["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:600])
    with open(answer_path, "w", encoding="utf-8") as handle:
        json.dump(answer, handle)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
