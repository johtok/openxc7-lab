/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab experimental pass: factor_shared_mul
 *  Rewrites exact shared-operand narrow $mul pairs feeding an $add:
 *      (a0 * b) + (a1 * b)  -->  (a0 + a1) * b
 *  Preserves finite-width signed/unsigned semantics by widening the pre-adder
 *  to max(|a0|, |a1|) + 1 bits (which absorbs natively into Xilinx DSP48E1 D+A).
 *
 *  Build as an out-of-tree plugin (where yosys-config & g++ are available):
 *      yosys-config --build factor_shared_mul.so factor_shared_mul.cc
 *  Run:
 *      yosys -m ./factor_shared_mul.so -p "...; proc; opt -fast; factor_shared_mul; synth_xilinx ..."
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct MulInfo {
	RTLIL::Cell *cell = nullptr;
	RTLIL::SigSpec a;
	RTLIL::SigSpec b;
	RTLIL::SigSpec y;
	bool is_signed = false;
};

static bool match_mul_output(const dict<RTLIL::SigSpec, MulInfo> &mul_by_y,
                             const RTLIL::SigSpec &sig, MulInfo &out)
{
	auto it = mul_by_y.find(sig);
	if (it != mul_by_y.end()) {
		out = it->second;
		return true;
	}
	// Allow 1+ bit sign- or zero-extension of a narrower $mul output.
	for (auto &kv : mul_by_y) {
		const RTLIL::SigSpec &ys = kv.first;
		if (ys.size() >= sig.size() || ys.empty())
			continue;
		if (sig.extract(0, ys.size()) != ys)
			continue;
		RTLIL::SigBit sign_bit = ys[ys.size() - 1];
		bool ok = true;
		for (int i = ys.size(); i < sig.size(); i++) {
			RTLIL::SigBit b = sig[i];
			if (b != sign_bit && b != RTLIL::State::S0) {
				ok = false;
				break;
			}
		}
		if (ok) {
			out = kv.second;
			return true;
		}
	}
	return false;
}

struct FactorSharedMulPass : public Pass {
	FactorSharedMulPass() : Pass("factor_shared_mul", "factor shared-operand narrow $mul pairs feeding $add") {}

