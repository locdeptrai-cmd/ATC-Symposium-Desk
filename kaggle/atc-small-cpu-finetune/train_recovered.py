# Fine-tune recovered from checkpoint-150/training_args.bin and cpu_model_report.json.
# Base model and step budget match that Kaggle run. The original 1,491/150
# labeled clips are not on disk, so those counts are filled from the public
# jacktol/atc-dataset. The four local pilot-gold clips keep the transcripts
# recorded in cpu_model_report.json and are added to train.

from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
import soundfile as sf
from datasets import Audio, Dataset, concatenate_datasets, load_dataset
from transformers import (
    Seq2SeqTrainer,
    Seq2SeqTrainingArguments,
    WhisperForConditionalGeneration,
    WhisperProcessor,
    set_seed,
)

ROOT = Path(r"C:\ATC Symposium Desk")
AUDIO = ROOT / "ATC-Symposium-Desk" / "data" / "kaggle_finetune" / "audio"
REPORT = ROOT / "kaggle" / "atc-small-cpu-finetune" / "output" / "cpu_model_report.json"
OUTPUT = ROOT / "kaggle" / "atc-small-cpu-finetune" / "output" / "rerun"
CACHE = ROOT / ".cache" / "hf"
BASE_MODEL = "san2003m/whisper-small-atc"
PUBLIC_DATASET = "jacktol/atc-dataset"
SEED = 42
REAL_TRAIN = 1491
REAL_VAL = 150


def pilot_rows() -> list[dict]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    refs = [row["ref"] for row in report["pilot_samples_before"]]
    paths = sorted(AUDIO.glob("pilot-gold-*.wav"))
    if len(paths) != len(refs):
        raise SystemExit("pilot clips %d != report refs %d" % (len(paths), len(refs)))
    # Report order is tan son nhat, vietjet, xin chao mau, xin chao.
    by_slug = {path.stem.removeprefix("pilot-gold-"): path for path in paths}
    ordered = [
        by_slug["tansonnhattower"],
        by_slug["vietjet"],
        by_slug["xinchaomau"],
        by_slug["xinchao"],
    ]
    rows = []
    for path, text in zip(ordered, refs):
        _audio, rate = sf.read(path, dtype="float32", always_2d=False)
        if rate != 16000:
            raise SystemExit("%s is %d Hz, expected 16000" % (path.name, rate))
        rows.append({"audio": str(path), "text": text})
    return rows


def has_text(text):
    return bool((text or "").strip())


