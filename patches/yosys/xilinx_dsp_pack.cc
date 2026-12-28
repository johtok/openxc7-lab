/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab unified upstream-candidate pass: xilinx_dsp_pack
 *
 *  Combines an analytical DSP48E1 (25x18 signed mul, 48-bit P) lane-packing
 *  planner with fanout-safe shared-operand factoring:
 *    1. Shared-operand pre-adder factoring (-factor):
 *         (a0 * b) + (a1 * b)  -->  (a0 + a1) * b
 *    2. Analytical narrow-MAC packing in P <= P + M mode (-max-accum <n>):
 *         - Unsigned x Unsigned (UINT2/UINT3/UINT4):
 *             3-lane k=10 (A[24]==0): UINT2xUINT2 (T<=113), UINT3xUINT3 (T<=20)
 *             2-lane k=17 (A[24]==0): UINT4xUINT4 (T<=582)
 *           Zero-correction readout: lane_i = P[i*k +: k]
 *         - Unsigned x Signed (ReLU activation x signed weight, UINT2xINT2 / UINT4xINT4):
 *             3-lane k=10: UINT2xINT2 (T<=85)
 *             2-lane k=17: UINT4xINT4 (T<=546)
 *           Exact 1-bit borrow-corrected readout:
 *             lane_0 = P[k-1:0], lane_i = P[i*k +: k] + P[i*k - 1]
 *
 *  All packing rules formally proven UNSAT via Z3 bit-vector SMT
 *  (tests/smt_verify_passes.py & tests/smt_verify_unified_pack.py).
 *
 *  Build:
 *      yosys-config --build xilinx_dsp_pack.so xilinx_dsp_pack.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"
#include <algorithm>

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct PackPlan {
	int lanes = 0;      // 2 or 3
	int k = 0;          // lane spacing in bits (10 or 17)
	int w_a = 0;        // unsigned activation width
	int w_b = 0;        // weight width
	bool b_signed = false;
	int max_accum = 0;  // exact overflow-free accumulation limit per lane
};

static PackPlan plan_dsp48e1(int w_a, int w_b, bool b_signed, int req_accum, bool allow_ternary, int max_c4_per_dsp)
{
	PackPlan best;
	if (w_a < 1 || w_a > 6 || w_b < 1 || w_b > 6)
		return best;

	// Use Z3-synthesized optimal (lanes, k) layouts (optimizer/synthesize_dsp_layout.py):
	//   - Signed 25-bit A port with unsigned lanes: (lanes - 1) * k + w_a <= 24
	//   - 48-bit P accumulator register:            lanes * k <= 48
	// Unlocks: 5x UINT1 (k=5, 400 MAC/cyc), 4x UINT3x1 (k=7, 320 MAC/cyc),
	//          3x UINT2 (k=11, T<=227!), 2x UINT4 (k=20, T<=4660!), 2x UINT6 (k=18, T<=66).
	if (b_signed) {
		struct Candidate { int lanes; int k; };
		const Candidate cands[] = { {3, 10}, {2, 17} };
		for (auto &c : cands) {
			if (w_a > 4 || w_b < 2 || w_b > 4)
				continue;
			if ((c.lanes - 1) * c.k + w_a > 24 || c.lanes * c.k > 48)
				continue;
			int est_c4 = (c.lanes - 1) * ((c.k + 3) / 4);
			if (max_c4_per_dsp >= 0 && est_c4 > max_c4_per_dsp * (c.lanes - 1))
				continue;
			long long max_b = (allow_ternary && w_b == 2) ? 1LL : (1LL << (w_b - 1));
			long long max_abs_prod = ((1LL << w_a) - 1) * max_b;
			long long half_range = (1LL << (c.k - 1)) - 2;
			if (max_abs_prod <= 0)
				continue;
			int t_max = static_cast<int>(half_range / max_abs_prod);
			if (t_max >= req_accum) {
				best.lanes = c.lanes; best.k = c.k;
				best.w_a = w_a; best.w_b = w_b;
				best.b_signed = true; best.max_accum = t_max;
				return best;
			}
		}
		return best;
	}

	// Unsigned x Unsigned: dynamically choose maximum legal lanes (5 down to 2) and k!
	long long max_prod = ((1LL << w_a) - 1) * ((1LL << w_b) - 1);
	if (max_prod <= 0)
		return best;
	for (int lanes = 5; lanes >= 2; lanes--) {
		int k_max = std::min((24 - w_a) / (lanes - 1), 48 / lanes);
		if (k_max < w_a + w_b)
			continue;
		int t_max = static_cast<int>(((1LL << k_max) - 1) / max_prod);
		if (t_max >= req_accum) {
			best.lanes = lanes; best.k = k_max;
			best.w_a = w_a; best.w_b = w_b;
			best.b_signed = false; best.max_accum = t_max;
			return best;
		}
	}
	return best;
}

