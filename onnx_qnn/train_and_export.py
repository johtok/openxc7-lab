#!/usr/bin/env python3
"""
Train a real quantized 2-layer MLP (64 -> 15 -> 10) on sklearn's handwritten
8x8 digits dataset (1,797 real images), export it to standard ONNX
(onnx_qnn/qnn_digits.onnx), and save exact integer test vectors for both
Verilog simulation and live EBAZ4205 silicon verification.

Quantization contract (strictly matching Z3-proven pack3_u2xs2_pacc):
  - Inputs:      UINT2 in [0, 3]  (8x8 grayscale pixels scaled from [0, 16])
  - Weights W1:  INT2  in [-2, 1] (signed 2-bit, learned with QAT-lite / STE)
  - Layer 1 acc: signed 10-bit (64 cycles <= T_max 85!)
  - Hidden act:  ReLU + right-shift + clip to UINT2 [0, 3]
  - Weights W2:  INT2  in [-2, 1]
  - Layer 2 acc: signed 10-bit (15 cycles <= T_max 85!)
  - Output:      ArgMax over 10 digit classes (0..9)
"""
import json
from pathlib import Path
import numpy as np
import onnx
from onnx import helper, TensorProto, numpy_helper
from sklearn.datasets import load_digits
from sklearn.model_selection import train_test_split

OUT_DIR = Path(__file__).resolve().parent


def quant_int2(w: np.ndarray) -> tuple[np.ndarray, float]:
    """Symmetric-ish scale into signed INT2 [-2, 1]."""
    scale = max(float(np.max(np.abs(w))), 1e-6) / 1.5
    q = np.clip(np.round(w / scale), -2, 1).astype(np.int8)
    return q, scale