	void help() override
	{
		log("\n");
		log("    factor_shared_mul [options] [selection]\n");
		log("\n");
		log("Rewrites exact shared-operand narrow ($mul width <= 8) pairs summed by $add:\n");
		log("    (a0 * b) + (a1 * b)  -->  (a0 + a1) * b\n");
		log("using a widened pre-adder (max(|a0|, |a1|) + 1 bits) to preserve exact\n");
		log("two's-complement / unsigned semantics and enable DSP48E1 pre-adder packing.\n");
		log("\n");
		log("    -max-width <n>\n");
		log("        Maximum operand width of candidate $mul cells (default: 8).\n");
		log("\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		int max_width = 8;
		size_t argidx;
		for (argidx = 1; argidx < args.size(); argidx++) {
			if (args[argidx] == "-max-width" && argidx + 1 < args.size()) {
				max_width = std::stoi(args[++argidx]);
				continue;
			}
			break;
		}
		extra_args(args, argidx, design);

		log_header(design, "Executing FACTOR_SHARED_MUL pass (max_width=%d).\n", max_width);
		int total_rewritten = 0;

		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);
			dict<RTLIL::SigSpec, MulInfo> mul_by_y;
			dict<RTLIL::SigBit, pool<RTLIL::Cell *>> bit_readers;
			pool<RTLIL::SigBit> output_bits;

			for (auto wire : module->wires()) {
				if (wire->port_output) {
					for (auto b : sigmap(wire))
						output_bits.insert(b);
				}
			}

			for (auto cell : module->cells()) {
				for (auto &conn : cell->connections()) {
					if (cell->input(conn.first)) {
						for (auto b : sigmap(conn.second))
							bit_readers[b].insert(cell);
					}
				}
			}

			auto has_only_consumer = [&](const RTLIL::SigSpec &sig, RTLIL::Cell *allowed) -> bool {
				for (auto b : sig) {
					if (output_bits.count(b))
						return false;
					auto it = bit_readers.find(b);
					if (it == bit_readers.end())
						continue;
					for (auto reader : it->second) {
						if (reader != allowed)
							return false;
					}
				}
				return true;
			};

			for (auto cell : module->selected_cells()) {
				if (cell->type != ID($mul))
					continue;
				int aw = cell->getParam(ID::A_WIDTH).as_int();
				int bw = cell->getParam(ID::B_WIDTH).as_int();
				bool asig = cell->getParam(ID::A_SIGNED).as_bool();
				bool bsig = cell->getParam(ID::B_SIGNED).as_bool();
				if (std::max(aw, bw) > max_width || asig != bsig)
					continue;
				MulInfo info;
				info.cell = cell;
				info.a = sigmap(cell->getPort(ID::A));
				info.b = sigmap(cell->getPort(ID::B));
				info.y = sigmap(cell->getPort(ID::Y));
				info.is_signed = asig;
				mul_by_y[info.y] = info;
			}

			pool<RTLIL::Cell *> used_muls;
			std::vector<RTLIL::Cell *> adds;
			for (auto cell : module->selected_cells()) {
				if (cell->type == ID($add))
					adds.push_back(cell);
			}

			int mod_rewritten = 0;
			for (auto add_cell : adds) {
				RTLIL::SigSpec add_a = sigmap(add_cell->getPort(ID::A));
				RTLIL::SigSpec add_b = sigmap(add_cell->getPort(ID::B));
				MulInfo m0, m1;
				if (!match_mul_output(mul_by_y, add_a, m0) ||
				    !match_mul_output(mul_by_y, add_b, m1))
					continue;
				if (m0.cell == m1.cell || m0.is_signed != m1.is_signed)
					continue;
				if (used_muls.count(m0.cell) || used_muls.count(m1.cell))
					continue;
				// Safety: never remove a $mul whose output is observed elsewhere.
				if (!has_only_consumer(m0.y, add_cell) || !has_only_consumer(m1.y, add_cell))
					continue;

				RTLIL::SigSpec shared, x0, x1;
				bool found = false;
				for (auto &p0 : std::vector<std::pair<RTLIL::SigSpec, RTLIL::SigSpec>>{{m0.a, m0.b}, {m0.b, m0.a}}) {
					for (auto &p1 : std::vector<std::pair<RTLIL::SigSpec, RTLIL::SigSpec>>{{m1.a, m1.b}, {m1.b, m1.a}}) {
						if (p0.second == p1.second && !p0.second.is_fully_const()) {
							x0 = p0.first;
							x1 = p1.first;
							shared = p0.second;
							found = true;
							break;
						}
					}
					if (found)
						break;
				}
				if (!found)
					continue;

				int sum_w = std::max(x0.size(), x1.size()) + 1;
				RTLIL::Wire *sum_w_wire = module->addWire(NEW_ID, sum_w);
				RTLIL::SigSpec sum_sig(sum_w_wire);
				RTLIL::SigSpec add_y = add_cell->getPort(ID::Y);

				module->addAdd(NEW_ID, x0, x1, sum_sig, m0.is_signed, add_cell->get_src_attribute());
				module->addMul(NEW_ID, sum_sig, shared, add_y, m0.is_signed, add_cell->get_src_attribute());

				used_muls.insert(m0.cell);
				used_muls.insert(m1.cell);
				module->remove(add_cell);
				module->remove(m0.cell);
				module->remove(m1.cell);
				mod_rewritten++;
			}

			if (mod_rewritten > 0) {
				log("  %s: rewrote %d shared-operand $mul pair(s).\n", log_id(module), mod_rewritten);
				total_rewritten += mod_rewritten;
			}
		}

		log("Total shared-operand $mul pairs factored: %d.\n", total_rewritten);
	}
} FactorSharedMulPass;

PRIVATE_NAMESPACE_END
