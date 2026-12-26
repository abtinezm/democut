"""faster-whisper: what is really said in some audio files, word by word.

    whisper_worker.py job.json answer.json

Local and offline once the model is there. Runs in the environment made by
``democut voices install whisper``.
"""

import json
import os
import sys


def main(job_path, answer_path):
    with open(job_path, encoding="utf-8") as handle:
        job = json.load(handle)
    if not job.get("online"):
        os.environ["HF_HUB_OFFLINE"] = "1"
    answer = {"model": job["model"], "files": []}
    try:
        from faster_whisper import WhisperModel

        model = WhisperModel(job["model"], device="cpu", compute_type="int8")
        for path in job["files"]:
            # No prompt with the script in it, and no memory from one sentence
            # to the next: this is the judge, it must not be told the answer.
            segments, info = model.transcribe(
                path, language=job["language"], word_timestamps=True, beam_size=5,
                temperature=0.0, condition_on_previous_text=False)
            words = [{"text": word.word.strip(), "start": round(float(word.start), 3),
                      "end": round(float(word.end), 3)}
                     for segment in segments for word in (segment.words or [])
                     if word.word.strip()]
            answer["files"].append({"path": path, "words": words,
                                    "duration": round(float(info.duration), 3)})
    except Exception as exc:  # the caller has no other way to know
        answer["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:600])
    with open(answer_path, "w", encoding="utf-8") as handle:
        json.dump(answer, handle, ensure_ascii=False)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