def wav_array(audio_value) -> np.ndarray:
    if isinstance(audio_value, str):
        data, rate = sf.read(audio_value, dtype="float32", always_2d=False)
    elif audio_value.get("bytes"):
        data, rate = sf.read(io.BytesIO(audio_value["bytes"]), dtype="float32", always_2d=False)
    else:
        data, rate = sf.read(audio_value["path"], dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    if rate != 16000:
        target = int(round(len(data) * 16000 / rate))
        data = np.interp(
            np.linspace(0.0, len(data) - 1, target),
            np.arange(len(data)),
            data,
        ).astype(np.float32)
    limit = 16000 * 30
    if len(data) > limit:
        data = data[:limit]
    return np.ascontiguousarray(data, dtype=np.float32)


def public_splits():
    print("LOADING_DATASET", PUBLIC_DATASET, flush=True)
    loaded = load_dataset(PUBLIC_DATASET, cache_dir=str(CACHE))
    train = loaded["train"].filter(has_text, input_columns=["text"]).shuffle(seed=SEED)
    val = loaded["test"].filter(has_text, input_columns=["text"]).shuffle(seed=SEED)
    if len(train) < REAL_TRAIN or len(val) < REAL_VAL:
        raise SystemExit(
            "labeled rows train=%d val=%d, need %d/%d"
            % (len(train), len(val), REAL_TRAIN, REAL_VAL)
        )
    train = train.select(range(REAL_TRAIN)).select_columns(["audio", "text"])
    val = val.select(range(REAL_VAL)).select_columns(["audio", "text"])
    # datasets 5 decodes Audio through torchcodec. These files are WAV, and
    # torchcodec cannot load here, so keep the bytes and decode with soundfile.
    train = train.cast_column("audio", Audio(decode=False))
    val = val.cast_column("audio", Audio(decode=False))
    print("DATASET_READY", len(train), len(val), flush=True)
    return train, val


def collate(features, processor):
    audio = [{"input_features": row["input_features"]} for row in features]
    batch = processor.feature_extractor.pad(audio, return_tensors="pt")
    labels_batch = processor.tokenizer.pad(
        [{"input_ids": row["labels"]} for row in features], return_tensors="pt"
    )
    labels = labels_batch["input_ids"].masked_fill(labels_batch.attention_mask.ne(1), -100)
    start_id = processor.tokenizer.convert_tokens_to_ids("<|startoftranscript|>")
    if (labels[:, 0] == start_id).all():
        labels = labels[:, 1:]
    batch["labels"] = labels
    return batch


def prepare(dataset, processor):
    def convert(batch):
        data = wav_array(batch["audio"])
        features = processor.feature_extractor(data, sampling_rate=16000).input_features[0]
        labels = processor.tokenizer(batch["text"]).input_ids
        return {"input_features": features, "labels": labels}

    return dataset.map(convert, remove_columns=dataset.column_names)


def prepare_rows(rows, processor):
    converted = [prepare_one(row, processor) for row in rows]
    return Dataset.from_list(converted)


def prepare_one(row, processor):
    data = wav_array(row["audio"])
    features = processor.feature_extractor(data, sampling_rate=16000).input_features[0]
    labels = processor.tokenizer(row["text"]).input_ids
    return {"input_features": features, "labels": labels}


def main():
    set_seed(SEED)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    train_raw, val_raw = public_splits()
    processor = WhisperProcessor.from_pretrained(
        BASE_MODEL, language="en", task="transcribe", cache_dir=str(CACHE)
    )
    model = WhisperForConditionalGeneration.from_pretrained(BASE_MODEL, cache_dir=str(CACHE))
    model.config.use_cache = False
    model.config.forced_decoder_ids = None
    model.generation_config.forced_decoder_ids = None
    model.generation_config.language = "en"
    model.generation_config.task = "transcribe"
    print("MODEL_READY", BASE_MODEL, flush=True)

    train = prepare(train_raw, processor)
    val = prepare(val_raw, processor)
    train = concatenate_datasets([train, prepare_rows(pilot_rows(), processor)])
    print("FEATURES_READY", len(train), len(val), flush=True)

    def collator_fn(features):
        return collate(features, processor)
    args = Seq2SeqTrainingArguments(
        output_dir=str(OUTPUT),
        per_device_train_batch_size=4,
        per_device_eval_batch_size=4,
        gradient_accumulation_steps=4,
        learning_rate=5e-6,
        warmup_steps=20,
        max_steps=150,
        num_train_epochs=3,
        fp16=True,
        eval_strategy="steps",
        eval_steps=50,
        save_steps=50,
        logging_steps=10,
        save_total_limit=1,
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        predict_with_generate=False,
        remove_unused_columns=False,
        report_to=[],
        seed=SEED,
        dataloader_num_workers=0,
        save_strategy="steps",
    )
    trainer = Seq2SeqTrainer(
        args=args,
        model=model,
        train_dataset=train,
        eval_dataset=val,
        data_collator=collator_fn,
        processing_class=processor,
    )
    processor.save_pretrained(OUTPUT)
    print("TRAIN_START", flush=True)
    trainer.train()
    model.config.use_cache = True
    trainer.save_model(str(OUTPUT))
    processor.save_pretrained(OUTPUT)
    (OUTPUT / "run_config.json").write_text(
        json.dumps(
            {
                "base_model": BASE_MODEL,
                "public_dataset": PUBLIC_DATASET,
                "real_train": REAL_TRAIN,
                "real_val": REAL_VAL,
                "pilot_clips_added_to_train": 4,
                "learning_rate": 5e-6,
                "per_device_train_batch_size": 4,
                "gradient_accumulation_steps": 4,
                "max_steps": 150,
                "warmup_steps": 20,
                "fp16": True,
                "seed": SEED,
                "source": "checkpoint-150/training_args.bin and cpu_model_report.json",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print("TRAIN_DONE", OUTPUT)


if __name__ == "__main__":
    main()