struct MacCand {
	RTLIL::Cell *mul = nullptr;
	RTLIL::Cell *add = nullptr;
	RTLIL::Cell *dff = nullptr;
	RTLIL::SigSpec a;
	RTLIL::SigSpec b;
	bool a_signed = false;
	bool b_signed = false;
	RTLIL::SigSpec acc_q;
	RTLIL::SigBit clk, rst, en;
	bool has_rst = false, has_en = false;
};

static bool matches_ext(const RTLIL::SigSpec &sig, const RTLIL::SigSpec &base, bool is_signed)
{
	if (sig == base)
		return true;
	if (sig.size() <= base.size() || base.empty())
		return false;
	if (sig.extract(0, base.size()) != base)
		return false;
	RTLIL::SigBit pad = is_signed ? base[base.size() - 1] : RTLIL::SigBit(RTLIL::State::S0);
	for (int i = base.size(); i < sig.size(); i++) {
		if (sig[i] != pad)
			return false;
	}
	return true;
}

static void unwrap_signed_zero_msb(RTLIL::SigSpec &sig, bool &is_signed)
{
	if (is_signed && sig.size() >= 2 && sig[sig.size() - 1] == RTLIL::State::S0) {
		is_signed = false;
		while (sig.size() >= 2 && sig[sig.size() - 1] == RTLIL::State::S0)
			sig = sig.extract(0, sig.size() - 1);
	}
	while (is_signed && sig.size() >= 2 && sig[sig.size() - 1] == sig[sig.size() - 2]) {
		sig = sig.extract(0, sig.size() - 1);
	}
}

static bool is_narrow_mul(RTLIL::Cell *cell, const SigMap &sigmap)
{
	if (cell->type != ID($mul))
		return false;
	RTLIL::SigSpec a = sigmap(cell->getPort(ID::A));
	RTLIL::SigSpec b = sigmap(cell->getPort(ID::B));
	bool sa = cell->getParam(ID::A_SIGNED).as_bool();
	bool sb = cell->getParam(ID::B_SIGNED).as_bool();
	unwrap_signed_zero_msb(a, sa);
	unwrap_signed_zero_msb(b, sb);
	int wa = a.size();
	int wb = b.size();
	if (wa < 1 || wa > 6 || wb < 1 || wb > 6)
		return false;
	if (sa && sb)
		return false;
	return true;
}

struct XilinxDspPackPass : public Pass {
	XilinxDspPackPass() : Pass("xilinx_dsp_pack", "unified analytical DSP48E1 narrow-MAC packing and shared-operand factoring") {}

	void help() override
	{
		log("\n    xilinx_dsp_pack [-max-accum <n>] [-factor] [-no-pack] [selection]\n\n");
		log("Analytically packs groups of 2x or 3x narrow MACs sharing an operand\n");
		log("into a single Xilinx DSP48E1 (P <= P + M). Supports:\n");
		log("  - Unsigned x Unsigned (UINT2/UINT3/UINT4): zero-correction readout\n");
		log("  - Unsigned x Signed   (ReLU x INT2/INT4):  exact 1-bit borrow correction\n");
		log("  - Optional -factor:   (a0*b)+(a1*b) -> (a0+a1)*b (fanout-safe)\n\n");
	}

	int run_factor_pass(RTLIL::Design *design)
	{
		int total = 0;
		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);
			dict<RTLIL::SigBit, pool<RTLIL::Cell *>> bit_readers;
			pool<RTLIL::SigBit> output_bits;
			for (auto w : module->wires())
				if (w->port_output)
					for (auto b : sigmap(w))
						output_bits.insert(b);
			for (auto c : module->cells())
				for (auto &conn : c->connections())
					if (c->input(conn.first))
						for (auto b : sigmap(conn.second))
							bit_readers[b].insert(c);

			auto exclusive = [&](const RTLIL::SigSpec &sig, RTLIL::Cell *allowed) {
				for (auto b : sig) {
					if (output_bits.count(b))
						return false;
					auto it = bit_readers.find(b);
					if (it == bit_readers.end())
						continue;
					for (auto r : it->second)
						if (r != allowed)
							return false;
				}
				return true;
			};

			dict<RTLIL::SigSpec, RTLIL::Cell *> mul_by_y;
			for (auto c : module->selected_cells()) {
				if (c->type != ID($mul))
					continue;
				int wa = c->getParam(ID::A_WIDTH).as_int();
				int wb = c->getParam(ID::B_WIDTH).as_int();
				bool sa = c->getParam(ID::A_SIGNED).as_bool();
				bool sb = c->getParam(ID::B_SIGNED).as_bool();
				if (sa != sb || wa > 12 || wb > 12)
					continue;
				mul_by_y[sigmap(c->getPort(ID::Y))] = c;
			}