def train_qat_mlp(X_tr: np.ndarray, y_tr: np.ndarray, X_te: np.ndarray, y_te: np.ndarray,
                  hidden: int = 15, epochs: int = 140, lr: float = 0.08, seed: int = 42):
    rng = np.random.default_rng(seed)
    n_in, n_out = X_tr.shape[1], 10
    # Normalized float inputs match UINT2 [0..3] / 3.0
    Xf_tr = X_tr.astype(np.float32) / 3.0
    Xf_te = X_te.astype(np.float32) / 3.0
    Y_tr = np.eye(n_out, dtype=np.float32)[y_tr]

    W1 = rng.normal(0, 0.35, (n_in, hidden)).astype(np.float32)
    b1 = np.zeros(hidden, dtype=np.float32)
    W2 = rng.normal(0, 0.35, (hidden, n_out)).astype(np.float32)
    b2 = np.zeros(n_out, dtype=np.float32)

    bs = 64
    for ep in range(epochs):
        perm = rng.permutation(len(Xf_tr))
        for i in range(0, len(Xf_tr), bs):
            idx = perm[i:i + bs]
            xb, yb = Xf_tr[idx], Y_tr[idx]
            # Straight-through estimator (STE) for INT2 weights + UINT2 ReLU activations
            W1q, s1 = quant_int2(W1)
            W2q, s2 = quant_int2(W2)
            W1e = W1q.astype(np.float32) * s1
            W2e = W2q.astype(np.float32) * s2

            z1 = xb @ W1e + b1
            h_raw = np.maximum(0.0, z1)
            h_q = np.clip(np.round(h_raw * 3.0), 0, 3) / 3.0
            z2 = h_q @ W2e + b2

            # Softmax cross-entropy
            z2s = z2 - np.max(z2, axis=1, keepdims=True)
            ex = np.exp(z2s)
            probs = ex / np.sum(ex, axis=1, keepdims=True)
            dz2 = (probs - yb) / len(xb)

            dW2 = h_q.T @ dz2
            db2 = np.sum(dz2, axis=0)
            dh = dz2 @ W2e.T
            dz1 = dh * ((z1 > 0.0) & (h_raw < 1.15)).astype(np.float32)
            dW1 = xb.T @ dz1
            db1 = np.sum(dz1, axis=0)

            W1 -= lr * dW1
            b1 -= lr * db1
            W2 -= lr * dW2
            b2 -= lr * db2
        if ep in (60, 100):
            lr *= 0.6

    # Export exact integer weights & calibrate integer shift/bias
    W1q, s1 = quant_int2(W1)
    W2q, s2 = quant_int2(W2)

    # Layer 1 integer scale: (X_u2 / 3) @ (W1q * s1) + b1 -> scale into integer acc
    # b1_int = round(b1 * 3 / s1)
    b1_int = np.clip(np.round(b1 * 3.0 / s1), -128, 127).astype(np.int32)
    b2_int = np.clip(np.round(b2 * 3.0 / s2), -128, 127).astype(np.int32)

    # Calibrate power-of-2 right shift rshift1 so hidden matches [0..3] best on train
    z1_tr = X_tr.astype(np.int32) @ W1q.astype(np.int32) + b1_int
    best_acc, best_sh = -1.0, 2
    for sh in (0, 1, 2, 3, 4, 5):
        h_tr = np.clip(np.maximum(0, z1_tr) >> sh, 0, 3)
        z2_tr = h_tr @ W2q.astype(np.int32) + b2_int
        acc = float(np.mean(np.argmax(z2_tr, axis=1) == y_tr))
        if acc > best_acc:
            best_acc, best_sh = acc, sh

    def infer_int(X_u2: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        z1 = X_u2.astype(np.int32) @ W1q.astype(np.int32) + b1_int
        h = np.clip(np.maximum(0, z1) >> best_sh, 0, 3)
        z2 = h @ W2q.astype(np.int32) + b2_int
        return np.argmax(z2, axis=1), z2

    pred_tr, _ = infer_int(X_tr)
    pred_te, z2_te = infer_int(X_te)
    acc_tr = float(np.mean(pred_tr == y_tr))
    acc_te = float(np.mean(pred_te == y_te))
    print(f"Integer QNN (64->{hidden}->10, UINT2 x INT2, rshift1={best_sh}):")
    print(f"  Train accuracy: {acc_tr*100:.2f}% ({np.sum(pred_tr==y_tr)}/{len(y_tr)})")
    print(f"  Test  accuracy: {acc_te*100:.2f}% ({np.sum(pred_te==y_te)}/{len(y_te)})")
    return W1q, b1_int, W2q, b2_int, best_sh, acc_tr, acc_te, pred_te, z2_te


def export_onnx(W1q: np.ndarray, b1: np.ndarray, W2q: np.ndarray, b2: np.ndarray, rshift1: int, path: Path):
    """Export the exact integer quantized graph to standard ONNX."""
    X_in = helper.make_tensor_value_info("input_u2", TensorProto.INT32, [1, W1q.shape[0]])
    Y_out = helper.make_tensor_value_info("pred_class", TensorProto.INT64, [1])
    Z2_out = helper.make_tensor_value_info("logits_i32", TensorProto.INT32, [1, W2q.shape[1]])

    inits = [
        numpy_helper.from_array(W1q.astype(np.int32), name="W1_i2"),
        numpy_helper.from_array(b1.astype(np.int32), name="b1_i32"),
        numpy_helper.from_array(np.array([0], dtype=np.int32), name="zero_i32"),
        numpy_helper.from_array(np.array([3], dtype=np.int32), name="three_i32"),
        numpy_helper.from_array(np.array([2 ** rshift1], dtype=np.int32), name="div1_i32"),
        numpy_helper.from_array(W2q.astype(np.int32), name="W2_i2"),
        numpy_helper.from_array(b2.astype(np.int32), name="b2_i32"),
    ]
    nodes = [
        helper.make_node("MatMul", ["input_u2", "W1_i2"], ["mm1"], name="fc1_matmul"),
        helper.make_node("Add", ["mm1", "b1_i32"], ["z1"], name="fc1_add"),
        helper.make_node("Relu", ["z1"], ["h_relu"], name="fc1_relu"),
        helper.make_node("Div", ["h_relu", "div1_i32"], ["h_shr"], name="fc1_rshift"),
        helper.make_node("Clip", ["h_shr", "zero_i32", "three_i32"], ["h_u2"], name="fc1_clip_u2"),
        helper.make_node("MatMul", ["h_u2", "W2_i2"], ["mm2"], name="fc2_matmul"),
        helper.make_node("Add", ["mm2", "b2_i32"], ["logits_i32"], name="fc2_add"),
        helper.make_node("ArgMax", ["logits_i32"], ["pred_class"], name="out_argmax", axis=1, keepdims=0),
    ]
    graph = helper.make_graph(nodes, "ebaz_qnn_digits", [X_in], [Y_out, Z2_out], inits)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    onnx.checker.check_model(model)
    onnx.save(model, str(path))
    print(f"Exported & validated ONNX model -> {path} ({path.stat().st_size} bytes)")


def main():
    digits = load_digits()
    # Quantize real 8x8 pixels [0..16] -> UINT2 [0..3]
    X_u2 = np.clip(np.round(digits.data * (3.0 / 16.0)), 0, 3).astype(np.uint8)
    y = digits.target.astype(np.int64)
    X_tr, X_te, y_tr, y_te = train_test_split(X_u2, y, test_size=0.2, random_state=42, stratify=y)

    W1q, b1, W2q, b2, sh1, acc_tr, acc_te, pred_te, z2_te = train_qat_mlp(X_tr, y_tr, X_te, y_te)
    onnx_path = OUT_DIR / "qnn_digits.onnx"
    export_onnx(W1q, b1, W2q, b2, sh1, onnx_path)

    # Pick 16 representative held-out test digits (at least 1 of every digit 0..9!)
    picked = []
    for d in range(10):
        idxs = np.where((y_te == d) & (pred_te == d))[0]
        picked.append(int(idxs[0]))
    for idx in range(len(y_te)):
        if len(picked) >= 16:
            break
        if idx not in picked:
            picked.append(idx)

    vec = {
        "n_in": 64,
        "n_hidden": int(W1q.shape[1]),
        "n_out": 10,
        "rshift1": int(sh1),
        "train_acc": round(acc_tr, 4),
        "test_acc": round(acc_te, 4),
        "samples": [
            {
                "idx": i,
                "label": int(y_te[idx]),
                "expected_pred": int(pred_te[idx]),
                "pixels_u2": [int(v) for v in X_te[idx]],
                "logits": [int(v) for v in z2_te[idx]],
            }
            for i, idx in enumerate(picked)
        ],
    }
    vec_path = OUT_DIR / "test_vectors.json"
    vec_path.write_text(json.dumps(vec, indent=2))
    print(f"Saved 16 held-out test vectors -> {vec_path}")
    print("Sample labels vs expected ONNX preds:", [(s["label"], s["expected_pred"]) for s in vec["samples"]])


if __name__ == "__main__":
    main()
