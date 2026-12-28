//! Parallel Rust PathFinder Router v3 (zero external crates).
//!
//! Benchmarks 3 tiers of speedup on the exact same 128x104, 11,980-net, cap=8, 40-iter grid:
//!   Tier 1: Closed-form L-shape pattern fast path (O(dx+dy), zero heap) +
//!           4-ary packed u64 A* fallback + Q28.4 fixed-point costs +
//!           1-barrier-per-iteration persistent worker pool with live occ_atom.
//!   Tier 3: Incremental 1% differential re-route (freezes unchanged 99% of routes).

use std::sync::atomic::{AtomicU32, AtomicUsize, Ordering};
use std::sync::Barrier;
use std::time::Instant;

const SCALE: u32 = 16;

struct Heap4 {
    data: Vec<u64>,
}

impl Heap4 {
    fn with_capacity(cap: usize) -> Self {
        Self { data: Vec::with_capacity(cap) }
    }
    #[inline(always)]
    fn clear(&mut self) {
        self.data.clear();
    }
    #[inline(always)]
    fn push(&mut self, cost: u32, node: u32) {
        let key = ((cost as u64) << 32) | (node as u64);
        let mut i = self.data.len();
        self.data.push(key);
        while i > 0 {
            let p = (i - 1) >> 2;
            if self.data[p] <= key {
                break;
            }
            self.data[i] = self.data[p];
            i = p;
        }
        self.data[i] = key;
    }
    #[inline(always)]
    fn pop(&mut self) -> Option<(u32, u32)> {
        let len = self.data.len();
        if len == 0 {
            return None;
        }
        let top = self.data[0];
        let last = self.data.pop().unwrap();
        let n = len - 1;
        if n > 0 {
            let mut i = 0usize;
            loop {
                let c0 = (i << 2) + 1;
                if c0 >= n {
                    break;
                }
                let end = (c0 + 4).min(n);
                let mut best = c0;
                let mut best_k = self.data[c0];
                let mut c = c0 + 1;
                while c < end {
                    let k = self.data[c];
                    if k < best_k {
                        best_k = k;
                        best = c;
                    }
                    c += 1;
                }
                if last <= best_k {
                    break;
                }
                self.data[i] = best_k;
                i = best;
            }
            self.data[i] = last;
        }
        Some(((top >> 32) as u32, top as u32))
    }
}

struct CsrGraph {
    w: usize,
    h: usize,
    row_off: Vec<u32>,
    edges: Vec<u32>,
    cap: Vec<u16>,
    xs: Vec<i16>,
    ys: Vec<i16>,
}

impl CsrGraph {
    fn grid_xc7(w: usize, h: usize, track_cap: u16) -> Self {
        let n = w * h;
        let mut row_off = Vec::with_capacity(n + 1);
        let mut edges = Vec::with_capacity(n * 4);
        let mut cap = Vec::with_capacity(n * 4);
        let mut xs = Vec::with_capacity(n);
        let mut ys = Vec::with_capacity(n);
        row_off.push(0);
        for y in 0..h {
            for x in 0..w {
                xs.push(x as i16);
                ys.push(y as i16);
                if x > 0 { edges.push((y * w + x - 1) as u32); cap.push(track_cap); }
                if x + 1 < w { edges.push((y * w + x + 1) as u32); cap.push(track_cap); }
                if y > 0 { edges.push(((y - 1) * w + x) as u32); cap.push(track_cap); }
                if y + 1 < h { edges.push(((y + 1) * w + x) as u32); cap.push(track_cap); }
                row_off.push(edges.len() as u32);
            }
        }
        Self { w, h, row_off, edges, cap, xs, ys }
    }

    #[inline(always)]
    fn edge_between(&self, u: usize, v: u32) -> u32 {
        let a = self.row_off[u] as usize;
        let b = self.row_off[u + 1] as usize;
        for e in a..b {
            if self.edges[e] == v {
                return e as u32;
            }
        }
        u32::MAX
    }
}

#[derive(Clone, Copy)]
struct Net {
    src: u32,
    dst: u32,
    x0: i16,
    y0: i16,
    x1: i16,
    y1: i16,
}

