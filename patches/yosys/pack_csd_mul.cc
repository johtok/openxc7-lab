/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab pass: pack_csd_mul
 *  Replaces constant-operand $mul cells with minimal Canonic-Signed-Digit (CSD)
 *  shift-add / shift-sub trees (0 DSP48E1, 0 $mul!):
 *    - Handles exact power-of-2, zero, one, and any signed/unsigned constant
 *      whose CSD representation has <= 3 non-zero terms (e.g., 3, 5, 6, 7, 9,
 *      10, 12, 14, 15, 17, 18, 20, 24, 31, 33, -1, -2, -3, -5, -7, -9, ...).
 *    - Also supports -max-terms <N> (default 3).
 *
 *  Build:
 *      yosys-config --build pack_csd_mul.so pack_csd_mul.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"
#include <cmath>
#include <vector>

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct CsdTerm {
	int shift;
	int sign; // +1 or -1
};

static std::vector<CsdTerm> to_csd(int64_t val)
{
	std::vector<CsdTerm> terms;
	if (val == 0)
		return terms;
	bool neg = (val < 0);
	uint64_t x = neg ? (uint64_t)(-val) : (uint64_t)val;
	int bit = 0;
	while (x > 0 && bit < 62) {
		if (x & 1) {
			if (x & 2) {
				terms.push_back({bit, neg ? +1 : -1});
				x += 1;
			} else {
				terms.push_back({bit, neg ? -1 : +1});
			}
		}
		x >>= 1;
		bit++;
	}
	return terms;
}

static RTLIL::SigSpec make_shifted(RTLIL::Module *mod, const RTLIL::SigSpec &x, int shift, int yw, bool x_signed)
{
	RTLIL::SigSpec ext = x;
	if (x_signed)
		ext.extend_u0(yw, true);
	else
		ext.extend_u0(yw, false);
	if (shift <= 0)
		return ext;
	if (shift >= yw)
		return RTLIL::SigSpec(RTLIL::State::S0, yw);
	RTLIL::SigSpec res(RTLIL::State::S0, shift);
	res.append(ext.extract(0, yw - shift));
	return res;
}

struct PackCsdMulPass : public Pass {
	PackCsdMulPass() : Pass("pack_csd_mul", "replace constant $mul with <=3-term CSD shift-add/sub trees (0 DSP48E1)") {}

	void help() override
	{
		log("\n    pack_csd_mul [-max-terms N]\n\n");
		log("Replaces constant-operand $mul cells with exact CSD shift-add/sub trees (default max-terms=3).\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		int max_terms = 3;
		size_t argidx;
		for (argidx = 1; argidx < args.size(); argidx++) {
			if (args[argidx] == "-max-terms" && argidx + 1 < args.size()) {
				max_terms = std::stoi(args[++argidx]);
				continue;
			}
			break;
		}
		extra_args(args, argidx, design);
		log_header(design, "Executing PACK_CSD_MUL pass (max-terms=%d).\n", max_terms);

		int total = 0;
		for (auto module : design->selected_modules()) {
			std::vector<RTLIL::Cell *> to_remove;
			int mod_cnt = 0;

			for (auto cell : module->selected_cells()) {
				if (cell->type != ID($mul))
					continue;
				int yw = cell->getParam(ID::Y_WIDTH).as_int();
				if (yw < 2 || yw > 32)
					continue;

				RTLIL::SigSpec A = cell->getPort(ID::A);
				RTLIL::SigSpec B = cell->getPort(ID::B);
				bool sa = cell->getParam(ID::A_SIGNED).as_bool();
				bool sb = cell->getParam(ID::B_SIGNED).as_bool();

				RTLIL::SigSpec x_sig;
				bool x_signed = false;
				int64_t cval = 0;
				if (B.is_fully_const() && !A.is_fully_const() && B.size() <= 32) {
					cval = sb ? B.as_const().as_int(true) : (int64_t)(uint64_t)B.as_const().as_int(false);
					x_sig = A; x_signed = sa;
				} else if (A.is_fully_const() && !B.is_fully_const() && A.size() <= 32) {
					cval = sa ? A.as_const().as_int(true) : (int64_t)(uint64_t)A.as_const().as_int(false);
					x_sig = B; x_signed = sb;
				} else {
					continue;
				}

				auto terms = to_csd(cval);
				if ((int)terms.size() > max_terms)
					continue;

				RTLIL::SigSpec Y = cell->getPort(ID::Y);
				if (terms.empty()) {
					module->connect(Y, RTLIL::SigSpec(RTLIL::State::S0, yw));
				} else {
					// Initialize accumulator with first term (negate if sign < 0)
					RTLIL::SigSpec acc = make_shifted(module, x_sig, terms[0].shift, yw, x_signed);
					if (terms[0].sign < 0) {
						RTLIL::Wire *neg_w = module->addWire(NEW_ID, yw);
						RTLIL::Cell *nc = module->addCell(NEW_ID, ID($neg));
						nc->setParam(ID::A_SIGNED, 0);
						nc->setParam(ID::A_WIDTH, yw);
						nc->setParam(ID::Y_WIDTH, yw);
						nc->setPort(ID::A, acc);
						nc->setPort(ID::Y, neg_w);
						acc = neg_w;
					}
					for (size_t i = 1; i < terms.size(); i++) {
						RTLIL::SigSpec t_sig = make_shifted(module, x_sig, terms[i].shift, yw, x_signed);
						RTLIL::Wire *nw = module->addWire(NEW_ID, yw);
						RTLIL::Cell *op = module->addCell(NEW_ID, terms[i].sign > 0 ? ID($add) : ID($sub));
						op->setParam(ID::A_SIGNED, 0);
						op->setParam(ID::B_SIGNED, 0);
						op->setParam(ID::A_WIDTH, yw);
						op->setParam(ID::B_WIDTH, yw);
						op->setParam(ID::Y_WIDTH, yw);
						op->setPort(ID::A, acc);
						op->setPort(ID::B, t_sig);
						op->setPort(ID::Y, nw);
						acc = nw;
					}
					module->connect(Y, acc);
				}

				to_remove.push_back(cell);
				mod_cnt++;
			}

			for (auto *c : to_remove)
				module->remove(c);
			if (mod_cnt > 0) {
				log("  %s: replaced %d constant $mul cell(s) with CSD shift-add/sub (0 DSP48E1).\n",
				    log_id(module), mod_cnt);
				total += mod_cnt;
			}
		}

		log("Total constant $mul cells lowered to CSD: %d.\n", total);
	}
} PackCsdMulPass;

PRIVATE_NAMESPACE_END
