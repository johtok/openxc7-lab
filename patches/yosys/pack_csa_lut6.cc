/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab pass: pack_csa_lut6
 *  Detects multi-operand unsigned addition chains ((a + b) + c) where a, b, c
 *  are small/medium operands (2..16 bits, no external reader on intermediate sum)
 *  and compresses them using a 3:2 Carry-Save Adder (CSA) built from exact
 *  Xilinx LUT6_2 dual-output primitives (1 LUT6_2 per bit, 0 CARRY4 in stage 1!):
 *
 *    I0=a[i], I1=b[i], I2=c[i], I3=1'b0, I4=1'b0, I5=1'b1
 *    O6 = a[i] ^ b[i] ^ c[i]          (INIT[63:32] = 0x96969696)
 *    O5 = maj(a[i], b[i], c[i])       (INIT[31:0]  = 0xE8E8E8E8)
 *
 *  Output: Y = sum + (carry << 1)  (replaces 2 ripple $add chains with 1!)
 *
 *  Build:
 *      yosys-config --build pack_csa_lut6.so pack_csa_lut6.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct PackCsaLut6Pass : public Pass {
	PackCsaLut6Pass() : Pass("pack_csa_lut6", "compress 3-operand unsigned $add trees with LUT6_2 3:2 CSA (cuts CARRY4)") {}

	void help() override
	{
		log("\n    pack_csa_lut6 [selection]\n\n");
		log("Replaces ((a + b) + c) unsigned $add trees with LUT6_2 3:2 carry-save + 1 final $add.\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		extra_args(args, 1, design);
		log_header(design, "Executing PACK_CSA_LUT6 pass.\n");
		int total = 0;
		int total_luts = 0;

		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);
			dict<RTLIL::SigSpec, RTLIL::Cell *> add_by_y;
			dict<RTLIL::SigBit, pool<RTLIL::Cell *>> bit_readers;
			pool<RTLIL::SigBit> output_bits;

			for (auto w : module->wires())
				if (w->port_output)
					for (auto b : sigmap(w))
						output_bits.insert(b);

			for (auto c : module->cells()) {
				for (auto &conn : c->connections()) {
					if (c->input(conn.first))
						for (auto b : sigmap(conn.second))
							bit_readers[b].insert(c);
				}
				if (c->type == ID($add) &&
				    !c->getParam(ID::A_SIGNED).as_bool() &&
				    !c->getParam(ID::B_SIGNED).as_bool()) {
					add_by_y[sigmap(c->getPort(ID::Y))] = c;
				}
			}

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

			pool<RTLIL::Cell *> used;
			std::vector<RTLIL::Cell *> to_remove;
			int mod_csa = 0;

			for (auto outer : module->selected_cells()) {
				if (outer->type != ID($add) || used.count(outer))
					continue;
				if (outer->getParam(ID::A_SIGNED).as_bool() || outer->getParam(ID::B_SIGNED).as_bool())
					continue;
				int yw = outer->getParam(ID::Y_WIDTH).as_int();
				if (yw < 3 || yw > 16)
					continue;

				// Match either (inner_add + c) or (c + inner_add)
				RTLIL::Cell *inner = nullptr;
				RTLIL::SigSpec c_sig;
				for (int side = 0; side < 2; side++) {
					RTLIL::SigSpec cand = sigmap(outer->getPort(side == 0 ? ID::A : ID::B));
					auto it = add_by_y.find(cand);
					if (it != add_by_y.end() && it->second != outer && !used.count(it->second)) {
						if (exclusive(cand, outer)) {
							inner = it->second;
							c_sig = sigmap(outer->getPort(side == 0 ? ID::B : ID::A));
							break;
						}
					}
				}
				if (!inner)
					continue;

				RTLIL::SigSpec a_sig = sigmap(inner->getPort(ID::A));
				RTLIL::SigSpec b_sig = sigmap(inner->getPort(ID::B));
				// Skip pure 1-bit popcount leaves (let pack_popcount_lut6 handle those)
				int wa = a_sig.size(), wb = b_sig.size(), wc = c_sig.size();
				if (std::max({wa, wb, wc}) < 2)
					continue;

				// Zero-extend all 3 operands to outer width (unsigned)
				a_sig.extend_u0(yw, false);
				b_sig.extend_u0(yw, false);
				c_sig.extend_u0(yw, false);

				// Build LUT6_2 3:2 CSA per bit where at least 2 bits are non-constant 0
				RTLIL::Wire *s_w = module->addWire(NEW_ID, yw);
				RTLIL::Wire *cy_w = module->addWire(NEW_ID, yw);
				module->connect(RTLIL::SigBit(cy_w, 0), RTLIL::State::S0);

				int luts_added = 0;
				for (int i = 0; i < yw; i++) {
					RTLIL::SigBit ba = a_sig[i], bb = b_sig[i], bc = c_sig[i];
					int non0 = (ba != RTLIL::State::S0) + (bb != RTLIL::State::S0) + (bc != RTLIL::State::S0);
					if (non0 == 0) {
						module->connect(RTLIL::SigBit(s_w, i), RTLIL::State::S0);
						if (i + 1 < yw) module->connect(RTLIL::SigBit(cy_w, i + 1), RTLIL::State::S0);
					} else if (non0 == 1) {
						RTLIL::SigBit only = (ba != RTLIL::State::S0) ? ba : (bb != RTLIL::State::S0) ? bb : bc;
						module->connect(RTLIL::SigBit(s_w, i), only);
						if (i + 1 < yw) module->connect(RTLIL::SigBit(cy_w, i + 1), RTLIL::State::S0);
					} else {
						RTLIL::Cell *lut = module->addCell(NEW_ID, ID(LUT6_2));
						lut->setParam(ID(INIT), RTLIL::Const(0x96969696E8E8E8E8ULL, 64));
						lut->setPort(ID(I0), ba);
						lut->setPort(ID(I1), bb);
						lut->setPort(ID(I2), bc);
						lut->setPort(ID(I3), RTLIL::State::S0);
						lut->setPort(ID(I4), RTLIL::State::S0);
						lut->setPort(ID(I5), RTLIL::State::S1);
						lut->setPort(ID(O6), RTLIL::SigBit(s_w, i));
						if (i + 1 < yw) {
							lut->setPort(ID(O5), RTLIL::SigBit(cy_w, i + 1));
						} else {
							RTLIL::Wire *drop = module->addWire(NEW_ID, 1);
							lut->setPort(ID(O5), drop);
						}
						luts_added++;
					}
				}

				if (luts_added == 0)
					continue;

				RTLIL::Cell *final_add = module->addCell(NEW_ID, ID($add));
				final_add->setParam(ID::A_SIGNED, 0);
				final_add->setParam(ID::B_SIGNED, 0);
				final_add->setParam(ID::A_WIDTH, yw);
				final_add->setParam(ID::B_WIDTH, yw);
				final_add->setParam(ID::Y_WIDTH, yw);
				final_add->setPort(ID::A, s_w);
				final_add->setPort(ID::B, cy_w);
				final_add->setPort(ID::Y, outer->getPort(ID::Y));

				used.insert(inner);
				used.insert(outer);
				to_remove.push_back(inner);
				to_remove.push_back(outer);
				mod_csa++;
				total_luts += luts_added;
			}

			for (auto *c : to_remove)
				module->remove(c);
			if (mod_csa > 0) {
				log("  %s: compressed %d 3-operand $add tree(s) into LUT6_2 3:2 CSA (0 CARRY4 in stage 1).\n",
				    log_id(module), mod_csa);
				total += mod_csa;
			}
		}

		log("Total 3-operand $add trees compressed to LUT6_2 CSA: %d (%d LUT6_2 cells).\n", total, total_luts);
	}
} PackCsaLut6Pass;

PRIVATE_NAMESPACE_END