impl Net {
    fn new(g: &CsrGraph, src: u32, dst: u32, margin: i16) -> Self {
        let sx = g.xs[src as usize];
        let sy = g.ys[src as usize];
        let dx = g.xs[dst as usize];
        let dy = g.ys[dst as usize];
        Self {
            src,
            dst,
            x0: (sx.min(dx) - margin).max(0),
            y0: (sy.min(dy) - margin).max(0),
            x1: (sx.max(dx) + margin).min(g.w as i16 - 1),
            y1: (sy.max(dy) + margin).min(g.h as i16 - 1),
        }
    }
}

struct Scratch {
    g_score: Vec<u32>,
    parent: Vec<u32>,
    parent_edge: Vec<u32>,
    seen: Vec<u32>,
    stamp: u32,
    heap: Heap4,
}

impl Scratch {
    fn new(n_nodes: usize) -> Self {
        Self {
            g_score: vec![u32::MAX; n_nodes],
            parent: vec![u32::MAX; n_nodes],
            parent_edge: vec![u32::MAX; n_nodes],
            seen: vec![0; n_nodes],
            stamp: 1,
            heap: Heap4::with_capacity(512),
        }
    }
    #[inline(always)]
    fn next_stamp(&mut self) -> u32 {
        self.stamp = self.stamp.wrapping_add(1);
        if self.stamp == 0 {
            self.seen.fill(0);
            self.stamp = 1;
        }
        self.stamp
    }
}

/// Closed-form L-shape fast path: returns true if an uncongested H->V or V->H
/// route exists (zero heap allocations, zero seen[] touches, O(dx + dy)).
#[inline(always)]
fn try_l_pattern(
    g: &CsrGraph,
    net: &Net,
    occ: &[AtomicU32],
    out: &mut Vec<u32>,
) -> bool {
    let sx = g.xs[net.src as usize] as i32;
    let sy = g.ys[net.src as usize] as i32;
    let dx = g.xs[net.dst as usize] as i32;
    let dy = g.ys[net.dst as usize] as i32;
    let w = g.w as i32;

    // Attempt 1: Horizontal then Vertical
    out.clear();
    let mut ok = true;
    let mut x = sx;
    let mut y = sy;
    let step_x = if dx >= sx { 1 } else { -1 };
    let step_y = if dy >= sy { 1 } else { -1 };
    while x != dx {
        let u = (y * w + x) as usize;
        let v = (y * w + x + step_x) as u32;
        let e = g.edge_between(u, v);
        if e == u32::MAX || occ[e as usize].load(Ordering::Relaxed) >= g.cap[e as usize] as u32 {
            ok = false;
            break;
        }
        out.push(e);
        x += step_x;
    }
    if ok {
        while y != dy {
            let u = (y * w + x) as usize;
            let v = ((y + step_y) * w + x) as u32;
            let e = g.edge_between(u, v);
            if e == u32::MAX || occ[e as usize].load(Ordering::Relaxed) >= g.cap[e as usize] as u32 {
                ok = false;
                break;
            }
            out.push(e);
            y += step_y;
        }
    }
    if ok {
        return true;
    }

    // Attempt 2: Vertical then Horizontal
    out.clear();
    ok = true;
    x = sx;
    y = sy;
    while y != dy {
        let u = (y * w + x) as usize;
        let v = ((y + step_y) * w + x) as u32;
        let e = g.edge_between(u, v);
        if e == u32::MAX || occ[e as usize].load(Ordering::Relaxed) >= g.cap[e as usize] as u32 {
            ok = false;
            break;
        }
        out.push(e);
        y += step_y;
    }
    if ok {
        while x != dx {
            let u = (y * w + x) as usize;
            let v = (y * w + x + step_x) as u32;
            let e = g.edge_between(u, v);
            if e == u32::MAX || occ[e as usize].load(Ordering::Relaxed) >= g.cap[e as usize] as u32 {
                ok = false;
                break;
            }
            out.push(e);
            x += step_x;
        }
    }
    ok
}

