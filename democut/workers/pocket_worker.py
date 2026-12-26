"""Kyutai Pocket TTS: speak every block of a job with one loaded model.

    pocket_worker.py job.json answer.json

Runs in the environment made by ``democut voices install pocket``.
"""

import json
import os
import sys
import wave


def main(job_path, answer_path):
    with open(job_path, encoding="utf-8") as handle:
        job = json.load(handle)
    if not job.get("online"):
        os.environ["HF_HUB_OFFLINE"] = "1"
    answer = {"blocks": []}
    try:
        import numpy
        import torch
        from pocket_tts import TTSModel

        model = TTSModel.load_model(language=job["language"])
        answer["voice_cloning"] = bool(model.has_voice_cloning)
        if job.get("clone") and not model.has_voice_cloning:
            raise RuntimeError(
                "voice cloning needs the gated Kyutai weights: accept their terms on "
                "huggingface.co/kyutai/pocket-tts and log in yourself, DemoCut never does")
        state = model.get_state_for_audio_prompt(job["voice"])
        for block in job["blocks"]:
            # Sampled speech differs at every run unless it is told not to.
            torch.manual_seed(int(job.get("seed", 1)))
            audio = model.generate_audio(state, block["text"]).detach().cpu().numpy()
            samples = (numpy.clip(audio.reshape(-1), -1.0, 1.0) * 32767).astype("<i2")
            with wave.open(block["wav"], "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(int(model.sample_rate))
                out.writeframes(samples.tobytes())
            answer["blocks"].append(block["wav"])
    except Exception as exc:  # the caller has no other way to know
        answer["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:600])
    with open(answer_path, "w", encoding="utf-8") as handle:
        json.dump(answer, handle)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
