/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab pass: pack_lut6_2_pair
 *  Post-synth_xilinx physical-LUT packer: finds pairs of LUT2/LUT3/LUT4/LUT5
 *  cells whose combined unique input support has <= 5 signals (and neither
 *  depends on the other) and merges them into a single Xilinx LUT6_2 primitive:
 *
 *    I0..I4 = shared inputs (max 5)
 *    I5     = 1'b1
 *    O5     = func(cell A)  (INIT[31:0])
 *    O6     = func(cell B)  (INIT[63:32])
 *
 *  Directly reduces physical LUT site count and routing congestion for nextpnr!
 *
 *  Build:
 *      yosys-config --build pack_lut6_2_pair.so pack_lut6_2_pair.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"
#include <algorithm>

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

static int lut_width(RTLIL::IdString t)
{
	if (t == ID(LUT2)) return 2;
	if (t == ID(LUT3)) return 3;
	if (t == ID(LUT4)) return 4;
	if (t == ID(LUT5)) return 5;
	return 0;
}

static uint32_t eval_lut_on_shared(RTLIL::Cell *cell, int w, const SigMap &sigmap,
                                   const std::vector<RTLIL::SigBit> &shared)
{
	RTLIL::Const init = cell->getParam(ID(INIT));
	std::vector<int> map_idx(w, -1);
	for (int k = 0; k < w; k++) {
		std::string pname = "I" + std::to_string(k);
		RTLIL::SigBit b = sigmap(cell->getPort(RTLIL::escape_id(pname)));
		for (int s = 0; s < (int)shared.size(); s++) {
			if (shared[s] == b) { map_idx[k] = s; break; }
		}
	}
	uint32_t res = 0;
	for (int addr = 0; addr < 32; addr++) {
		int sub = 0;
		for (int k = 0; k < w; k++) {
			if (map_idx[k] >= 0 && ((addr >> map_idx[k]) & 1))
				sub |= (1 << k);
		}
		if (sub < init.size() && init[sub] == RTLIL::State::S1)
			res |= (1u << addr);
	}
	return res;
}

struct PackLut62PairPass : public Pass {
	PackLut62PairPass() : Pass("pack_lut6_2_pair", "merge compatible LUT2..LUT5 pairs sharing <=5 inputs into single LUT6_2 sites") {}