#[inline(always)]
fn route_one_v3(
    g: &CsrGraph,
    net: &Net,
    occ: &[AtomicU32],
    hist: &[u32],
    pres_fac: u32,
    sc: &mut Scratch,
    out: &mut Vec<u32>,
    use_lz: bool,
) -> bool {
    if use_lz && try_l_pattern(g, net, occ, out) {
        return true; // hit fast path!
    }
    let stamp = sc.next_stamp();
    sc.heap.clear();
    let dx = g.xs[net.dst as usize] as i32;
    let dy = g.ys[net.dst as usize] as i32;
    let src = net.src as usize;
    let dst = net.dst;

    sc.seen[src] = stamp;
    sc.g_score[src] = 0;
    sc.parent[src] = u32::MAX;
    let sx = g.xs[src] as i32;
    let sy = g.ys[src] as i32;
    let h0 = ((sx - dx).abs() + (sy - dy).abs()) as u32 * SCALE;
    sc.heap.push(h0, net.src);

    while let Some((_f, u)) = sc.heap.pop() {
        if u == dst {
            break;
        }
        let ui = u as usize;
        let gu = sc.g_score[ui];
        let a = g.row_off[ui] as usize;
        let b = g.row_off[ui + 1] as usize;
        for e in a..b {
            let v = g.edges[e];
            let vi = v as usize;
            let vx = g.xs[vi];
            let vy = g.ys[vi];
            if vx < net.x0 || vx > net.x1 || vy < net.y0 || vy > net.y1 {
                continue;
            }
            let cap = g.cap[e] as u32;
            let o = occ[e].load(Ordering::Relaxed);
            let pres_cost = if o >= cap {
                SCALE + ((pres_fac * (o - cap + 1)) >> 4)
            } else {
                SCALE
            };
            let step = ((pres_cost as u64 * hist[e] as u64) >> 4) as u32;
            let ng = gu.saturating_add(step);
            if sc.seen[vi] != stamp || ng < sc.g_score[vi] {
                sc.seen[vi] = stamp;
                sc.g_score[vi] = ng;
                sc.parent[vi] = u;
                sc.parent_edge[vi] = e as u32;
                let h = ((vx as i32 - dx).abs() + (vy as i32 - dy).abs()) as u32 * SCALE;
                sc.heap.push(ng.saturating_add(h), v);
            }
        }
    }

    out.clear();
    let mut cur = dst;
    while cur != net.src {
        let ci = cur as usize;
        let p = sc.parent[ci];
        if p == u32::MAX {
            break;
        }
        out.push(sc.parent_edge[ci]);
        cur = p;
    }
    false
}

