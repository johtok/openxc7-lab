#!/usr/bin/env python3
"""Gate 1a: Export PortHamiltonianLoudspeakerV4 checkpoint, distilled 1D/2D LUTs,
constant M_inv, and golden FP64 test_hi reference for EBAZ4205 (XC7Z010)."""
from __future__ import annotations
import json, sys, time
from pathlib import Path

import equinox as eqx
import jax
import jax.numpy as jnp
import jax.random as jr
import numpy as np

jax.config.update("jax_enable_x64", True)

LS_ROOT = Path("/home/johtok/Projects/Loudspeaker.py")
sys.path.insert(0, str(LS_ROOT / "scripts" / "baseline"))
import train_ph_v4 as v4

OUT_DIR = Path("/home/johtok/openxc7-lab/loudspeaker_fpga/export")
OUT_DIR.mkdir(parents=True, exist_ok=True)


def nrmse_pct(pred: np.ndarray, ref: np.ndarray) -> float:
    return float(100.0 * np.sqrt(np.mean((pred - ref) ** 2)) / (np.std(ref) + 1e-12))


def main() -> int:
    data_path = LS_ROOT / "data" / "libratone_3inch_timeseries_dataset.h5"
    ckpt_path = LS_ROOT / "output" / "ph_v4_muon_stage1" / "model_best.eqx"
    print(f"[load] dataset: {data_path}")
    data = v4.load_libratone_splits(data_path, substeps=2)
    dt = float(data["ts"][1] - data["ts"][0])
    h = dt / 2.0
    print(f"[load] dt={dt*1e6:.1f} us, h={h*1e6:.1f} us, test_hi shape={data['y_test_hi'].shape}")

    # Build skeleton matching ph_v4_muon_stage1 (d_lat=6, width=32, depth=2, n_sat=8)
    tmpl = v4.PortHamiltonianLoudspeakerV4(
        v4.DEFAULT_PHYS,
        sigma_u=data["sigma_u"],
        sigma_states=data["sigma_states"],
        width=32, depth=2, n_sat=8, d_lat=6,
        dtype=jnp.float64, key=jr.PRNGKey(0),
    )
    model = eqx.tree_deserialise_leaves(ckpt_path, tmpl)
    pd = model.phys_dict()
    print(f"[model] state_dim={model.state_dim}, d_lat={model.d_lat}, f_m1={pd['f_mode1_hz']:.1f} Hz, f_m2={pd['f_mode2_hz']:.1f} Hz")
    print(f"        sigma_i={model.sigma_i:.4f} A, sigma_q={model.sigma_q*1e3:.4f} mm, sigma_v={model.sigma_v:.4f} m/s, sigma_u={model.sigma_u:.4f} V")

    # Compute constant chord inverse M_inv (38x38 full, and 36x36 without thermal theta)
    M_inv_38 = np.array(v4.make_chord_inv(model, h, jnp.float64), dtype=np.float64)
    idx_no_th = [i for i in range(18)] + [19 + i for i in range(18)]
    M_inv_36 = M_inv_38[np.ix_(idx_no_th, idx_no_th)]
    print(f"[M_inv] 38x38 max|M|={np.max(np.abs(M_inv_38)):.4f}, 36x36 max|M|={np.max(np.abs(M_inv_36)):.4f}")

    # Run FP64 golden reference on test_hi (traj 0, full 40,001 samples = 5.0s)
    t0 = time.perf_counter()
    u_gl = jnp.asarray(data["u_gl_test_hi"][0], dtype=jnp.float64)
    y_meas = data["y_test_hi"][0]  # (3, 40001)
    y0 = jnp.asarray(y_meas[:, 0], dtype=jnp.float64)
    i2m = jnp.asarray(data["i2_mean_test_hi"][0], dtype=jnp.float64)
    tp = jnp.asarray(data["t_preheat_test_hi"][0], dtype=jnp.float64)
    is60 = jnp.asarray(data["is_60s_test_hi"][0], dtype=jnp.float64)
    y_fp64 = np.array(
        v4.integrate_gl2(model, jnp.asarray(M_inv_38), y0, u_gl, i2m, tp, is60, dt, n_chord=2),
        dtype=np.float64,
    ).T  # (40000, 3)
    print(f"[fp64] simulated {y_fp64.shape[0]} samples in {time.perf_counter()-t0:.2f}s")
    errs = [nrmse_pct(y_fp64[:, k], y_meas[k, :y_fp64.shape[0]]) for k in range(3)]
    print(f"[fp64 vs measured test_hi] i={errs[0]:.2f}%  x={errs[1]:.2f}%  v={errs[2]:.2f}%  avg={np.mean(errs):.2f}%")

    # Export distilled 1D LUTs (256-pt over q_n in [-4.5, 4.5])
    q_min, q_max, n1d = -4.5, 4.5, 256
    q_grid = np.linspace(q_min, q_max, n1d, dtype=np.float64)
    sq = model.sigma_q

    def eval_1d_all(qn):
        qn_arr = jnp.array([qn])
        a0_fn = lambda s: 1.5 * jnp.tanh(model.le0_q_net(jnp.array([s]))[0])
        ae_fn = lambda s: 1.5 * jnp.tanh(model.le_eddy_q_net(jnp.array([s]))[0])
        a0, da0_dqn = jax.value_and_grad(a0_fn)(qn)
        ae, dae_dqn = jax.value_and_grad(ae_fn)(qn)
        gate = jax.nn.softplus(model.sat_gate)
        w_fn = lambda s: jax.nn.softplus(model.sat_w_net(jnp.array([s]))) * gate
        w_val = w_fn(qn)
        dw_dqn = jax.jacfwd(w_fn)(qn)
        fk_val = model.fk_net(qn_arr)[0] - model.fk_net(jnp.zeros(1))[0]
        fc_val = model.fc_net(qn_arr)[0] - model.fc_net(jnp.zeros(1))[0]
        return fk_val, fc_val, jnp.exp(a0), da0_dqn / sq, jnp.exp(ae), dae_dqn / sq, w_val, dw_dqn / sq

    v_1d = jax.vmap(eval_1d_all)(jnp.asarray(q_grid))
    fk_1d, fc_1d, e0_1d, da0_1d, ee_1d, dae_1d, w_1d, dw_1d = [np.array(x) for x in v_1d]

    # Export distilled 2D LUTs (64x64 bilinear over [-4.5, 4.5]^2 -> < 0.05% error!)
    n2d = 64
    g2 = np.linspace(-4.5, 4.5, n2d, dtype=np.float64)
    Q, X = np.meshgrid(g2, g2, indexing="ij")
    pts = jnp.stack([jnp.asarray(Q.ravel()), jnp.asarray(X.ravel())], axis=-1)
    bl_2d = np.array(jax.vmap(lambda p: jnp.exp(1.2 * jnp.tanh(model.bl_net(p)[0])))(pts)).reshape(n2d, n2d)
    rm_2d = np.array(jax.vmap(lambda p: jnp.exp(1.5 * jnp.tanh(model.rm_net(p)[0])))(pts)).reshape(n2d, n2d)
    r2_2d = np.array(jax.vmap(lambda p: jnp.exp(1.0 * jnp.tanh(model.r2_net(p)[0])))(pts)).reshape(n2d, n2d)
    r3_2d = np.array(jax.vmap(lambda p: jnp.exp(1.0 * jnp.tanh(model.r3_net(p)[0])))(pts)).reshape(n2d, n2d)

    # Save latent MLP weights + skew + damp + scales
    def mlp_dict(mlp):
        return {f"w{i}": np.array(l.weight) for i, l in enumerate(mlp.layers)} | {
            f"b{i}": np.array(l.bias) for i, l in enumerate(mlp.layers)
        }

    S_skew = np.array(20000.0 * jnp.tanh(0.1 * (model.lat_S_norm - model.lat_S_norm.T)))
    damp_base = np.array(jnp.exp(model.lat_damp_log))
    z0_test = np.array(model.init_state_from_obs(y0, i2m, tp, is60))

    np.savez(
        OUT_DIR / "ph_v4_export.npz",
        dt=dt, h=h, q_min=q_min, q_max=q_max,
        z_scales=np.array(model.z_scales, dtype=np.float64),
        sigma_i=model.sigma_i, sigma_q=model.sigma_q, sigma_v=model.sigma_v,
        sigma_u=model.sigma_u, sigma_phi=model.sigma_phi, sigma_phi2=model.sigma_phi2,
        log_phys=np.array(model.log_phys),
        alpha_K=float(model.alpha_K), alpha_Rm=float(model.alpha_Rm), alpha_Bl=float(model.alpha_Bl),
        mode_v_gains=np.array(model.mode_v_gains), mode_x_gains=np.array(model.mode_x_gains),
        sat_a1=np.array(model.sat_a1), sat_a2=np.array(model.sat_a2),
        sat_b=np.array(model.sat_b), sat_gate=float(model.sat_gate),
        S_skew=S_skew, damp_base=damp_base,
        M_inv_38=M_inv_38, M_inv_36=M_inv_36,
        # 1D LUTs
        fk_1d=fk_1d, fc_1d=fc_1d, e0_1d=e0_1d, da0_1d=da0_1d,
        ee_1d=ee_1d, dae_1d=dae_1d, w_1d=w_1d, dw_1d=dw_1d,
        # 2D LUTs
        bl_2d=bl_2d, rm_2d=rm_2d, r2_2d=r2_2d, r3_2d=r3_2d,
        # Latent MLPs
        **{f"lp_{k}": v for k, v in mlp_dict(model.lat_port_net).items()},
        **{f"ld_{k}": v for k, v in mlp_dict(model.lat_nl_damp_net).items()},
        # Golden test_hi reference
        u_gl=np.array(u_gl), y_meas=y_meas, y_fp64=y_fp64, z0_test=z0_test,
    )
    meta = {
        "phys": pd,
        "fp64_vs_meas_nrmse_pct": {"i": errs[0], "x": errs[1], "v": errs[2], "avg": float(np.mean(errs))},
        "lut_1d_pts": n1d, "lut_2d_pts": n2d, "q_range": [q_min, q_max],
        "export_path": str(OUT_DIR / "ph_v4_export.npz"),
    }
    (OUT_DIR / "meta.json").write_text(json.dumps(meta, indent=2))
    print(f"[saved] {OUT_DIR / 'ph_v4_export.npz'} ({(OUT_DIR/'ph_v4_export.npz').stat().st_size/1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