	void help() override
	{
		log("\n    pack_lut6_2_pair [selection]\n\n");
		log("Pairs LUT2..LUT5 cells with <=5 combined unique inputs into dual-output LUT6_2 primitives.\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		extra_args(args, 1, design);
		log_header(design, "Executing PACK_LUT6_2_PAIR pass.\n");
		int total_pairs = 0;

		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);

			// Exclude LUTs that drive dedicated carry/mux chains and check transitive fanin loops
			pool<RTLIL::SigBit> protected_outs;
			dict<RTLIL::SigBit, std::vector<RTLIL::SigBit>> comb_fanin;
			for (auto c : module->cells()) {
				bool is_chain = (c->type == ID(CARRY4) || c->type == ID(MUXCY) || c->type == ID(XORCY) ||
				                 c->type == ID(MUXF7) || c->type == ID(MUXF8));
				if (is_chain || lut_width(c->type) > 0 || c->type == ID(LUT6)) {
					std::vector<RTLIL::SigBit> ins;
					std::vector<RTLIL::SigBit> outs;
					for (auto &conn : c->connections()) {
						if (c->input(conn.first))
							for (auto b : sigmap(conn.second)) {
								if (is_chain) protected_outs.insert(b);
								if (b.wire) ins.push_back(b);
							}
						if (c->output(conn.first))
							for (auto b : sigmap(conn.second))
								if (b.wire) outs.push_back(b);
					}
					for (auto ob : outs)
						comb_fanin[ob].insert(comb_fanin[ob].end(), ins.begin(), ins.end());
				}
			}
			auto reaches = [&](RTLIL::SigBit src, RTLIL::SigBit dst) {
				if (!src.wire || !dst.wire) return false;
				pool<RTLIL::SigBit> vis;
				std::vector<RTLIL::SigBit> stk = {dst};
				int steps = 0;
				while (!stk.empty() && steps < 256) {
					RTLIL::SigBit cur = stk.back(); stk.pop_back();
					if (cur == src) return true;
					if (vis.count(cur)) continue;
					vis.insert(cur);
					steps++;
					auto it = comb_fanin.find(cur);
					if (it != comb_fanin.end())
						for (auto f : it->second)
							if (!vis.count(f)) stk.push_back(f);
				}
				return false;
			};

			// Index LUT2..LUT5 cells by each input signal bit
			struct LutInfo {
				RTLIL::Cell *cell;
				int width;
				RTLIL::SigBit out;
				std::vector<RTLIL::SigBit> ins;
			};
			std::vector<LutInfo> luts;
			dict<RTLIL::SigBit, std::vector<int>> by_in;

			for (auto c : module->selected_cells()) {
				int w = lut_width(c->type);
				if (w == 0)
					continue;
				LutInfo info;
				info.cell = c;
				info.width = w;
				info.out = sigmap(c->getPort(ID(O)));
				if (protected_outs.count(info.out))
					continue;
				bool ok = true;
				for (int k = 0; k < w; k++) {
					std::string pname = "I" + std::to_string(k);
					if (!c->hasPort(RTLIL::escape_id(pname))) { ok = false; break; }
					RTLIL::SigSpec ps = sigmap(c->getPort(RTLIL::escape_id(pname)));
					if (ps.size() != 1) { ok = false; break; }
					info.ins.push_back(ps[0]);
				}
				if (!ok)
					continue;
				int idx = (int)luts.size();
				luts.push_back(info);
				for (auto b : info.ins)
					if (b.wire != nullptr)
						by_in[b].push_back(idx);
			}

			// Prioritize cells that share the MOST inputs (skip constant-only keys)
			std::vector<bool> used(luts.size(), false);
			std::vector<RTLIL::Cell *> to_remove;
			int mod_pairs = 0;

			// Sort candidate cells: largest width first (gives best sharing first)
			std::vector<int> order(luts.size());
			for (size_t i = 0; i < luts.size(); i++) order[i] = (int)i;
			std::sort(order.begin(), order.end(), [&](int a, int b) {
				return luts[a].width > luts[b].width;
			});

			for (int i : order) {
				if (used[i]) continue;
				const auto &A = luts[i];
				// Collect neighbors sharing at least 1 input wire
				pool<int> cands;
				for (auto b : A.ins) {
					if (b.wire == nullptr) continue;
					auto it = by_in.find(b);
					if (it == by_in.end() || it->second.size() > 64) continue;
					for (int j : it->second)
						if (j != i && !used[j])
							cands.insert(j);
				}

				int best_j = -1;
				int best_union = 6;
				std::vector<RTLIL::SigBit> best_shared;

				for (int j : cands) {
					const auto &B = luts[j];
					// Avoid creating direct or transitive combinational loops in same LUT6_2
					bool dep = false;
					for (auto x : A.ins) if (x == B.out) { dep = true; break; }
					for (auto x : B.ins) if (x == A.out) { dep = true; break; }
					if (dep || reaches(A.out, B.out) || reaches(B.out, A.out)) continue;

					std::vector<RTLIL::SigBit> sh;
					for (auto x : A.ins)
						if (std::find(sh.begin(), sh.end(), x) == sh.end())
							sh.push_back(x);
					for (auto x : B.ins)
						if (std::find(sh.begin(), sh.end(), x) == sh.end())
							sh.push_back(x);
					if ((int)sh.size() <= 5 && (int)sh.size() < best_union) {
						best_union = (int)sh.size();
						best_j = j;
						best_shared = sh;
					}
				}

				if (best_j < 0) continue;
				const auto &B = luts[best_j];
				while (best_shared.size() < 5)
					best_shared.push_back(RTLIL::State::S0);

				uint32_t init_o5 = eval_lut_on_shared(A.cell, A.width, sigmap, best_shared);
				uint32_t init_o6 = eval_lut_on_shared(B.cell, B.width, sigmap, best_shared);
				uint64_t init64 = ((uint64_t)init_o6 << 32) | (uint64_t)init_o5;

				RTLIL::Cell *pair = module->addCell(NEW_ID, ID(LUT6_2));
				pair->setParam(ID(INIT), RTLIL::Const(init64, 64));
				pair->setPort(ID(I0), best_shared[0]);
				pair->setPort(ID(I1), best_shared[1]);
				pair->setPort(ID(I2), best_shared[2]);
				pair->setPort(ID(I3), best_shared[3]);
				pair->setPort(ID(I4), best_shared[4]);
				pair->setPort(ID(I5), RTLIL::State::S1);
				pair->setPort(ID(O5), A.cell->getPort(ID(O)));
				pair->setPort(ID(O6), B.cell->getPort(ID(O)));

				used[i] = true;
				used[best_j] = true;
				to_remove.push_back(A.cell);
				to_remove.push_back(B.cell);
				mod_pairs++;
			}

			for (auto *c : to_remove)
				module->remove(c);
			if (mod_pairs > 0) {
				log("  %s: merged %d LUT pairs into %d LUT6_2 sites (-%d physical LUTs).\n",
				    log_id(module), mod_pairs, mod_pairs, mod_pairs);
				total_pairs += mod_pairs;
			}
		}

		log("Total LUT pairs merged into LUT6_2: %d (-%d physical LUT sites).\n", total_pairs, total_pairs);
	}
} PackLut62PairPass;

PRIVATE_NAMESPACE_END