			pool<RTLIL::Cell *> used;
			std::vector<RTLIL::Cell *> to_remove;
			int mod_factored = 0;
			for (auto add_c : module->selected_cells()) {
				if (add_c->type != ID($add))
					continue;
				RTLIL::SigSpec aa = sigmap(add_c->getPort(ID::A));
				RTLIL::SigSpec ab = sigmap(add_c->getPort(ID::B));
				RTLIL::Cell *m0 = nullptr, *m1 = nullptr;
				for (auto &kv : mul_by_y) {
					if (!m0 && matches_ext(aa, kv.first, kv.second->getParam(ID::A_SIGNED).as_bool()))
						m0 = kv.second;
					if (!m1 && matches_ext(ab, kv.first, kv.second->getParam(ID::A_SIGNED).as_bool()))
						m1 = kv.second;
				}
				if (!m0 || !m1 || m0 == m1 || used.count(m0) || used.count(m1))
					continue;
				if (!exclusive(sigmap(m0->getPort(ID::Y)), add_c) || !exclusive(sigmap(m1->getPort(ID::Y)), add_c))
					continue;

				bool is_signed = m0->getParam(ID::A_SIGNED).as_bool();
				if (m1->getParam(ID::A_SIGNED).as_bool() != is_signed)
					continue;

				RTLIL::SigSpec a0 = sigmap(m0->getPort(ID::A)), b0 = sigmap(m0->getPort(ID::B));
				RTLIL::SigSpec a1 = sigmap(m1->getPort(ID::A)), b1 = sigmap(m1->getPort(ID::B));
				RTLIL::SigSpec x0, x1, shared;
				if (b0 == b1)      { x0 = a0; x1 = a1; shared = b0; }
				else if (a0 == a1) { x0 = b0; x1 = b1; shared = a0; }
				else if (b0 == a1) { x0 = a0; x1 = b1; shared = b0; }
				else if (a0 == b1) { x0 = b0; x1 = a1; shared = a0; }
				else continue;

				if (x0.size() != x1.size())
					continue;
				int w_sum = x0.size() + 1;
				int w_y = add_c->getParam(ID::Y_WIDTH).as_int();
				RTLIL::Wire *sum_w = module->addWire(NEW_ID, w_sum);
				RTLIL::Wire *mul_w = module->addWire(NEW_ID, w_y);

				RTLIL::Cell *padd = module->addCell(NEW_ID, ID($add));
				padd->setParam(ID::A_SIGNED, is_signed);
				padd->setParam(ID::B_SIGNED, is_signed);
				padd->setParam(ID::A_WIDTH, x0.size());
				padd->setParam(ID::B_WIDTH, x1.size());
				padd->setParam(ID::Y_WIDTH, w_sum);
				padd->setPort(ID::A, x0);
				padd->setPort(ID::B, x1);
				padd->setPort(ID::Y, sum_w);

				RTLIL::Cell *fmul = module->addCell(NEW_ID, ID($mul));
				fmul->setParam(ID::A_SIGNED, is_signed);
				fmul->setParam(ID::B_SIGNED, is_signed);
				fmul->setParam(ID::A_WIDTH, w_sum);
				fmul->setParam(ID::B_WIDTH, shared.size());
				fmul->setParam(ID::Y_WIDTH, w_y);
				fmul->setPort(ID::A, sum_w);
				fmul->setPort(ID::B, shared);
				fmul->setPort(ID::Y, mul_w);

				module->connect(add_c->getPort(ID::Y), mul_w);
				used.insert(m0); used.insert(m1);
				to_remove.push_back(m0);
				to_remove.push_back(m1);
				to_remove.push_back(add_c);
				mod_factored++;
			}
			for (auto *c : to_remove)
				module->remove(c);
			if (mod_factored > 0) {
				log("  %s: factored %d shared-operand $mul pair(s).\n", log_id(module), mod_factored);
				total += mod_factored;
			}
		}
		log("Total shared-operand $mul pairs factored: %d.\n", total);
		return total;
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		int req_accum = 85;
		int max_c4_per_dsp = -1; // -1 = unlimited (min-DSP), 0 = zero-CARRY4-overhead only
		bool allow_ternary = false;
		bool offset_bcast = false;
		bool do_factor = false;
		bool do_pack = true;
		size_t argidx;
		for (argidx = 1; argidx < args.size(); argidx++) {
			if (args[argidx] == "-max-accum" && argidx + 1 < args.size()) {
				req_accum = std::stoi(args[++argidx]);
				continue;
			}
			if (args[argidx] == "-max-carry4-per-dsp" && argidx + 1 < args.size()) {
				max_c4_per_dsp = std::stoi(args[++argidx]);
				continue;
			}
			if (args[argidx] == "-ternary") {
				allow_ternary = true;
				continue;
			}
			if (args[argidx] == "-offset-bcast") {
				offset_bcast = true;
				continue;
			}
			if (args[argidx] == "-factor") {
				do_factor = true;
				continue;
			}
			if (args[argidx] == "-no-pack") {
				do_pack = false;
				continue;
			}
			break;
		}
		extra_args(args, argidx, design);
		if (req_accum <= 0)
			log_error("xilinx_dsp_pack: -max-accum must be positive.\n");

		log_header(design, "Executing XILINX_DSP_PACK pass (req_accum=%d, max_c4_per_dsp=%d, ternary=%d, offset_bcast=%d, factor=%d, pack=%d).\n",
		           req_accum, max_c4_per_dsp, allow_ternary ? 1 : 0, offset_bcast ? 1 : 0, do_factor ? 1 : 0, do_pack ? 1 : 0);

		if (do_factor)
			run_factor_pass(design);

		if (!do_pack)
			return;

		int total_groups = 0;
		int total_macs = 0;
		int total_est_c4 = 0;

		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);
			dict<RTLIL::SigBit, pool<RTLIL::Cell *>> bit_readers;
			pool<RTLIL::SigBit> output_bits;
			for (auto w : module->wires())
				if (w->port_output)
					for (auto b : sigmap(w))
						output_bits.insert(b);
			for (auto c : module->cells())
				for (auto &conn : c->connections())
					if (c->input(conn.first))
						for (auto b : sigmap(conn.second))
							bit_readers[b].insert(c);

			auto exclusive = [&](const RTLIL::SigSpec &sig, RTLIL::Cell *allowed) {
				for (auto b : sig) {
					if (output_bits.count(b))
						return false;
					auto it = bit_readers.find(b);
					if (it == bit_readers.end())
						continue;
					for (auto r : it->second)
						if (r != allowed)
							return false;
				}
				return true;
			};

			dict<RTLIL::SigSpec, RTLIL::Cell *> mul_by_y;
			for (auto c : module->selected_cells())
				if (is_narrow_mul(c, sigmap))
					mul_by_y[sigmap(c->getPort(ID::Y))] = c;

			std::vector<MacCand> cands;
			for (auto dff : module->selected_cells()) {
				if (dff->type != ID($sdffe) && dff->type != ID($sdff) && dff->type != ID($dffe) && dff->type != ID($dff))
					continue;
				RTLIL::SigSpec d_sig = sigmap(dff->getPort(ID::D));
				RTLIL::SigSpec q_sig = sigmap(dff->getPort(ID::Q));
				if (q_sig.size() < 5)
					continue;

				RTLIL::Cell *add_c = nullptr;
				for (auto c : module->selected_cells())
					if (c->type == ID($add) && sigmap(c->getPort(ID::Y)) == d_sig) {
						add_c = c;
						break;
					}
				if (!add_c)
					continue;

				bool add_signed = add_c->getParam(ID::A_SIGNED).as_bool() || add_c->getParam(ID::B_SIGNED).as_bool();
				RTLIL::SigSpec aa = sigmap(add_c->getPort(ID::A));
				RTLIL::SigSpec ab = sigmap(add_c->getPort(ID::B));
				RTLIL::SigSpec other;
				if (matches_ext(aa, q_sig, add_signed)) other = ab;
				else if (matches_ext(ab, q_sig, add_signed)) other = aa;
				else continue;

				RTLIL::Cell *mul_c = nullptr;
				for (auto &kv : mul_by_y) {
					bool ms = kv.second->getParam(ID::A_SIGNED).as_bool() || kv.second->getParam(ID::B_SIGNED).as_bool();
					if (matches_ext(other, kv.first, ms)) {
						mul_c = kv.second;
						break;
					}
				}
				if (!mul_c || !exclusive(sigmap(mul_c->getPort(ID::Y)), add_c) || !exclusive(d_sig, dff))
					continue;

				MacCand mc;
				mc.mul = mul_c; mc.add = add_c; mc.dff = dff;
				mc.a = sigmap(mul_c->getPort(ID::A));
				mc.b = sigmap(mul_c->getPort(ID::B));
				mc.a_signed = mul_c->getParam(ID::A_SIGNED).as_bool();
				mc.b_signed = mul_c->getParam(ID::B_SIGNED).as_bool();
				unwrap_signed_zero_msb(mc.a, mc.a_signed);
				unwrap_signed_zero_msb(mc.b, mc.b_signed);
				mc.acc_q = q_sig;
				mc.clk = sigmap(dff->getPort(ID::CLK))[0];
				if (dff->hasPort(ID::SRST)) { mc.has_rst = true; mc.rst = sigmap(dff->getPort(ID::SRST))[0]; }
				if (dff->hasPort(ID::EN))   { mc.has_en  = true; mc.en  = sigmap(dff->getPort(ID::EN))[0]; }
				cands.push_back(mc);
			}

			// Bucket candidates by (shared operand, shared_signed, clk, rst, en)
			// Key holds (shared_sig, shared_signed, ctrl_tuple) -> vector of (cand_idx, lane_sig, lane_signed)
			using CtrlKey = std::tuple<RTLIL::SigBit, bool, RTLIL::SigBit, bool, RTLIL::SigBit>;
			using BucketKey = std::tuple<RTLIL::SigSpec, bool, CtrlKey>;
			dict<BucketKey, std::vector<std::pair<size_t, RTLIL::SigSpec>>> buckets;
			for (size_t i = 0; i < cands.size(); i++) {
				auto &c = cands[i];
				CtrlKey ctrl = std::make_tuple(c.clk, c.has_rst, c.rst, c.has_en, c.en);
				// Only unsigned operands may be placed in the packed A lanes.
				if (!c.a_signed && !c.b.is_fully_const())
					buckets[std::make_tuple(c.b, c.b_signed, ctrl)].push_back({i, c.a});
				if (c.a != c.b && !c.b_signed && !c.a.is_fully_const())
					buckets[std::make_tuple(c.a, c.a_signed, ctrl)].push_back({i, c.b});
			}

			pool<size_t> used;
			int mod_groups = 0;
			int mod_macs = 0;

			for (auto &kv : buckets) {
				RTLIL::SigSpec b_sig = std::get<0>(kv.first);
				bool b_signed = std::get<1>(kv.first);

				std::vector<std::pair<size_t, RTLIL::SigSpec>> avail;
				int max_wa = 0;
				for (auto &item : kv.second) {
					if (!used.count(item.first)) {
						avail.push_back(item);
						max_wa = std::max(max_wa, item.second.size());
					}
				}
				if (avail.size() < 2)
					continue;

				PackPlan plan = plan_dsp48e1(max_wa, b_sig.size(), b_signed, req_accum, allow_ternary, max_c4_per_dsp);
				if (plan.lanes < 2)
					continue;
				// Ensure consumer accumulator widths are wide enough for plan.k (otherwise fall back to smaller k)
				int min_avail_q = 1000;
				for (auto &it : avail)
					min_avail_q = std::min(min_avail_q, cands[it.first].acc_q.size());
				if (min_avail_q < plan.k && !b_signed && plan.k > 10 && min_avail_q >= 10) {
					plan.k = min_avail_q;
				}

				while (static_cast<int>(avail.size()) >= plan.lanes) {
					std::vector<std::pair<size_t, RTLIL::SigSpec>> grp;
					bool conflict = false;
					int min_q = 1000;
					for (int l = 0; l < plan.lanes; l++) {
						auto item = avail.back();
						avail.pop_back();
						if (used.count(item.first)) { conflict = true; break; }
						min_q = std::min(min_q, cands[item.first].acc_q.size());
						grp.push_back(item);
					}
					if (conflict || static_cast<int>(grp.size()) != plan.lanes || min_q < plan.k)
						continue;

					// Build packed DSP48E1 A[29:0] and B[17:0]
					RTLIL::SigSpec dsp_a;
					for (int l = 0; l < plan.lanes; l++) {
						RTLIL::SigSpec xi = grp[l].second;
						xi.extend_u0(plan.k, false); // zero-padded lane spacing k
						dsp_a.append(xi);
					}
					dsp_a.extend_u0(30, false); // keep A[24]==0 for unsigned lanes!

					RTLIL::SigSpec dsp_b = b_sig;
					dsp_b.extend_u0(18, b_signed);

					auto &c0 = cands[grp[0].first];
					RTLIL::Wire *p_wire = module->addWire(NEW_ID, 48);
					RTLIL::SigBit en_bit = c0.has_en ? c0.en : RTLIL::State::S1;
					RTLIL::SigBit rst_bit = c0.has_rst ? c0.rst : RTLIL::State::S0;

					RTLIL::Cell *dsp = module->addCell(NEW_ID, ID(DSP48E1));
					dsp->setParam(ID(A_INPUT), RTLIL::Const("DIRECT"));
					dsp->setParam(ID(B_INPUT), RTLIL::Const("DIRECT"));
					dsp->setParam(ID(USE_DPORT), RTLIL::Const("FALSE"));
					dsp->setParam(ID(USE_MULT), RTLIL::Const("MULTIPLY"));
					dsp->setParam(ID(USE_SIMD), RTLIL::Const("ONE48"));
					dsp->setParam(ID(AREG), 0); dsp->setParam(ID(BREG), 0);
					dsp->setParam(ID(DREG), 0); dsp->setParam(ID(ADREG), 0);
					dsp->setParam(ID(MREG), 0); dsp->setParam(ID(PREG), 1);
					dsp->setParam(ID(ACASCREG), 0); dsp->setParam(ID(BCASCREG), 0);
					dsp->setParam(ID(ALUMODEREG), 0); dsp->setParam(ID(CARRYINREG), 0);
					dsp->setParam(ID(CARRYINSELREG), 0); dsp->setParam(ID(CREG), 0);
					dsp->setParam(ID(INMODEREG), 0); dsp->setParam(ID(OPMODEREG), 0);

					dsp->setPort(ID(CLK), c0.clk);
					dsp->setPort(ID(A), dsp_a);
					dsp->setPort(ID(B), dsp_b);
					dsp->setPort(ID(C), RTLIL::SigSpec(RTLIL::State::S0, 48));
					dsp->setPort(ID(D), RTLIL::SigSpec(RTLIL::State::S0, 25));
					dsp->setPort(ID(ACIN), RTLIL::SigSpec(RTLIL::State::S0, 30));
					dsp->setPort(ID(BCIN), RTLIL::SigSpec(RTLIL::State::S0, 18));
					dsp->setPort(ID(PCIN), RTLIL::SigSpec(RTLIL::State::S0, 48));
					dsp->setPort(ID(CARRYIN), RTLIL::State::S0);
					dsp->setPort(ID(CARRYCASCIN), RTLIL::State::S0);
					dsp->setPort(ID(MULTSIGNIN), RTLIL::State::S0);
					dsp->setPort(ID(CARRYINSEL), RTLIL::SigSpec(RTLIL::State::S0, 3));
					dsp->setPort(ID(ALUMODE), RTLIL::Const(0, 4));
					dsp->setPort(ID(INMODE), RTLIL::Const(0, 5));
					dsp->setPort(ID(OPMODE), RTLIL::Const(0x25, 7)); // P <= P + M
					dsp->setPort(ID(CEA1), RTLIL::State::S0); dsp->setPort(ID(CEA2), RTLIL::State::S0);
					dsp->setPort(ID(CEB1), RTLIL::State::S0); dsp->setPort(ID(CEB2), RTLIL::State::S0);
					dsp->setPort(ID(CED), RTLIL::State::S0); dsp->setPort(ID(CEAD), RTLIL::State::S0);
					dsp->setPort(ID(CEM), RTLIL::State::S0); dsp->setPort(ID(CEP), en_bit);
					dsp->setPort(ID(CEC), RTLIL::State::S0); dsp->setPort(ID(CEALUMODE), RTLIL::State::S0);
					dsp->setPort(ID(CECARRYIN), RTLIL::State::S0); dsp->setPort(ID(CECTRL), RTLIL::State::S0);
					dsp->setPort(ID(CEINMODE), RTLIL::State::S0);
					dsp->setPort(ID(RSTA), rst_bit); dsp->setPort(ID(RSTB), rst_bit);
					dsp->setPort(ID(RSTD), RTLIL::State::S0); dsp->setPort(ID(RSTM), rst_bit);
					dsp->setPort(ID(RSTP), rst_bit); dsp->setPort(ID(RSTC), rst_bit);
					dsp->setPort(ID(RSTALUMODE), rst_bit); dsp->setPort(ID(RSTALLCARRYIN), rst_bit);
					dsp->setPort(ID(RSTCTRL), rst_bit); dsp->setPort(ID(RSTINMODE), rst_bit);
					dsp->setPort(ID(P), RTLIL::SigSpec(p_wire));

					// Connect recovered outputs
					for (int l = 0; l < plan.lanes; l++) {
						auto &ci = cands[grp[l].first];
						RTLIL::SigSpec raw(p_wire, l * plan.k, plan.k);
						RTLIL::SigSpec out_sig;
						if (b_signed && l > 0) {
							// Exact 1-bit borrow correction: lane_i = P[l*k +: k] + P[l*k - 1]
							RTLIL::Wire *corr_w = module->addWire(NEW_ID, plan.k);
							RTLIL::Cell *cadd = module->addCell(NEW_ID, ID($add));
							cadd->setParam(ID::A_SIGNED, false);
							cadd->setParam(ID::B_SIGNED, false);
							cadd->setParam(ID::A_WIDTH, plan.k);
							cadd->setParam(ID::B_WIDTH, 1);
							cadd->setParam(ID::Y_WIDTH, plan.k);
							cadd->setPort(ID::A, raw);
							cadd->setPort(ID::B, RTLIL::SigSpec(p_wire, l * plan.k - 1, 1));
							cadd->setPort(ID::Y, corr_w);
							out_sig = RTLIL::SigSpec(corr_w);
						} else {
							out_sig = raw;
						}
						out_sig.extend_u0(ci.acc_q.size(), b_signed);
						module->connect(ci.acc_q, out_sig);

						module->remove(ci.mul);
						module->remove(ci.add);
						module->remove(ci.dff);
						used.insert(grp[l].first);
					}
					mod_groups++;
					mod_macs += plan.lanes;
					if (b_signed)
						total_est_c4 += (plan.lanes - 1) * ((plan.k + 3) / 4);
				}
			}

			if (offset_bcast && req_accum <= 113) {
				// Offset-binary activation-broadcast packing (Z3-proven UNSAT):
				// Shared operand is unsigned UINT2 (x), lanes are signed INT2 (w_j).
				//   u_j = {~w_j[1], w_j[0]} == w_j + 2  (1 inverter, zero adders!)
				//   DSP48E1 P <= P + A*B runs strictly unsigned (k=10, T<=113, A[24]==0).
				//   One shared sum_x <= sum_x + x register per bucket recovers:
				//     acc_j = P[10*l +: 10] - (sum_x << 1)
				dict<BucketKey, std::vector<std::pair<size_t, RTLIL::SigSpec>>> ob_buckets;
				for (size_t i = 0; i < cands.size(); i++) {
					if (used.count(i))
						continue;
					auto &c = cands[i];
					CtrlKey ctrl = std::make_tuple(c.clk, c.has_rst, c.rst, c.has_en, c.en);
					if (!c.a_signed && c.a.size() <= 2 && c.b_signed && c.b.size() == 2 && !c.a.is_fully_const())
						ob_buckets[std::make_tuple(c.a, false, ctrl)].push_back({i, c.b});
					if (c.a != c.b && !c.b_signed && c.b.size() <= 2 && c.a_signed && c.a.size() == 2 && !c.b.is_fully_const())
						ob_buckets[std::make_tuple(c.b, false, ctrl)].push_back({i, c.a});
				}
				for (auto &kv : ob_buckets) {
					RTLIL::SigSpec x_sig = std::get<0>(kv.first);
					std::vector<std::pair<size_t, RTLIL::SigSpec>> avail;
					for (auto &item : kv.second)
						if (!used.count(item.first))
							avail.push_back(item);
					if (avail.size() < 3)
						continue;

					// Create ONE shared sum_x accumulator register for the entire bucket!
					auto &c_ref = cands[avail[0].first];
					RTLIL::Wire *sx_q = module->addWire(NEW_ID, 10);
					RTLIL::Wire *sx_d = module->addWire(NEW_ID, 10);
					RTLIL::Cell *sx_add = module->addCell(NEW_ID, ID($add));
					sx_add->setParam(ID::A_SIGNED, false); sx_add->setParam(ID::B_SIGNED, false);
					sx_add->setParam(ID::A_WIDTH, 10);    sx_add->setParam(ID::B_WIDTH, x_sig.size());
					sx_add->setParam(ID::Y_WIDTH, 10);
					sx_add->setPort(ID::A, sx_q); sx_add->setPort(ID::B, x_sig); sx_add->setPort(ID::Y, sx_d);

					RTLIL::Cell *sx_ff = module->addCell(NEW_ID, ID($sdffe));
					sx_ff->setParam(ID::WIDTH, 10);
					sx_ff->setParam(ID::CLK_POLARITY, true);
					sx_ff->setParam(ID::EN_POLARITY, true);
					sx_ff->setParam(ID::SRST_POLARITY, true);
					sx_ff->setParam(ID::SRST_VALUE, RTLIL::Const(0, 10));
					sx_ff->setPort(ID::CLK, c_ref.clk);
					sx_ff->setPort(ID::EN, c_ref.has_en ? c_ref.en : RTLIL::State::S1);
					sx_ff->setPort(ID::SRST, c_ref.has_rst ? c_ref.rst : RTLIL::State::S0);
					sx_ff->setPort(ID::D, sx_d);
					sx_ff->setPort(ID::Q, sx_q);

					// 2 * sum_x = {sx_q[8:0], 1'b0}
					RTLIL::SigSpec two_sx;
					two_sx.append(RTLIL::State::S0);
					two_sx.append(RTLIL::SigSpec(sx_q, 0, 9));

					while (avail.size() >= 3) {
						std::vector<std::pair<size_t, RTLIL::SigSpec>> grp;
						bool conflict = false;
						int min_q = 1000;
						for (int l = 0; l < 3; l++) {
							auto item = avail.back(); avail.pop_back();
							if (used.count(item.first)) { conflict = true; break; }
							min_q = std::min(min_q, cands[item.first].acc_q.size());
							grp.push_back(item);
						}
						if (conflict || grp.size() != 3 || min_q < 10)
							continue;

						RTLIL::SigSpec dsp_a;
						for (int l = 0; l < 3; l++) {
							RTLIL::SigSpec w_sig = grp[l].second;
							RTLIL::Wire *w_msb_inv = module->addWire(NEW_ID, 1);
							module->addNot(NEW_ID, w_sig[1], w_msb_inv);
							RTLIL::SigSpec u_sig;
							u_sig.append(w_sig[0]);
							u_sig.append(RTLIL::SigSpec(w_msb_inv));
							u_sig.extend_u0(10, false);
							dsp_a.append(u_sig);
						}
						dsp_a.extend_u0(30, false);

						RTLIL::SigSpec dsp_b = x_sig;
						dsp_b.extend_u0(18, false);

						auto &c0 = cands[grp[0].first];
						RTLIL::Wire *p_wire = module->addWire(NEW_ID, 48);
						RTLIL::SigBit en_bit = c0.has_en ? c0.en : RTLIL::State::S1;
						RTLIL::SigBit rst_bit = c0.has_rst ? c0.rst : RTLIL::State::S0;

						RTLIL::Cell *dsp = module->addCell(NEW_ID, ID(DSP48E1));
						dsp->setParam(ID(A_INPUT), RTLIL::Const("DIRECT"));
						dsp->setParam(ID(B_INPUT), RTLIL::Const("DIRECT"));
						dsp->setParam(ID(USE_DPORT), RTLIL::Const("FALSE"));
						dsp->setParam(ID(USE_MULT), RTLIL::Const("MULTIPLY"));
						dsp->setParam(ID(USE_SIMD), RTLIL::Const("ONE48"));
						dsp->setParam(ID(AREG), 0); dsp->setParam(ID(BREG), 0);
						dsp->setParam(ID(DREG), 0); dsp->setParam(ID(ADREG), 0);
						dsp->setParam(ID(MREG), 0); dsp->setParam(ID(PREG), 1);
						dsp->setParam(ID(ACASCREG), 0); dsp->setParam(ID(BCASCREG), 0);
						dsp->setParam(ID(ALUMODEREG), 0); dsp->setParam(ID(CARRYINREG), 0);
						dsp->setParam(ID(CARRYINSELREG), 0); dsp->setParam(ID(CREG), 0);
						dsp->setParam(ID(INMODEREG), 0); dsp->setParam(ID(OPMODEREG), 0);
						dsp->setPort(ID(CLK), c0.clk);
						dsp->setPort(ID(A), dsp_a);
						dsp->setPort(ID(B), dsp_b);
						dsp->setPort(ID(C), RTLIL::SigSpec(RTLIL::State::S0, 48));
						dsp->setPort(ID(D), RTLIL::SigSpec(RTLIL::State::S0, 25));
						dsp->setPort(ID(ACIN), RTLIL::SigSpec(RTLIL::State::S0, 30));
						dsp->setPort(ID(BCIN), RTLIL::SigSpec(RTLIL::State::S0, 18));
						dsp->setPort(ID(PCIN), RTLIL::SigSpec(RTLIL::State::S0, 48));
						dsp->setPort(ID(CARRYIN), RTLIL::State::S0);
						dsp->setPort(ID(CARRYCASCIN), RTLIL::State::S0);
						dsp->setPort(ID(MULTSIGNIN), RTLIL::State::S0);
						dsp->setPort(ID(CARRYINSEL), RTLIL::SigSpec(RTLIL::State::S0, 3));
						dsp->setPort(ID(ALUMODE), RTLIL::Const(0, 4));
						dsp->setPort(ID(INMODE), RTLIL::Const(0, 5));
						dsp->setPort(ID(OPMODE), RTLIL::Const(0x25, 7)); // P <= P + M
						dsp->setPort(ID(CEA1), RTLIL::State::S0); dsp->setPort(ID(CEA2), RTLIL::State::S0);
						dsp->setPort(ID(CEB1), RTLIL::State::S0); dsp->setPort(ID(CEB2), RTLIL::State::S0);
						dsp->setPort(ID(CED), RTLIL::State::S0); dsp->setPort(ID(CEAD), RTLIL::State::S0);
						dsp->setPort(ID(CEM), RTLIL::State::S0); dsp->setPort(ID(CEP), en_bit);
						dsp->setPort(ID(CEC), RTLIL::State::S0); dsp->setPort(ID(CEALUMODE), RTLIL::State::S0);
						dsp->setPort(ID(CECARRYIN), RTLIL::State::S0); dsp->setPort(ID(CECTRL), RTLIL::State::S0);
						dsp->setPort(ID(CEINMODE), RTLIL::State::S0);
						dsp->setPort(ID(RSTA), rst_bit); dsp->setPort(ID(RSTB), rst_bit);
						dsp->setPort(ID(RSTD), RTLIL::State::S0); dsp->setPort(ID(RSTM), rst_bit);
						dsp->setPort(ID(RSTP), rst_bit); dsp->setPort(ID(RSTC), rst_bit);
						dsp->setPort(ID(RSTALUMODE), rst_bit); dsp->setPort(ID(RSTALLCARRYIN), rst_bit);
						dsp->setPort(ID(RSTCTRL), rst_bit); dsp->setPort(ID(RSTINMODE), rst_bit);
						dsp->setPort(ID(P), RTLIL::SigSpec(p_wire));

						for (int l = 0; l < 3; l++) {
							auto &ci = cands[grp[l].first];
							RTLIL::SigSpec raw(p_wire, l * 10, 10);
							RTLIL::Wire *corr_w = module->addWire(NEW_ID, 10);
							RTLIL::Cell *sub = module->addCell(NEW_ID, ID($sub));
							sub->setParam(ID::A_SIGNED, false); sub->setParam(ID::B_SIGNED, false);
							sub->setParam(ID::A_WIDTH, 10);     sub->setParam(ID::B_WIDTH, 10);
							sub->setParam(ID::Y_WIDTH, 10);
							sub->setPort(ID::A, raw); sub->setPort(ID::B, two_sx); sub->setPort(ID::Y, corr_w);
							RTLIL::SigSpec out_sig(corr_w);
							out_sig.extend_u0(ci.acc_q.size(), true);
							module->connect(ci.acc_q, out_sig);
							module->remove(ci.mul);
							module->remove(ci.add);
							module->remove(ci.dff);
							used.insert(grp[l].first);
						}
						mod_groups++;
						mod_macs += 3;
					}
				}
			}

			if (mod_groups > 0) {
				log("  %s: packed %d group(s) (%d MACs) into %d DSP48E1.\n",
				    log_id(module), mod_groups, mod_macs, mod_groups);
				total_groups += mod_groups;
				total_macs += mod_macs;
			}
		}

		log("Total packed: %d DSP48E1 group(s), %d MACs (est_dsps_saved=%d, est_carry4_overhead=%d).\n",
		    total_groups, total_macs, total_macs - total_groups, total_est_c4);
	}
} XilinxDspPackPass;

PRIVATE_NAMESPACE_END
