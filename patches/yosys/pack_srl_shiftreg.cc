/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab pass: pack_srl_shiftreg
 *  Detects pure synchronous 1-bit $dff shift-register chains (depth 2..32,
 *  rising-edge clock, no reset, no intermediate fanout) and collapses each
 *  chain into a single Xilinx SRL16E (depth 2..16) or SRL32E (depth 17..32):
 *
 *    N flip-flops (FDRE)  -->  1 LUT site (SRL16E / SRL32E)!
 *
 *  Handles both scalar 1-bit $dff cells and individual bits inside multi-bit
 *  $dff registers (e.g., FIR/Conv2D line buffers).
 *
 *  Build:
 *      yosys-config --build pack_srl_shiftreg.so pack_srl_shiftreg.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct PackSrlShiftregPass : public Pass {
	PackSrlShiftregPass() : Pass("pack_srl_shiftreg", "map 2..32-deep reset-free $dff chains to single SRL16E/SRL32E primitives") {}

	void help() override
	{
		log("\n    pack_srl_shiftreg [selection]\n\n");
		log("Replaces reset-free rising-edge $dff shift chains (length 2..32) with SRL16E/SRL32E.\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		extra_args(args, 1, design);
		log_header(design, "Executing PACK_SRL_SHIFTREG pass.\n");
		int total_srl = 0;
		int total_ff_saved = 0;

		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);

			// Count readers per signal bit across ALL cells + primary outputs
			dict<RTLIL::SigBit, int> readers;
			pool<RTLIL::SigBit> output_bits;
			for (auto w : module->wires())
				if (w->port_output)
					for (auto b : sigmap(w))
						output_bits.insert(b);

			for (auto c : module->cells()) {
				for (auto &conn : c->connections()) {
					if (c->input(conn.first))
						for (auto b : sigmap(conn.second))
							if (b.wire) readers[b]++;
				}
			}

			// Map Q bit -> (clk, d_bit, cell, bit_index) for rising-edge reset-free $dff
			struct FfBit {
				RTLIL::SigBit clk;
				RTLIL::SigBit d;
				RTLIL::SigBit q;
				RTLIL::Cell *cell;
				int idx;
			};
			dict<RTLIL::SigBit, FfBit> ff_by_q;
			for (auto c : module->selected_cells()) {
				if (c->type != ID($dff))
					continue;
				if (!c->getParam(ID::CLK_POLARITY).as_bool())
					continue;
				RTLIL::SigSpec clk_s = sigmap(c->getPort(ID::CLK));
				RTLIL::SigSpec d_s = sigmap(c->getPort(ID::D));
				RTLIL::SigSpec q_s = sigmap(c->getPort(ID::Q));
				if (clk_s.size() != 1 || d_s.size() != q_s.size())
					continue;
				for (int i = 0; i < q_s.size(); i++) {
					if (!q_s[i].wire) continue;
					FfBit fb{clk_s[0], d_s[i], q_s[i], c, i};
					ff_by_q[q_s[i]] = fb;
				}
			}

			// Identify bits that are exclusively read by another same-clock $dff (interior bits, NOT tails)
			pool<RTLIL::SigBit> is_interior;
			for (auto &kv : ff_by_q) {
				const FfBit &fb = kv.second;
				if (!fb.d.wire) continue;
				auto it = ff_by_q.find(fb.d);
				if (it != ff_by_q.end() && it->second.clk == fb.clk &&
				    !output_bits.count(fb.d) && readers[fb.d] == 1) {
					is_interior.insert(fb.d);
				}
			}

			pool<RTLIL::SigBit> consumed_q;
			dict<RTLIL::Cell *, pool<int>> removed_bits;
			int mod_srl = 0;
			int mod_ff_saved = 0;

			// Walk backwards ONLY from true tail candidates
			for (auto &kv : ff_by_q) {
				RTLIL::SigBit tail_q = kv.first;
				if (consumed_q.count(tail_q) || is_interior.count(tail_q)) continue;
				const FfBit &tail = kv.second;

				// Build chain backwards: chain[0] = tail, chain.back() = head
				std::vector<FfBit> chain = {tail};
				pool<RTLIL::SigBit> seen = {tail_q};
				RTLIL::SigBit cur_d = tail.d;

				while ((int)chain.size() < 32) {
					if (!cur_d.wire || seen.count(cur_d) || consumed_q.count(cur_d))
						break;
					auto it = ff_by_q.find(cur_d);
					if (it == ff_by_q.end())
						break;
					const FfBit &prev = it->second;
					if (prev.clk != tail.clk)
						break;
					// Intermediate tap must NOT be read anywhere else or be an output
					if (output_bits.count(prev.q) || readers[prev.q] != 1)
						break;
					chain.push_back(prev);
					seen.insert(prev.q);
					cur_d = prev.d;
				}

				int depth = (int)chain.size();
				if (depth < 2)
					continue;

				// Create SRL16E (depth 2..16) or SRL32E (depth 17..32)
				bool is32 = (depth > 16);
				RTLIL::Cell *srl = module->addCell(NEW_ID, is32 ? ID(SRL32E) : ID(SRL16E));
				srl->setParam(ID(INIT), RTLIL::Const(0, is32 ? 32 : 16));
				srl->setPort(ID(CLK), tail.clk);
				srl->setPort(ID(CE), RTLIL::State::S1);
				srl->setPort(ID(D), chain.back().d);
				srl->setPort(ID(Q), tail.q);
				if (is32) {
					srl->setPort(ID(A), RTLIL::Const(depth - 1, 5));
				} else {
					int a = depth - 1;
					srl->setPort(ID(A0), (a & 1) ? RTLIL::State::S1 : RTLIL::State::S0);
					srl->setPort(ID(A1), (a & 2) ? RTLIL::State::S1 : RTLIL::State::S0);
					srl->setPort(ID(A2), (a & 4) ? RTLIL::State::S1 : RTLIL::State::S0);
					srl->setPort(ID(A3), (a & 8) ? RTLIL::State::S1 : RTLIL::State::S0);
				}

				for (const auto &fb : chain) {
					consumed_q.insert(fb.q);
					removed_bits[fb.cell].insert(fb.idx);
				}
				mod_srl++;
				mod_ff_saved += depth;
			}

			// Rebuild or remove modified $dff cells cleanly
			for (auto &kv : removed_bits) {
				RTLIL::Cell *c = kv.first;
				const auto &rm = kv.second;
				RTLIL::SigSpec d_s = c->getPort(ID::D);
				RTLIL::SigSpec q_s = c->getPort(ID::Q);
				int w = q_s.size();
				if ((int)rm.size() == w) {
					module->remove(c);
				} else {
					RTLIL::SigSpec new_d, new_q;
					for (int i = 0; i < w; i++) {
						if (!rm.count(i)) {
							new_d.append(d_s[i]);
							new_q.append(q_s[i]);
						}
					}
					c->setParam(ID::WIDTH, new_q.size());
					c->setPort(ID::D, new_d);
					c->setPort(ID::Q, new_q);
				}
			}

			if (mod_srl > 0) {
				log("  %s: collapsed %d shift chain(s) (%d FFs) into %d SRL16E/SRL32E site(s).\n",
				    log_id(module), mod_srl, mod_ff_saved, mod_srl);
				total_srl += mod_srl;
				total_ff_saved += mod_ff_saved;
			}
		}

		log("Total shift chains collapsed to SRL16E/SRL32E: %d (%d FFs -> %d LUT sites).\n",
		    total_srl, total_ff_saved, total_srl);
	}
} PackSrlShiftregPass;

PRIVATE_NAMESPACE_END
