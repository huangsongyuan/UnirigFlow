"""Tests for the flash-attn MHA compatibility shim and the run_unirig launcher.

The MHA tests need torch; they are skipped when the server venv is the
lightweight one (torch lives in the isolated UniRig venv on real installs).
"""

from __future__ import annotations

import json
import math
import sys

import pytest

from unirigflow.backends import run_unirig


def _mha_class():
    pytest.importorskip("torch")
    from unirigflow.backends._flash_attn_compat import MHA

    return MHA


def test_cross_attention_parameter_names_and_shapes_match_flash_attn():
    MHA = _mha_class()
    module = MHA(embed_dim=8, num_heads=2, num_heads_kv=1, cross_attn=True)
    names = {name for name, _ in module.named_parameters()}
    assert names == {"Wq.weight", "Wq.bias", "Wkv.weight", "Wkv.bias", "out_proj.weight", "out_proj.bias"}
    head_dim = 8 // 2
    assert tuple(module.Wq.weight.shape) == (8, 8)
    assert tuple(module.Wkv.weight.shape) == (2 * head_dim * 1, 8)
    assert tuple(module.out_proj.weight.shape) == (8, 8)
    assert module.cross_attn is True and module.use_flash_attn is False


def test_self_attention_uses_fused_wqkv():
    MHA = _mha_class()
    module = MHA(embed_dim=8, num_heads=2, cross_attn=False)
    names = {name for name, _ in module.named_parameters()}
    assert names == {"Wqkv.weight", "Wqkv.bias", "out_proj.weight", "out_proj.bias"}
    assert tuple(module.Wqkv.weight.shape) == (8 * 3, 8)


def test_embed_dim_must_be_divisible_by_heads():
    MHA = _mha_class()
    with pytest.raises(ValueError, match="divisible"):
        MHA(embed_dim=10, num_heads=3, cross_attn=True)


def test_cross_attention_forward_matches_manual_attention():
    torch = pytest.importorskip("torch")
    MHA = _mha_class()
    torch.manual_seed(0)
    module = MHA(embed_dim=8, num_heads=2, num_heads_kv=1, cross_attn=True, dropout=0.0)
    module.eval()
    x = torch.randn(2, 3, 8)
    x_kv = torch.randn(2, 5, 8)

    with torch.no_grad():
        out = module(x, x_kv)
        assert tuple(out.shape) == (2, 3, 8)

        # Manual path using the module weights exactly like the upstream non-flash MHA.
        batch, seqlen, embed_dim = x.shape
        heads, head_dim = 2, 4
        q = module.Wq(x).view(batch, seqlen, heads, head_dim).transpose(1, 2)
        kv = module.Wkv(x_kv).view(batch, x_kv.shape[1], 2, 1, head_dim)
        kv = kv.repeat_interleave(heads // 1, dim=3)
        k, v = kv.unbind(dim=2)
        k, v = k.transpose(1, 2), v.transpose(1, 2)
        scores = torch.einsum("bhqd,bhkd->bhqk", q, k * (1.0 / math.sqrt(head_dim)))
        attn = torch.softmax(scores, dim=-1, dtype=v.dtype)
        context = torch.einsum("bhqk,bhkd->bhqd", attn, v)
        context = context.transpose(1, 2).reshape(batch, seqlen, embed_dim)
        expected = module.out_proj(context)

        assert torch.allclose(out, expected, atol=1e-6)

        # Missing x_kv falls back to self-attention over x.
        assert torch.allclose(module(x), module(x, None), atol=0)
        assert torch.allclose(module(x, x_kv=x), module(x), atol=0)


def test_self_attention_and_return_residual():
    torch = pytest.importorskip("torch")
    MHA = _mha_class()
    torch.manual_seed(1)
    module = MHA(embed_dim=8, num_heads=2, cross_attn=False, return_residual=True)
    module.eval()
    x = torch.randn(2, 3, 8)
    with torch.no_grad():
        out, residual = module(x)
    assert tuple(out.shape) == (2, 3, 8)
    assert residual is x

    plain = MHA(embed_dim=8, num_heads=2, cross_attn=False)
    plain.load_state_dict(module.state_dict())
    plain.eval()
    with torch.no_grad():
        assert torch.allclose(plain(x), out, atol=1e-6)


def test_install_fallback_registers_fake_module(monkeypatch):
    MHA = _mha_class()
    for name in ("flash_attn", "flash_attn.modules", "flash_attn.modules.mha"):
        monkeypatch.setitem(sys.modules, name, None)  # simulate "not installed"
    assert run_unirig.install_flash_attn_fallback() is True
    import flash_attn  # noqa: F401
    import flash_attn.modules.mha as mha

    assert mha.MHA is MHA
    assert sys.modules["flash_attn.modules.mha"] is mha
    assert run_unirig.install_flash_attn_fallback() is False


def test_runner_executes_repo_run_py_with_rewritten_argv(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "run.py").write_text(
        "import json, pathlib, sys\npathlib.Path('captured.json').write_text(json.dumps(sys.argv))\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(repo)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(run_unirig, "install_flash_attn_fallback", lambda: True)
    monkeypatch.setattr(sys, "argv", ["run_unirig.py", "--task=x.yaml", "--seed=0"])

    run_unirig.main()

    captured = json.loads((repo / "captured.json").read_text(encoding="utf-8"))
    assert captured == [str(repo / "run.py"), "--task=x.yaml", "--seed=0"]
    assert "PyTorch MHA" in capsys.readouterr().out


def test_runner_reports_missing_run_py(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_unirig, "install_flash_attn_fallback", lambda: False)
    monkeypatch.setattr(sys, "argv", ["run_unirig.py"])
    with pytest.raises(SystemExit) as exc:
        run_unirig.main()
    assert exc.value.code == 2
    assert "找不到 UniRig 入口" in capsys.readouterr().err
