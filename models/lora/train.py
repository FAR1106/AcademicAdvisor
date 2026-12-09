"""LoRA fine-tuning of the Qwen3-4B base model with Hugging Face Transformers + PEFT.

The pretrained weights stay frozen; only the LoRA matrices are trained. After training,
the adapter is merged into a copy of the Ollama GGUF and registered with Ollama so that
inference uses the same runtime as the other architectures.

Usage:
    python -m models.lora.train --adapter-id 3                 # queued from the API (tracked in MySQL)
    python -m models.lora.train --from-file data/raw/catalog.csv --institution-name "Demo University" --name demo
    python -m models.lora.train --from-file ... --measure-steps 6    # only measure step time on this hardware
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from dataclasses import asdict
from pathlib import Path

from models.lora.dataset_builder import (TrainingExample, build_examples, select_training_courses,
                                         split_train_validation)
from models.lora.hardware import select_device
from shared.config import ADAPTER_DIR, BASE_DIR, TRAINING_DATA_DIR, get_settings
from shared.dataset_loader import load_table, suggest_mapping
from shared.preprocessing import CourseRecord, normalise_dataset
from shared.utilities import sha256_file

DEFAULTS = {"rank": 16, "alpha": 32, "dropout": 0.05, "target_modules": ["q_proj", "k_proj", "v_proj", "o_proj"],
            "last_n_layers": 12, "learning_rate": 2e-4, "epochs": 2, "grad_accumulation": 4, "max_seq_len": 512,
            "per_course": 3, "max_courses": 240, "validation_fraction": 0.1, "seed": 7, "warmup_ratio": 0.05}


def load_records(path: Path, mapping: dict[str, str] | None) -> tuple[list[CourseRecord], dict[str, str]]:
    df, _, _ = load_table(path.name, path.read_bytes())
    if mapping is None:
        mapping = {s.column: s.target for s in suggest_mapping(df)}
    records, report = normalise_dataset(df, mapping)
    if not records:
        raise SystemExit(f"No valid course records in {path} (status {report.status}).")
    return records, mapping


def encode(tokenizer, example: TrainingExample, max_len: int) -> dict:
    """Token ids and labels; the loss is computed on the assistant turn only."""
    prompt = tokenizer.apply_chat_template(
        [{"role": "system", "content": example.system}, {"role": "user", "content": example.user}],
        tokenize=False, add_generation_prompt=True)
    if prompt.rstrip().endswith("<think>"):  # template already opens the reasoning block
        target = f"{example.thinking}\n</think>\n\n{example.answer}<|im_end|>\n"
        if not prompt.endswith("\n"):
            prompt += "\n"
    else:
        target = f"{example.assistant_text()}<|im_end|>\n"
    p_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    t_ids = tokenizer(target, add_special_tokens=False)["input_ids"]
    if len(p_ids) + len(t_ids) > max_len:
        p_ids = p_ids[: max(max_len - len(t_ids), 8)]
        t_ids = t_ids[: max_len - len(p_ids)]
    return {"input_ids": p_ids + t_ids, "labels": [-100] * len(p_ids) + t_ids}


class Progress:
    """Writes training state to the adapter_versions row (API mode) and to stdout."""

    def __init__(self, adapter_id: int | None) -> None:
        self.adapter_id = adapter_id

    def update(self, **fields) -> None:
        if self.adapter_id is None:
            return
        from backend.app.database.connection import session_scope
        from backend.app.database.models import AdapterVersion, utcnow

        with session_scope() as db:
            adapter = db.get(AdapterVersion, self.adapter_id)
            for key, value in fields.items():
                if key == "metrics":
                    adapter.metrics = {**(adapter.metrics or {}), **value}
                elif key == "config":
                    adapter.config = {**(adapter.config or {}), **value}
                else:
                    setattr(adapter, key, value)
            if fields.get("status") in ("ready", "failed"):
                adapter.completed_at = utcnow()


def evaluate(model, batches, device, torch) -> float:
    model.eval()
    total, count = 0.0, 0
    with torch.no_grad():
        for b in batches:
            ids = torch.tensor([b["input_ids"]], device=device)
            labels = torch.tensor([b["labels"]], device=device)
            total += float(model(input_ids=ids, labels=labels).loss.float().item())
            count += 1
    model.train()
    return total / max(count, 1)


def train(args: argparse.Namespace) -> dict:
    settings = get_settings()
    cfg = {**DEFAULTS, **{k: v for k, v in vars(args).items() if k in DEFAULTS and v is not None}}
    progress = Progress(args.adapter_id)
    institution_id = dataset_version_id = None
    mapping = None

    if args.adapter_id is not None:
        from backend.app.database.connection import session_scope
        from backend.app.database.models import AdapterVersion, DatasetUpload, DatasetVersion, Institution

        with session_scope() as db:
            adapter = db.get(AdapterVersion, args.adapter_id)
            if adapter is None:
                raise SystemExit(f"Adapter {args.adapter_id} not found")
            cfg.update({k: v for k, v in (adapter.config or {}).items() if k in DEFAULTS})
            institution_id, dataset_version_id = adapter.institution_id, adapter.trained_dataset_version_id
            institution_name = db.get(Institution, institution_id).name
            version = db.get(DatasetVersion, dataset_version_id)
            upload = db.get(DatasetUpload, version.upload_id)
            source, mapping = Path(upload.stored_path), upload.confirmed_mapping
            name = f"institution_{institution_id}_adapter_{adapter.version_number}"
            ollama_name = f"academicadvisor-lora-i{institution_id}-a{adapter.version_number}"
            subjects = (adapter.config or {}).get("subjects")
    else:
        source, institution_name, name = Path(args.from_file), args.institution_name, args.name
        ollama_name = f"academicadvisor-lora-{args.name}"
        subjects = args.subjects.split(",") if args.subjects else None

    random.seed(cfg["seed"])
    out_dir = ADAPTER_DIR / name
    data_dir = TRAINING_DATA_DIR / name
    out_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    # 1. Training data ------------------------------------------------------------
    records, mapping = load_records(source, mapping)
    train_codes = select_training_courses(records, cfg["max_courses"], subjects, cfg["seed"])
    examples = build_examples(records, train_codes, institution_name, seed=cfg["seed"], per_course=cfg["per_course"])
    train_set, val_set = split_train_validation(examples, cfg["validation_fraction"], cfg["seed"])
    for label, subset in (("train", train_set), ("validation", val_set)):
        with open(data_dir / f"{label}.jsonl", "w", encoding="utf-8") as fh:
            for e in subset:
                fh.write(json.dumps(asdict(e), ensure_ascii=False) + "\n")
    print(f"[data] {len(records)} records, {len(train_codes)} training courses, {len(train_set)} train / {len(val_set)} validation examples")

    # 2. Hardware -----------------------------------------------------------------
    device, dtype_name, hardware = select_device(args.device)
    print(f"[hardware] device={device} dtype={dtype_name} torch={hardware['torch']} xpu={hardware['xpu']} cuda={hardware['cuda']}")
    progress.update(status="training", config={**cfg, "device": device, "dtype": dtype_name, "subjects": subjects},
                    metrics={"hardware": hardware, "train_examples": len(train_set), "validation_examples": len(val_set),
                             "training_courses": len(train_codes)})

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.manual_seed(cfg["seed"])
    dtype = getattr(torch, dtype_name)
    t0 = time.time()
    try:
        tokenizer = AutoTokenizer.from_pretrained(settings.hf_base_model, local_files_only=True)
        base = AutoModelForCausalLM.from_pretrained(settings.hf_base_model, dtype=dtype, local_files_only=True)
    except OSError:
        tokenizer = AutoTokenizer.from_pretrained(settings.hf_base_model)
        base = AutoModelForCausalLM.from_pretrained(settings.hf_base_model, dtype=dtype)
    base.to(device)
    load_seconds = round(time.time() - t0, 1)
    n_layers = base.config.num_hidden_layers
    layers = list(range(n_layers - cfg["last_n_layers"], n_layers))
    lora_cfg = LoraConfig(r=cfg["rank"], lora_alpha=cfg["alpha"], lora_dropout=cfg["dropout"], bias="none",
                          target_modules=cfg["target_modules"], layers_to_transform=layers, task_type="CAUSAL_LM")
    model = get_peft_model(base, lora_cfg)
    trainable = [p for p in model.parameters() if p.requires_grad]
    for p in trainable:  # keep the trained matrices in float32 so small updates are not lost to bf16 rounding
        p.data = p.data.float()
    n_trainable = sum(p.numel() for p in trainable)
    n_total = sum(p.numel() for p in model.parameters())
    frozen_trainable = [n for n, p in model.named_parameters() if p.requires_grad and "lora_" not in n]
    assert not frozen_trainable, f"Base weights must stay frozen, but these are trainable: {frozen_trainable[:3]}"
    print(f"[model] loaded in {load_seconds}s; trainable {n_trainable:,} of {n_total:,} ({100 * n_trainable / n_total:.3f}%), layers {layers[0]}-{layers[-1]}")

    train_enc = [encode(tokenizer, e, cfg["max_seq_len"]) for e in train_set]
    val_enc = [encode(tokenizer, e, cfg["max_seq_len"]) for e in val_set]
    mean_len = sum(len(e["input_ids"]) for e in train_enc) / len(train_enc)

    optimizer = torch.optim.AdamW(trainable, lr=cfg["learning_rate"], weight_decay=0.0)
    total_steps = math.ceil(len(train_enc) * cfg["epochs"])
    if args.measure_steps:
        total_steps = args.measure_steps
    updates = max(1, total_steps // cfg["grad_accumulation"])
    warmup = max(1, int(updates * cfg["warmup_ratio"]))
    schedule = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda u: (u + 1) / warmup if u < warmup else
                                                 0.5 * (1 + math.cos(math.pi * (u - warmup) / max(1, updates - warmup))))

    # 3. Training -----------------------------------------------------------------
    history: list[dict] = []
    initial_val = evaluate(model, val_enc, device, torch) if not args.measure_steps else None
    if initial_val is not None:
        print(f"[train] validation loss before training: {initial_val:.4f}")
        history.append({"step": 0, "epoch": 0, "validation_loss": round(initial_val, 4)})
    model.train()
    order: list[int] = []
    rng = random.Random(cfg["seed"])
    while len(order) < total_steps:
        epoch_order = list(range(len(train_enc)))
        rng.shuffle(epoch_order)
        order += epoch_order
    order = order[:total_steps]
    started = time.time()
    running, step_times = [], []
    optimizer.zero_grad()
    steps_per_epoch = len(train_enc)
    for step, idx in enumerate(order, start=1):
        ts = time.time()
        item = train_enc[idx]
        ids = torch.tensor([item["input_ids"]], device=device)
        labels = torch.tensor([item["labels"]], device=device)
        loss = model(input_ids=ids, labels=labels).loss.float()
        if not torch.isfinite(loss):
            raise RuntimeError(f"Loss became non-finite at step {step}")
        (loss / cfg["grad_accumulation"]).backward()
        if step % cfg["grad_accumulation"] == 0 or step == total_steps:
            torch.nn.utils.clip_grad_norm_(trainable, 1.0)
            optimizer.step()
            schedule.step()
            optimizer.zero_grad()
        running.append(float(loss.item()))
        step_times.append(time.time() - ts)
        if step % 20 == 0 or step == total_steps:
            avg = sum(running[-20:]) / len(running[-20:])
            eta = (total_steps - step) * (sum(step_times[-20:]) / len(step_times[-20:]))
            print(f"[train] step {step}/{total_steps} loss {avg:.4f} {step_times[-1]:.2f}s/step eta {eta / 60:.1f} min", flush=True)
            history.append({"step": step, "epoch": round(step / steps_per_epoch, 3), "train_loss": round(avg, 4)})
            progress.update(metrics={"history": history, "step": step, "total_steps": total_steps})
        if not args.measure_steps and (step % steps_per_epoch == 0 or step == total_steps):
            val_loss = evaluate(model, val_enc, device, torch)
            epoch = round(step / steps_per_epoch, 3)
            print(f"[train] epoch {epoch}: validation loss {val_loss:.4f}", flush=True)
            history.append({"step": step, "epoch": epoch, "validation_loss": round(val_loss, 4)})
            model.save_pretrained(str(out_dir / f"checkpoint-epoch-{math.ceil(epoch)}"))
            progress.update(metrics={"history": history})
    train_seconds = round(time.time() - started, 1)

    if args.measure_steps:
        mean_step = sum(step_times[1:]) / max(len(step_times) - 1, 1)
        full = len(train_enc) * cfg["epochs"] * mean_step
        report = {"device": device, "dtype": dtype_name, "mean_step_seconds": round(mean_step, 2), "mean_tokens": round(mean_len),
                  "train_examples": len(train_enc), "estimated_full_training_minutes": round(full / 60, 1)}
        print("[measure] " + json.dumps(report))
        return report

    model.save_pretrained(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))
    train_losses = [h["train_loss"] for h in history if "train_loss" in h]
    val_losses = [h["validation_loss"] for h in history if "validation_loss" in h]
    manifest = {
        "name": name, "ollama_model_name": ollama_name, "base_model": settings.base_model_name, "hf_base_model": settings.hf_base_model,
        "institution_name": institution_name, "institution_id": institution_id, "dataset_version_id": dataset_version_id,
        "source_file": str(source.name), "source_sha256": sha256_file(source), "mapping": mapping,
        "config": {**cfg, "device": device, "dtype": dtype_name, "layers": layers, "subjects": subjects},
        "hardware": hardware, "trainable_parameters": n_trainable, "total_parameters": n_total,
        "training_courses": train_codes, "train_examples": len(train_set), "validation_examples": len(val_set),
        "mean_sequence_tokens": round(mean_len), "model_load_seconds": load_seconds, "training_seconds": train_seconds,
        "mean_step_seconds": round(sum(step_times) / len(step_times), 3),
        "initial_validation_loss": round(initial_val, 4), "final_validation_loss": val_losses[-1] if val_losses else None,
        "final_train_loss": train_losses[-1] if train_losses else None, "history": history,
        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (out_dir / "training_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"[train] finished in {train_seconds / 60:.1f} min; adapter saved to {out_dir.relative_to(BASE_DIR)}")
    progress.update(status="merging", adapter_path=str(out_dir.relative_to(BASE_DIR)), metrics={
        "history": history, "training_seconds": train_seconds, "trainable_parameters": n_trainable,
        "initial_validation_loss": manifest["initial_validation_loss"], "final_validation_loss": manifest["final_validation_loss"],
        "final_train_loss": manifest["final_train_loss"], "training_course_codes": train_codes})

    del model, base, optimizer
    if device == "xpu":
        torch.xpu.empty_cache()

    # 4. Merge into GGUF and register with Ollama ----------------------------------
    if not args.skip_merge:
        from models.lora.gguf_merge import merge_and_register

        merge = merge_and_register(out_dir, ollama_name)
        manifest["merge"] = merge
        (out_dir / "training_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        progress.update(status="ready", ollama_model_name=ollama_name, metrics={"merge": merge})
        if args.adapter_id is not None:
            _activate_if_first(args.adapter_id)
    return manifest


def _activate_if_first(adapter_id: int) -> None:
    from sqlalchemy import select

    from backend.app.database.connection import session_scope
    from backend.app.database.models import AdapterVersion

    with session_scope() as db:
        adapter = db.get(AdapterVersion, adapter_id)
        others = db.scalars(select(AdapterVersion).where(AdapterVersion.institution_id == adapter.institution_id,
                                                         AdapterVersion.is_active.is_(True))).all()
        for other in others:
            other.is_active = False
        adapter.is_active = True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--adapter-id", type=int)
    parser.add_argument("--from-file")
    parser.add_argument("--institution-name", default="Demo University")
    parser.add_argument("--name", default="standalone")
    parser.add_argument("--subjects", help="Comma-separated subject prefixes to train on, e.g. CS,MATH")
    parser.add_argument("--max-courses", type=int, dest="max_courses")
    parser.add_argument("--epochs", type=float)
    parser.add_argument("--rank", type=int)
    parser.add_argument("--learning-rate", type=float, dest="learning_rate")
    parser.add_argument("--last-n-layers", type=int, dest="last_n_layers")
    parser.add_argument("--per-course", type=int, dest="per_course")
    parser.add_argument("--max-seq-len", type=int, dest="max_seq_len")
    parser.add_argument("--device", default="auto", choices=["auto", "xpu", "cuda", "cpu"])
    parser.add_argument("--measure-steps", type=int, default=0, help="Run only this many steps and report the step time")
    parser.add_argument("--skip-merge", action="store_true")
    args = parser.parse_args()
    if args.adapter_id is None and not args.from_file:
        parser.error("Give --adapter-id or --from-file")
    try:
        train(args)
    except BaseException as exc:
        if args.adapter_id is not None and not isinstance(exc, SystemExit):
            Progress(args.adapter_id).update(status="failed", error=f"{type(exc).__name__}: {exc}"[:2000])
        raise


if __name__ == "__main__":
    main()