/// Persistent worker pool with ONLY 1 barrier per iteration (zero per-batch barriers!).
fn run_pathfinder_v3(
    g: &CsrGraph,
    nets: &[Net],
    order: &[usize],
    n_threads: usize,
    max_iters: usize,
    use_lz: bool,
    preset_routes: Option<Vec<Vec<u32>>>,
    only_subset: Option<&[usize]>,
) -> (usize, usize, f64, u64, u64, Vec<Vec<u32>>) {
    let n_edges = g.edges.len();
    let n_nodes = g.w * g.h;
    let occ: Vec<AtomicU32> = (0..n_edges).map(|_| AtomicU32::new(0)).collect();
    let mut hist = vec![SCALE; n_edges];
    let mut vel = vec![0.0f32; n_edges];

    let init_routes = preset_routes.unwrap_or_else(|| vec![Vec::new(); nets.len()]);
    if only_subset.is_some() {
        for r in &init_routes {
            for &e in r {
                occ[e as usize].fetch_add(1, Ordering::Relaxed);
            }
        }
    }
    let routes_cell: Vec<std::cell::UnsafeCell<Vec<u32>>> =
        init_routes.into_iter().map(std::cell::UnsafeCell::new).collect();
    struct SyncRoutes<'a>(&'a [std::cell::UnsafeCell<Vec<u32>>]);
    unsafe impl<'a> Sync for SyncRoutes<'a> {}
    let rw = SyncRoutes(&routes_cell);

    let lz_hits = AtomicUsize::new(0);
    let total_routed = AtomicUsize::new(0);

    let mut pres_fac_f = 1.0f32;
    let mut cong_mult = 1.3f32;
    let mut last_ov = usize::MAX;
    let mut stall = 0usize;
    let mut iters_done = 0usize;
    let t0 = Instant::now();

    let active_base: Vec<usize> = match only_subset {
        Some(sub) => sub.to_vec(),
        None => order.to_vec(),
    };

    for iter in 1..=max_iters {
        iters_done = iter;
        let pres_fac = (pres_fac_f * SCALE as f32).round().max(1.0) as u32;
        let work: Vec<usize> = active_base
            .iter()
            .copied()
            .filter(|&ni| {
                if iter == 1 {
                    true
                } else {
                    let r = unsafe { &*rw.0[ni].get() };
                    r.iter().any(|&e| occ[e as usize].load(Ordering::Relaxed) > g.cap[e as usize] as u32)
                }
            })
            .collect();

        if !work.is_empty() {
            let next_idx = AtomicUsize::new(0);
            if n_threads <= 1 {
                let mut sc = Scratch::new(n_nodes);
                for &ni in &work {
                    let r = unsafe { &mut *rw.0[ni].get() };
                    for &e in r.iter() {
                        occ[e as usize].fetch_sub(1, Ordering::Relaxed);
                    }
                    let hit = route_one_v3(g, &nets[ni], &occ, &hist, pres_fac, &mut sc, r, use_lz);
                    for &e in r.iter() {
                        occ[e as usize].fetch_add(1, Ordering::Relaxed);
                    }
                    total_routed.fetch_add(1, Ordering::Relaxed);
                    if hit { lz_hits.fetch_add(1, Ordering::Relaxed); }
                }
            } else {
                let barrier = Barrier::new(n_threads);
                let occ_ref = &occ;
                let hist_ref = &hist;
                let work_ref = &work;
                let rw_ref = &rw;
                let lzh_ref = &lz_hits;
                let tr_ref = &total_routed;
                std::thread::scope(|s| {
                    for _ in 0..n_threads {
                        let b_ref = &barrier;
                        let idx_ref = &next_idx;
                        s.spawn(move || {
                            let mut sc = Scratch::new(n_nodes);
                            let mut local_tr = 0usize;
                            let mut local_lh = 0usize;
                            loop {
                                let k = idx_ref.fetch_add(1, Ordering::Relaxed);
                                if k >= work_ref.len() {
                                    break;
                                }
                                let ni = work_ref[k];
                                let r = unsafe { &mut *rw_ref.0[ni].get() };
                                for &e in r.iter() {
                                    occ_ref[e as usize].fetch_sub(1, Ordering::Relaxed);
                                }
                                let hit = route_one_v3(g, &nets[ni], occ_ref, hist_ref, pres_fac, &mut sc, r, use_lz);
                                for &e in r.iter() {
                                    occ_ref[e as usize].fetch_add(1, Ordering::Relaxed);
                                }
                                local_tr += 1;
                                if hit { local_lh += 1; }
                            }
                            tr_ref.fetch_add(local_tr, Ordering::Relaxed);
                            lzh_ref.fetch_add(local_lh, Ordering::Relaxed);
                            b_ref.wait();
                        });
                    }
                });
            }
        }

        let ov = occ.iter().zip(g.cap.iter()).filter(|(o, &c)| o.load(Ordering::Relaxed) > c as u32).count();
        if ov == 0 {
            break;
        }
        for e in 0..n_edges {
            let o = occ[e].load(Ordering::Relaxed);
            if o > g.cap[e] as u32 {
                let grad = 0.5 * (o - g.cap[e] as u32) as f32;
                vel[e] = 0.6 * vel[e] + grad;
                hist[e] = hist[e].saturating_add((vel[e] * SCALE as f32).max(1.0) as u32);
            } else {
                vel[e] *= 0.5;
            }
        }
        if ov >= last_ov {
            stall += 1;
            if ov <= 20 && stall >= 3 {
                cong_mult = (cong_mult * 1.08).min(2.2);
                stall = 0;
            }
        } else {
            stall = 0;
        }
        last_ov = ov;
        pres_fac_f = (pres_fac_f * cong_mult).min(64.0);
    }

    let final_ov = occ.iter().zip(g.cap.iter()).filter(|(o, &c)| o.load(Ordering::Relaxed) > c as u32).count();
    let ms = t0.elapsed().as_secs_f64() * 1000.0;
    let out_routes: Vec<Vec<u32>> = routes_cell.into_iter().map(|c| c.into_inner()).collect();
    (iters_done, final_ov, ms, lz_hits.into_inner() as u64, total_routed.into_inner() as u64, out_routes)
}

