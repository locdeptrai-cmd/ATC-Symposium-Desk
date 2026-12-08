# WER for the recovered fine-tune. The 150 validation clips are the held-out
# jacktol/atc-dataset slice. The four pilot clips were included in training.

from __future__ import annotations

import json

import jiwer
import torch
from transformers import WhisperForConditionalGeneration, WhisperProcessor
from transformers.models.whisper.english_normalizer import EnglishTextNormalizer

import train_recovered as rec

TUNED = rec.OUTPUT
REPORT = rec.OUTPUT / "wer_report.json"


def rows_from_split(dataset) -> list[dict]:
    audio = dataset["audio"]
    text = dataset["text"]
    return [{"audio": audio[i], "text": text[i]} for i in range(len(text))]


def transcribe(model, processor, rows) -> tuple[list[str], list[str]]:
    refs = []
    hyps = []
    batch_size = 8
    for start in range(0, len(rows), batch_size):
        chunk = rows[start : start + batch_size]
        arrays = [rec.wav_array(row["audio"]) for row in chunk]
        features = processor.feature_extractor(
            arrays, sampling_rate=16000, return_tensors="pt"
        ).input_features
        with torch.no_grad():
            ids = model.generate(
                features.half().cuda(), language="en", task="transcribe"
            )
        hyps.extend(processor.batch_decode(ids, skip_special_tokens=True))
        refs.extend(row["text"] for row in chunk)
    return refs, hyps


def wer(normalizer, refs, hyps) -> dict:
    kept_refs = []
    kept_hyps = []
    skipped = 0
    for ref, hyp in zip(refs, hyps):
        ref_n = normalizer(ref).strip()
        hyp_n = normalizer(hyp).strip()
        if not ref_n:
            skipped += 1
            continue
        kept_refs.append(ref_n)
        kept_hyps.append(hyp_n)
    score = jiwer.wer(kept_refs, kept_hyps) if kept_refs else None
    return {
        "wer": score,
        "n": len(kept_refs),
        "skipped_empty_ref": skipped,
        "examples": [
            {"ref": r, "hyp": h} for r, h in list(zip(refs, hyps))[:8]
        ],
    }


def load(path):
    processor = WhisperProcessor.from_pretrained(
        path, language="en", task="transcribe"
    )
    model = WhisperForConditionalGeneration.from_pretrained(path).cuda().half().eval()
    model.generation_config.language = "en"
    model.generation_config.task = "transcribe"
    return model, processor


def main():
    _, val = rec.public_splits()
    val_rows = rows_from_split(val)
    pilots = rec.pilot_rows()
    base_processor = WhisperProcessor.from_pretrained(
        rec.BASE_MODEL, language="en", task="transcribe", cache_dir=str(rec.CACHE)
    )
    normalizer = EnglishTextNormalizer(base_processor.tokenizer.english_spelling_normalizer)
    results = {}
    for name, path in (("base", rec.BASE_MODEL), ("tuned", str(TUNED))):
        model, processor = load(path if name == "tuned" else rec.BASE_MODEL)
        if name == "base":
            processor = base_processor
        val_refs, val_hyps = transcribe(model, processor, val_rows)
        pilot_refs, pilot_hyps = transcribe(model, processor, pilots)
        results[name] = {
            "val": wer(normalizer, val_refs, val_hyps),
            "pilot_in_train": wer(normalizer, pilot_refs, pilot_hyps),
        }
        del model
        torch.cuda.empty_cache()
        print(name, results[name]["val"]["wer"], results[name]["pilot_in_train"]["wer"], flush=True)
    payload = {
        "dataset": rec.PUBLIC_DATASET,
        "val_count": rec.REAL_VAL,
        "seed": rec.SEED,
        "normalizer": "transformers.whisper.EnglishTextNormalizer",
        "note": "Pilot clips were added to training, so pilot WER is not held-out.",
        "models": results,
    }
    REPORT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print("WER_DONE", REPORT, flush=True)


if __name__ == "__main__":
    main()
