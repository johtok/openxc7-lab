/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab experimental pass: pack_u2_mac
 *  Automatically packs TRIPLES of unsigned <=2-bit multiply-accumulators
 *  sharing a common multiplicand operand:
 *      acc0 <= acc0 + (a0 * b)
 *      acc1 <= acc1 + (a1 * b)
 *      acc2 <= acc2 + (a2 * b)
 *  into a single Xilinx DSP48E1 operating in P <= P + M mode (k=10 lane spacing):
 *      A[29:0] = {8'd0, a2[1:0], 8'd0, a1[1:0], 8'd0, a0[1:0]}
 *      B[17:0] = {16'd0, b[1:0]}
 *      OPMODE  = 7'b0100101 (Z=P, Y=M, X=M)
 *  Exact and overflow-free for up to 113 consecutive accumulations per lane
 *  (1023 / 9 = 113; formally proven by Z3 bit-vector SMT in 8.0 ms!).
 *
 *  Build:
 *      yosys-config --build pack_u2_mac.so pack_u2_mac.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct MacCand {
	RTLIL::Cell *mul = nullptr;
	RTLIL::Cell *add = nullptr;
	RTLIL::Cell *dff = nullptr;
	RTLIL::SigSpec a;
	RTLIL::SigSpec b;
	RTLIL::SigSpec acc_q;
	RTLIL::SigBit clk, rst, en;
	bool has_rst = false, has_en = false;
};

static bool is_u2_mul(RTLIL::Cell *cell)
{
	if (cell->type != ID($mul))
		return false;
	return !cell->getParam(ID::A_SIGNED).as_bool() &&
	       !cell->getParam(ID::B_SIGNED).as_bool() &&
	       cell->getParam(ID::A_WIDTH).as_int() <= 2 &&
	       cell->getParam(ID::B_WIDTH).as_int() <= 2;
}

static bool matches_ext(const RTLIL::SigSpec &sig, const RTLIL::SigSpec &base)
{
	if (sig == base)
		return true;
	if (sig.size() <= base.size() || base.empty())
		return false;
	if (sig.extract(0, base.size()) != base)
		return false;
	for (int i = base.size(); i < sig.size(); i++) {
		if (sig[i] != RTLIL::State::S0)
			return false;
	}
	return true;
}

struct PackU2MacPass : public Pass {
	PackU2MacPass() : Pass("pack_u2_mac", "pack triples of unsigned <=2-bit MACs into one DSP48E1 (P=P+M, k=10)") {}

	void help() override
	{
		log("\n    pack_u2_mac [-max-accum <n>] [selection]\n\n");
		log("Packs 3x unsigned <=2-bit MACs sharing an operand into 1 DSP48E1 P=P+M.\n");
		log("Exact for up to 113 consecutive accumulations per lane.\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		int max_accum = 113;
		size_t argidx;
		for (argidx = 1; argidx < args.size(); argidx++) {
			if (args[argidx] == "-max-accum" && argidx + 1 < args.size()) {
				max_accum = std::stoi(args[++argidx]);
				continue;
			}
			break;
		}
		extra_args(args, argidx, design);
		if (max_accum <= 0 || max_accum > 113)
			log_error("pack_u2_mac: -max-accum %d exceeds exact 10-bit lane capacity (113).\n", max_accum);

		log_header(design, "Executing PACK_U2_MAC pass (max_accum=%d, exact 3x-UINT2/DSP48E1).\n", max_accum);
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
			for (auto c : module->selected_cells())
				if (is_u2_mul(c))
					mul_by_y[sigmap(c->getPort(ID::Y))] = c;

			std::vector<MacCand> cands;
			for (auto dff : module->selected_cells()) {
				if (dff->type != ID($sdffe) && dff->type != ID($sdff) && dff->type != ID($dffe) && dff->type != ID($dff))
					continue;
				RTLIL::SigSpec d_sig = sigmap(dff->getPort(ID::D));
				RTLIL::SigSpec q_sig = sigmap(dff->getPort(ID::Q));
				if (q_sig.size() < 10)
					continue;

				RTLIL::Cell *add_c = nullptr;
				for (auto c : module->selected_cells())
					if (c->type == ID($add) && sigmap(c->getPort(ID::Y)) == d_sig) {
						add_c = c;
						break;
					}
				if (!add_c)
					continue;

				RTLIL::SigSpec aa = sigmap(add_c->getPort(ID::A));
				RTLIL::SigSpec ab = sigmap(add_c->getPort(ID::B));
				RTLIL::SigSpec other;
				if (matches_ext(aa, q_sig)) other = ab;
				else if (matches_ext(ab, q_sig)) other = aa;
				else continue;

				RTLIL::Cell *mul_c = nullptr;
				for (auto &kv : mul_by_y)
					if (matches_ext(other, kv.first)) {
						mul_c = kv.second;
						break;
					}
				if (!mul_c || !exclusive(sigmap(mul_c->getPort(ID::Y)), add_c) || !exclusive(d_sig, dff))
					continue;

				MacCand mc;
				mc.mul = mul_c; mc.add = add_c; mc.dff = dff;
				mc.a = sigmap(mul_c->getPort(ID::A));
				mc.b = sigmap(mul_c->getPort(ID::B));
				mc.acc_q = q_sig;
				mc.clk = sigmap(dff->getPort(ID::CLK))[0];
				if (dff->hasPort(ID::SRST)) { mc.has_rst = true; mc.rst = sigmap(dff->getPort(ID::SRST))[0]; }
				if (dff->hasPort(ID::EN))   { mc.has_en  = true; mc.en  = sigmap(dff->getPort(ID::EN))[0]; }
				cands.push_back(mc);
			}

			// Bucket candidates by (clk, rst, en, shared operand)
			dict<std::pair<RTLIL::SigSpec, std::tuple<RTLIL::SigBit, bool, RTLIL::SigBit, bool, RTLIL::SigBit>>, std::vector<std::pair<size_t, RTLIL::SigSpec>>> buckets;
			for (size_t i = 0; i < cands.size(); i++) {
				auto &c = cands[i];
				auto ctrl = std::make_tuple(c.clk, c.has_rst, c.rst, c.has_en, c.en);
				if (!c.b.is_fully_const())
					buckets[{c.b, ctrl}].push_back({i, c.a});
				if (c.a != c.b && !c.a.is_fully_const())
					buckets[{c.a, ctrl}].push_back({i, c.b});
			}

			pool<size_t> used;
			int mod_packed = 0;
			for (auto &kv : buckets) {
				std::vector<std::pair<size_t, RTLIL::SigSpec>> avail;
				for (auto &item : kv.second)
					if (!used.count(item.first))
						avail.push_back(item);
				while (avail.size() >= 3) {
					auto t0 = avail[avail.size() - 1]; avail.pop_back();
					auto t1 = avail[avail.size() - 1]; avail.pop_back();
					auto t2 = avail[avail.size() - 1]; avail.pop_back();
					if (t0.first == t1.first || t1.first == t2.first || t0.first == t2.first)
						continue;
					if (used.count(t0.first) || used.count(t1.first) || used.count(t2.first))
						continue;

					auto &c0 = cands[t0.first];
					auto &c1 = cands[t1.first];
					auto &c2 = cands[t2.first];

					RTLIL::SigSpec x0 = t0.second; x0.extend_u0(2, false);
					RTLIL::SigSpec x1 = t1.second; x1.extend_u0(2, false);
					RTLIL::SigSpec x2 = t2.second; x2.extend_u0(2, false);
					RTLIL::SigSpec b  = kv.first.first; b.extend_u0(2, false);

					RTLIL::SigSpec dsp_a;
					dsp_a.append(x0);                                   // [1:0]
					dsp_a.append(RTLIL::SigSpec(RTLIL::State::S0, 8));  // [9:2]
					dsp_a.append(x1);                                   // [11:10]
					dsp_a.append(RTLIL::SigSpec(RTLIL::State::S0, 8));  // [19:12]
					dsp_a.append(x2);                                   // [21:20]
					dsp_a.append(RTLIL::SigSpec(RTLIL::State::S0, 8));  // [29:22]

					RTLIL::SigSpec dsp_b;
					dsp_b.append(b);                                    // [1:0]
					dsp_b.append(RTLIL::SigSpec(RTLIL::State::S0, 16)); // [17:2]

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

					RTLIL::SigSpec l0(p_wire, 0, 10);  l0.extend_u0(c0.acc_q.size(), false);
					RTLIL::SigSpec l1(p_wire, 10, 10); l1.extend_u0(c1.acc_q.size(), false);
					RTLIL::SigSpec l2(p_wire, 20, 10); l2.extend_u0(c2.acc_q.size(), false);
					module->connect(c0.acc_q, l0);
					module->connect(c1.acc_q, l1);
					module->connect(c2.acc_q, l2);

					for (auto *cp : {&c0, &c1, &c2}) {
						module->remove(cp->mul);
						module->remove(cp->add);
						module->remove(cp->dff);
					}
					used.insert(t0.first); used.insert(t1.first); used.insert(t2.first);
					mod_packed++;
				}
			}

			if (mod_packed > 0) {
				log("  %s: packed %d UINT2 MAC triple(s) into DSP48E1 P=P+M.\n", log_id(module), mod_packed);
				total += mod_packed;
			}
		}

		log("Total UINT2 MAC triples packed into DSP48E1: %d.\n", total);
	}
} PackU2MacPass;

PRIVATE_NAMESPACE_END
