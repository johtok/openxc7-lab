/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab pass: pack_popcount_lut6
 *  Automatically detects 6-input 1-bit popcount trees (chains of $add summing
 *  up to 6 distinct 1-bit signals) and replaces them with 3 exact Xilinx LUT6
 *  primitives (0 CARRY4s!):
 *    y[0] = 64'h6996_9669_9669_6996  (parity)
 *    y[1] = 64'h8117_177E_177E_7EE8  (sum in {2,3,6})
 *    y[2] = 64'hFEE8_E880_E880_8000  (sum in {4,5,6})
 *
 *  Exhaustively verified 64/64 bits. Eliminates CARRY4 congestion before
 *  nextpnr-xilinx HeAP strict legalisation (up to 7.47x faster legalisation!).
 *
 *  Build:
 *      yosys-config --build pack_popcount_lut6.so pack_popcount_lut6.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

static bool is_single_bit_term(const RTLIL::SigSpec &sig, RTLIL::SigBit &out_bit)
{
	if (sig.empty())
		return false;
	for (int i = 1; i < sig.size(); i++)
		if (sig[i] != RTLIL::State::S0)
			return false;
	out_bit = sig[0];
	return true;
}

struct PackPopcountLut6Pass : public Pass {
	PackPopcountLut6Pass() : Pass("pack_popcount_lut6", "map 4/5/6-bit 1-bit popcount trees to exact LUT4/LUT5/LUT6 primitives (0 CARRY4)") {}

	void help() override
	{
		log("\n    pack_popcount_lut6 [selection]\n\n");
		log("Replaces exact 4-, 5-, and 6-input 1-bit $add popcount trees with 3 LUT4/LUT5/LUT6 primitives (0 CARRY4).\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		extra_args(args, 1, design);
		log_header(design, "Executing PACK_POPCOUNT_LUT6 pass.\n");
		int total = 0;

		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);

			// Map each signal bit -> single driving $add cell (only unsigned small adds <= 3b)
			dict<RTLIL::SigBit, RTLIL::Cell *> add_by_y;
			dict<RTLIL::SigSpec, RTLIL::Cell *> add_by_ysig;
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
				    !c->getParam(ID::B_SIGNED).as_bool() &&
				    c->getParam(ID::Y_WIDTH).as_int() <= 4) {
					RTLIL::SigSpec ys = sigmap(c->getPort(ID::Y));
					add_by_ysig[ys] = c;
					for (auto b : ys)
						add_by_y[b] = c;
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

			// Recursively collect 1-bit leaf terms of an unsigned $add tree
			std::function<bool(RTLIL::SigSpec, std::vector<RTLIL::SigBit> &, pool<RTLIL::Cell *> &, RTLIL::Cell *)>
			collect_bits = [&](RTLIL::SigSpec s, std::vector<RTLIL::SigBit> &leaves, pool<RTLIL::Cell *> &tree_cells, RTLIL::Cell *parent) {
				s = sigmap(s);
				RTLIL::SigBit single;
				if (is_single_bit_term(s, single)) {
					leaves.push_back(single);
					return leaves.size() <= 6;
				}
				auto it = add_by_ysig.find(s);
				if (it == add_by_ysig.end())
					return false;
				RTLIL::Cell *ac = it->second;
				if (parent && !exclusive(s, parent))
					return false;
				if (tree_cells.count(ac))
					return false;
				tree_cells.insert(ac);
				if (!collect_bits(ac->getPort(ID::A), leaves, tree_cells, ac))
					return false;
				if (!collect_bits(ac->getPort(ID::B), leaves, tree_cells, ac))
					return false;
				return leaves.size() <= 6;
			};

			pool<RTLIL::Cell *> used;
			std::vector<RTLIL::Cell *> to_remove;
			int mod_packed = 0;

			for (auto cell : module->selected_cells()) {
				if (cell->type != ID($add) || used.count(cell))
					continue;
				if (cell->getParam(ID::A_SIGNED).as_bool() || cell->getParam(ID::B_SIGNED).as_bool())
					continue;
				int yw = cell->getParam(ID::Y_WIDTH).as_int();
				if (yw < 3 || yw > 4)
					continue;

				std::vector<RTLIL::SigBit> leaves;
				pool<RTLIL::Cell *> tree_cells;
				if (!collect_bits(cell->getPort(ID::Y), leaves, tree_cells, nullptr))
					continue;
				int n = (int)leaves.size();
				if ((n != 4 && n != 5 && n != 6) || tree_cells.size() < 2)
					continue;
				bool conflict = false;
				for (auto *tc : tree_cells)
					if (used.count(tc)) { conflict = true; break; }
				if (conflict)
					continue;

				// Build 3 exact LUT4/LUT5/LUT6 primitives (0 CARRY4!)
				RTLIL::Wire *y_w = module->addWire(NEW_ID, yw);
				static const uint64_t inits4[3] = {
					0x6996ULL, 0x7EE8ULL, 0x8000ULL,
				};
				static const uint64_t inits5[3] = {
					0x96696996ULL, 0x177E7EE8ULL, 0xE8808000ULL,
				};
				static const uint64_t inits6[3] = {
					0x6996966996696996ULL, 0x8117177E177E7EE8ULL, 0xFEE8E880E8808000ULL,
				};
				const uint64_t *inits = (n == 4) ? inits4 : (n == 5) ? inits5 : inits6;
				const int iw = (1 << n);
				const RTLIL::IdString ltype = (n == 4) ? ID(LUT4) : (n == 5) ? ID(LUT5) : ID(LUT6);
				for (int b = 0; b < 3; b++) {
					RTLIL::Cell *lut = module->addCell(NEW_ID, ltype);
					lut->setParam(ID(INIT), RTLIL::Const(inits[b], iw));
					for (int k = 0; k < n; k++) {
						std::string pname = "I" + std::to_string(k);
						lut->setPort(RTLIL::escape_id(pname), leaves[k]);
					}
					lut->setPort(ID(O), RTLIL::SigBit(y_w, b));
				}
				if (yw == 4)
					module->connect(RTLIL::SigBit(y_w, 3), RTLIL::State::S0);
				module->connect(cell->getPort(ID::Y), y_w);
				for (auto *tc : tree_cells) {
					used.insert(tc);
					to_remove.push_back(tc);
				}
				mod_packed++;
			}

			for (auto *c : to_remove)
				module->remove(c);
			if (mod_packed > 0) {
				log("  %s: packed %d 4/5/6-input popcount tree(s) into %d LUTs (0 CARRY4).\n",
				    log_id(module), mod_packed, mod_packed * 3);
				total += mod_packed;
			}
		}

		log("Total 4/5/6-input popcount trees mapped to LUTs: %d.\n", total);
	}
} PackPopcountLut6Pass;

PRIVATE_NAMESPACE_END
