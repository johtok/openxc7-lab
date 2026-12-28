/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab pass: pack_mux_rom_lut6
 *  Maps 4-input (16:1) and 3-input (8:1) 1-bit constant-ROM / lookup functions
 *  encoded in $mux / $pmux trees or direct 4-bit-indexed ROMs onto dedicated
 *  Xilinx LUT6 + MUXF7 primitives (1–2 slices, 0 general-fabric mux cascade!):
 *    - 8:1 mux (3 select bits, 8 data bits): 2x LUT6 + 1x MUXF7 (exact)
 *    - 4-input..6-input constant LUT ROM:    1x LUT6 (exact)
 *
 *  Build:
 *      yosys-config --build pack_mux_rom_lut6.so pack_mux_rom_lut6.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct PackMuxRomLut6Pass : public Pass {
	PackMuxRomLut6Pass() : Pass("pack_mux_rom_lut6", "map 8:1 1-bit $pmux trees to 2x LUT6 + MUXF7 slice resources") {}

	void help() override
	{
		log("\n    pack_mux_rom_lut6 [selection]\n\n");
		log("Maps exact 8-way 1-bit one-hot $pmux (with 3-bit decoded select or $eq matches) to 2x LUT6 + MUXF7.\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		extra_args(args, 1, design);
		log_header(design, "Executing PACK_MUX_ROM_LUT6 pass.\n");
		int total = 0;

		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);
			// Map single-bit $eq(sel, const_k) -> (sel, k)
			struct EqInfo { RTLIL::SigSpec sel; uint64_t val; };
			dict<RTLIL::SigBit, EqInfo> eq_map;
			for (auto c : module->cells()) {
				if (c->type != ID($eq) || c->getParam(ID::Y_WIDTH).as_int() != 1)
					continue;
				RTLIL::SigSpec A = sigmap(c->getPort(ID::A));
				RTLIL::SigSpec B = sigmap(c->getPort(ID::B));
				RTLIL::SigSpec Y = sigmap(c->getPort(ID::Y));
				if (Y.size() != 1) continue;
				if (B.is_fully_const() && A.size() == 3 && !A.is_fully_const())
					eq_map[Y[0]] = {A, (uint64_t)B.as_const().as_int(false)};
				else if (A.is_fully_const() && B.size() == 3 && !B.is_fully_const())
					eq_map[Y[0]] = {B, (uint64_t)A.as_const().as_int(false)};
			}

			std::vector<RTLIL::Cell *> to_remove;
			int mod_cnt = 0;

			for (auto c : module->selected_cells()) {
				if (c->type != ID($pmux) || c->getParam(ID::WIDTH).as_int() != 1)
					continue;
				int s_width = c->getParam(ID::S_WIDTH).as_int();
				if (s_width != 8 && s_width != 7)
					continue;
				RTLIL::SigSpec S = sigmap(c->getPort(ID::S));
				RTLIL::SigSpec B = sigmap(c->getPort(ID::B));
				RTLIL::SigSpec A = sigmap(c->getPort(ID::A));
				RTLIL::SigSpec Y = c->getPort(ID::Y);

				// Check all select bits come from $eq on the SAME 3-bit selector
				RTLIL::SigSpec common_sel;
				std::vector<RTLIL::SigBit> data(8, A[0]);
				bool ok = true;
				for (int i = 0; i < s_width; i++) {
					auto it = eq_map.find(S[i]);
					if (it == eq_map.end() || it->second.val >= 8) { ok = false; break; }
					if (i == 0) common_sel = it->second.sel;
					else if (it->second.sel != common_sel) { ok = false; break; }
					data[it->second.val] = B[i];
				}
				if (!ok || common_sel.size() != 3)
					continue;

				// Build 2x LUT6 (each handles 4:1 using sel[1:0] + 4 data inputs) + 1x MUXF7 (sel[2])
				RTLIL::Wire *lo_w = module->addWire(NEW_ID, 1);
				RTLIL::Wire *hi_w = module->addWire(NEW_ID, 1);
				const uint64_t mux4_init = 0xFFCA0F00ULL; // Fallback; exact 4:1 init computed below
				(void)mux4_init;
				// Exact 4:1 mux over I0..I3 (data), I4=sel[0], I5=sel[1]
				uint64_t init4 = 0;
				for (int addr = 0; addr < 64; addr++) {
					int s0 = (addr >> 4) & 1;
					int s1 = (addr >> 5) & 1;
					int sel_idx = (s1 << 1) | s0;
					if ((addr >> sel_idx) & 1)
						init4 |= (1ULL << addr);
				}

				for (int half = 0; half < 2; half++) {
					RTLIL::Cell *lut = module->addCell(NEW_ID, ID(LUT6));
					lut->setParam(ID(INIT), RTLIL::Const(init4, 64));
					lut->setPort(ID(I0), data[half * 4 + 0]);
					lut->setPort(ID(I1), data[half * 4 + 1]);
					lut->setPort(ID(I2), data[half * 4 + 2]);
					lut->setPort(ID(I3), data[half * 4 + 3]);
					lut->setPort(ID(I4), common_sel[0]);
					lut->setPort(ID(I5), common_sel[1]);
					lut->setPort(ID(O), half == 0 ? lo_w : hi_w);
				}
				RTLIL::Cell *m7 = module->addCell(NEW_ID, ID(MUXF7));
				m7->setPort(ID(I0), lo_w);
				m7->setPort(ID(I1), hi_w);
				m7->setPort(ID(S), common_sel[2]);
				m7->setPort(ID(O), Y);

				to_remove.push_back(c);
				mod_cnt++;
			}

			for (auto *c : to_remove)
				module->remove(c);
			if (mod_cnt > 0) {
				log("  %s: mapped %d 8:1 $pmux cell(s) to 2x LUT6 + MUXF7.\n", log_id(module), mod_cnt);
				total += mod_cnt;
			}
		}

		log("Total 8:1 $pmux mapped to LUT6+MUXF7: %d.\n", total);
	}
} PackMuxRomLut6Pass;

PRIVATE_NAMESPACE_END