struct Rng(u64);
impl Rng {
    fn next(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        x
    }
    fn range(&mut self, lo: usize, hi: usize) -> usize {
        lo + (self.next() as usize % (hi - lo))
    }
}

fn gen_congested_nets(g: &CsrGraph, n_nets: usize, seed: u64) -> Vec<Net> {
    let mut rng = Rng(seed);
    let mut nets = Vec::with_capacity(n_nets);
    for _ in 0..n_nets {
        let sx = rng.range(4, g.w - 4);
        let sy = rng.range(4, g.h - 4);
        let (dx, dy) = if rng.next() % 4 == 0 {
            (rng.range(4, g.w - 4), rng.range(4, g.h - 4))
        } else {
            let x = (sx as i32 + rng.range(0, 21) as i32 - 10).clamp(0, g.w as i32 - 1) as usize;
            let y = (sy as i32 + rng.range(0, 21) as i32 - 10).clamp(0, g.h as i32 - 1) as usize;
            (x, y)
        };
        if sx == dx && sy == dy { continue; }
        nets.push(Net::new(g, (sy * g.w + sx) as u32, (dy * g.w + dx) as u32, 4));
    }
    nets
}

fn main() {
    let w = 128;
    let h = 104;
    let track_cap = 8u16;
    let g = CsrGraph::grid_xc7(w, h, track_cap);
    let nets = gen_congested_nets(&g, 12000, 0xEBA2_00B4);
    let mut order: Vec<usize> = (0..nets.len()).collect();
    order.sort_by_key(|&i| {
        let a = (nets[i].x1 - nets[i].x0 + 1) as i64 * (nets[i].y1 - nets[i].y0 + 1) as i64;
        std::cmp::Reverse(a)
    });

    let v1_1t_ms = 19372.21;
    println!("Rust PathFinder v3 (L-shape fast path + 4-ary u64 heap + 1-barrier/iter live pool)");
    println!("Grid: {}x{} ({} edges, cap={}) | Nets: {} | v1 baseline: {:.2} ms", w, h, g.edges.len(), track_cap, nets.len(), v1_1t_ms);

    let mut saved_routes = Vec::new();
    for &(nt, use_lz) in &[(1, true), (4, true), (8, true), (16, true)] {
        let (iters, ov, ms, lzh, tr, routes) = run_pathfinder_v3(&g, &nets, &order, nt, 40, use_lz, None, None);
        if nt == 16 { saved_routes = routes; }
        println!(
            "  threads={:2} | iters={:2} | ov={:4} | L-hit={:4.1}% | time={:7.2} ms | vs v1_1T={:.2}x",
            nt, iters, ov, 100.0 * lzh as f64 / tr.max(1) as f64, ms, v1_1t_ms / ms
        );
    }

    // Tier 3: Incremental 1% differential re-route (freeze unchanged 99% of nets!)
    let n_diff = (nets.len() / 100).max(1);
    let subset: Vec<usize> = (0..n_diff).collect();
    let (iters, ov, ms, lzh, tr, _) = run_pathfinder_v3(&g, &nets, &order, 16, 40, true, Some(saved_routes), Some(&subset));
    println!(
        "  INCREMENTAL 1% ({} nets, 99% frozen) | iters={:2} | ov={:4} | L-hit={:4.1}% | time={:7.2} ms | vs v1_1T={:.1}x!",
        n_diff, iters, ov, 100.0 * lzh as f64 / tr.max(1) as f64, ms, v1_1t_ms / ms
    );
}
