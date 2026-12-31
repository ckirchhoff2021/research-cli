"""Tests for the local-image-generator skill CLI (pure CPU / no Metal GPU needed)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_PATH = REPO_ROOT / "skills" / "local-image-generator" / "scripts" / "local_image_cli.py"
SKILL_MD = REPO_ROOT / "skills" / "local-image-generator" / "SKILL.md"
AGENT_LINK = REPO_ROOT / ".agents" / "skills" / "local-image-generator"


def _load_cli_module():
    spec = importlib.util.spec_from_file_location("local_image_cli", CLI_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["local_image_cli"] = mod
    spec.loader.exec_module(mod)
    return mod


cli = _load_cli_module()


def test_skill_files_and_symlink_exist():
    assert SKILL_MD.is_file()
    content = SKILL_MD.read_text(encoding="utf-8")
    assert "name: local-image-generator" in content
    assert AGENT_LINK.is_symlink()
    assert AGENT_LINK.resolve() == (REPO_ROOT / "skills" / "local-image-generator").resolve()


@pytest.mark.parametrize(
    ("preset", "aspect", "width", "height", "expected"),
    [
        ("fast", None, None, None, (512, 512)),
        ("balanced", None, None, None, (768, 768)),
        ("hq", "16:9", None, None, (1024, 576)),
        ("hq", "9:16", None, None, (576, 1024)),
        ("balanced", "4:3", None, None, (768, 576)),
        ("fast", None, 600, 400, (608, 400)),
    ],
)
def test_resolve_dimensions(preset, aspect, width, height, expected):
    assert cli.resolve_dimensions(preset, aspect, width, height) == expected


def test_build_offline_env():
    env = cli.build_offline_env()
    assert env["HF_HUB_OFFLINE"] == "1"
    assert env["TRANSFORMERS_OFFLINE"] == "1"


def test_build_mflux_command_txt2img_and_img2img(tmp_path: Path):
    model_dir = tmp_path / "model"
    out_file = tmp_path / "out.png"
    ref_img = tmp_path / "ref.jpg"

    cmd = cli.build_mflux_command(
        model_path=model_dir,
        base_model="qwen-image-2.1",
        prompt="a sunset over mountains",
        output_path=out_file,
        width=768,
        height=512,
        steps=24,
        seed=42,
        guidance=3.5,
        negative_prompt="blurry",
        image_path=ref_img,
        image_strength=0.55,
        low_ram=True,
        compute_precision="float16",
        step_cache_ratio=0.1,
        metadata=True,
    )
    assert "--model" in cmd and str(model_dir) in cmd
    assert "--base-model" in cmd and "qwen-image-2.1" in cmd
    assert "--negative-prompt" in cmd and "blurry" in cmd
    assert "--image" in cmd and str(ref_img) in cmd and "0.55" in cmd
    assert "--low-ram" in cmd
    assert "--compute-precision" in cmd and "float16" in cmd
    assert "--step-cache-ratio" in cmd and "0.1" in cmd
    assert "--metadata" in cmd


def test_generate_dry_run_and_batch_dry_run(tmp_path: Path, capsys):
    # Create minimal fake checkpoint structure so _ensure_ready passes in any environment
    fake_model = tmp_path / "fake_model"
    for sub in ("processor", "text_encoder", "transformer", "vae"):
        (fake_model / sub).mkdir(parents=True)

    cli.main(
        [
            "generate",
            "--model",
            str(fake_model),
            "--prompt",
            "测试提示词",
            "--preset",
            "fast",
            "--aspect",
            "16:9",
            "--num-images",
            "2",
            "--seed",
            "10",
            "--out-dir",
            str(tmp_path / "out"),
            "--dry-run",
            "--json",
        ]
    )
    captured = capsys.readouterr().out
    assert "512x288" in captured
    assert "DRY-RUN 命令:" in captured
    assert '"seed": 10' in captured
    assert '"seed": 11' in captured

    prompts_file = tmp_path / "prompts.json"
    prompts_file.write_text(
        json.dumps(
            [
                "第一张测试图",
                {"name": "custom", "prompt": "第二张测试图", "aspect": "3:4", "seed": 99},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    cli.main(
        [
            "batch",
            "--model",
            str(fake_model),
            "--prompts-file",
            str(prompts_file),
            "--preset",
            "fast",
            "--out-dir",
            str(tmp_path / "batch_out"),
            "--dry-run",
        ]
    )
    batch_out = capsys.readouterr().out
    assert "custom.png" in batch_out
    assert "384x512" in batch_out
