"""Needs torch, which the rest of the project does not.   python tests/test_unifault.py"""
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
try:
    import torch
except ImportError:
    sys.exit("skipped: torch is not installed")
import unifault  # noqa: E402

if __name__ == "__main__":
    # resampling: 1000 Hz stays 1000 Hz, now with 1024 samples per 0.1 s
    X = unifault.inputs(np.sin(2 * np.pi * 1000 * np.arange(12288) / 12000))
    assert X.shape == (10, 1024) and all(np.abs(np.fft.rfft(X[1:-1])).argmax(1) == 100)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "x.ckpt"
        a, b = unifault.UniFault().eval(), unifault.UniFault().eval()
        torch.save({"state_dict": {f"model.{k}": v for k, v in a.state_dict().items()}}, path)
        b.load_pretrained(path)
        b.head.load_state_dict(a.head.state_dict())
        x = torch.rand(3, 1024)
        assert torch.equal(a(x), b(x)), "loaded network differs"
        # a file with a missing layer must be refused, not half loaded
        torch.save({"state_dict": {k: v for k, v in a.state_dict().items() if "conv1" not in k}}, path)
        try:
            b.load_pretrained(path)
            raise AssertionError("incomplete checkpoint accepted")
        except ValueError:
            pass
    print("ok")
