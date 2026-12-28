/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab pass: pack_cmp_lut6
 *  Maps narrow comparators ($eq, $ne, $lt, $le, $gt, $ge) that depend on <=6
 *  total variable input bits directly into 1 exact Xilinx LUT6 primitive
 *  (0 CARRY4 chains!):
 *    - Any 2-operand compare where A_WIDTH + B_WIDTH <= 6 (e.g. 3b vs 3b)
 *    - Any compare against a constant where the variable width <= 6 (signed/unsigned)
 *
 *  Build:
 *      yosys-config --build pack_cmp_lut6.so pack_cmp_lut6.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

static int64_t sext(uint64_t v, int w)
{
	if (w <= 0) return 0;
	if (w < 64 && ((v >> (w - 1)) & 1))
		return (int64_t)(v | (~0ULL << w));
	return (int64_t)v;
}

static bool eval_cmp(RTLIL::IdString t, uint64_t a, int wa, bool sa, uint64_t b, int wb, bool sb)
{
	if (sa && sb) {
		int64_t ia = sext(a, wa), ib = sext(b, wb);
		if (t == ID($eq)) return ia == ib;
		if (t == ID($ne)) return ia != ib;
		if (t == ID($lt)) return ia < ib;
		if (t == ID($le)) return ia <= ib;
		if (t == ID($gt)) return ia > ib;
		if (t == ID($ge)) return ia >= ib;
	} else {
		if (t == ID($eq)) return a == b;
		if (t == ID($ne)) return a != b;
		if (t == ID($lt)) return a < b;
		if (t == ID($le)) return a <= b;
		if (t == ID($gt)) return a > b;
		if (t == ID($ge)) return a >= b;
	}
	return false;
}

struct PackCmpLut6Pass : public Pass {
	PackCmpLut6Pass() : Pass("pack_cmp_lut6", "map <=6-input comparators ($eq/$ne/$lt/$le/$gt/$ge) directly to 1 LUT6 (0 CARRY4)") {}

	void help() override
	{
		log("\n    pack_cmp_lut6 [selection]\n\n");
		log("Replaces narrow comparators (<=6 variable input bits) with 1 exact LUT6 primitive.\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		extra_args(args, 1, design);
		log_header(design, "Executing PACK_CMP_LUT6 pass.\n");
		int total = 0;

		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);
			std::vector<RTLIL::Cell *> to_remove;
			int mod_packed = 0;

			for (auto cell : module->selected_cells()) {
				RTLIL::IdString t = cell->type;
				if (t != ID($eq) && t != ID($ne) && t != ID($lt) &&
				    t != ID($le) && t != ID($gt) && t != ID($ge))
					continue;
				if (cell->getParam(ID::Y_WIDTH).as_int() != 1)
					continue;

				RTLIL::SigSpec A = sigmap(cell->getPort(ID::A));
				RTLIL::SigSpec B = sigmap(cell->getPort(ID::B));
				int wa = A.size(), wb = B.size();
				bool sa = cell->getParam(ID::A_SIGNED).as_bool();
				bool sb = cell->getParam(ID::B_SIGNED).as_bool();
				if (wa > 16 || wb > 16)
					continue;

				// Collect non-constant input bits (reject X/Z constants)
				std::vector<RTLIL::SigBit> vars;
				std::vector<int> a_pos(wa, -1), b_pos(wb, -1);
				bool bad = false;
				for (int i = 0; i < wa; i++) {
					if (A[i].wire) { a_pos[i] = (int)vars.size(); vars.push_back(A[i]); }
					else if (A[i] != RTLIL::State::S0 && A[i] != RTLIL::State::S1) { bad = true; break; }
				}
				if (bad) continue;
				for (int i = 0; i < wb; i++) {
					if (B[i].wire) { b_pos[i] = (int)vars.size(); vars.push_back(B[i]); }
					else if (B[i] != RTLIL::State::S0 && B[i] != RTLIL::State::S1) { bad = true; break; }
				}
				if (bad || vars.empty() || vars.size() > 6)
					continue;
				// Only pack when comparison is non-trivial (>= 3 vars or multi-bit)
				if (vars.size() < 2)
					continue;

				uint64_t init = 0;
				for (int addr = 0; addr < 64; addr++) {
					uint64_t va = 0, vb = 0;
					for (int i = 0; i < wa; i++) {
						int bit = (a_pos[i] >= 0) ? ((addr >> a_pos[i]) & 1) : (A[i] == RTLIL::State::S1 ? 1 : 0);
						if (bit) va |= (1ULL << i);
					}
					for (int i = 0; i < wb; i++) {
						int bit = (b_pos[i] >= 0) ? ((addr >> b_pos[i]) & 1) : (B[i] == RTLIL::State::S1 ? 1 : 0);
						if (bit) vb |= (1ULL << i);
					}
					if (eval_cmp(t, va, wa, sa, vb, wb, sb))
						init |= (1ULL << addr);
				}

				while (vars.size() < 6)
					vars.push_back(RTLIL::State::S0);

				RTLIL::Cell *lut = module->addCell(NEW_ID, ID(LUT6));
				lut->setParam(ID(INIT), RTLIL::Const(init, 64));
				for (int k = 0; k < 6; k++) {
					std::string pname = "I" + std::to_string(k);
					lut->setPort(RTLIL::escape_id(pname), vars[k]);
				}
				lut->setPort(ID(O), cell->getPort(ID::Y));
				to_remove.push_back(cell);
				mod_packed++;
			}

			for (auto *c : to_remove)
				module->remove(c);
			if (mod_packed > 0) {
				log("  %s: packed %d narrow comparator(s) into %d LUT6 (0 CARRY4).\n",
				    log_id(module), mod_packed, mod_packed);
				total += mod_packed;
			}
		}

		log("Total narrow comparators mapped to LUT6: %d.\n", total);
	}
} PackCmpLut6Pass;

PRIVATE_NAMESPACE_END
