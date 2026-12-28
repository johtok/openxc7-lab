/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab pass: pack_dsp_mreg_pipe
 *  Enables the internal DSP48E1 multiplier pipeline register (MREG=0 -> 1,
 *  CEM=1'b1, RSTM=rst) on accumulator DSP48E1 cells when the caller explicitly
 *  opts in to +1 cycle pipeline latency to break the unpipelined MREG=0 path!
 *
 *  Explicit latency-contract pass (NEVER enabled silently):
 *      pack_dsp_mreg_pipe -allow-plus1-latency
 *
 *  Build:
 *      yosys-config --build pack_dsp_mreg_pipe.so pack_dsp_mreg_pipe.cc
 */

#include "kernel/yosys.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct PackDspMregPipePass : public Pass {
	PackDspMregPipePass() : Pass("pack_dsp_mreg_pipe", "opt-in DSP48E1 MREG=0 -> 1 pipelining (+1 cycle latency, higher Fmax)") {}

	void help() override
	{
		log("\n    pack_dsp_mreg_pipe -allow-plus1-latency\n\n");
		log("Enables internal MREG=1 pipeline stage on DSP48E1 cells (requires explicit opt-in).\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		bool allow = false;
		size_t argidx;
		for (argidx = 1; argidx < args.size(); argidx++) {
			if (args[argidx] == "-allow-plus1-latency") {
				allow = true;
				continue;
			}
			break;
		}
		extra_args(args, argidx, design);
		log_header(design, "Executing PACK_DSP_MREG_PIPE pass (allow=%s).\n", allow ? "yes" : "no");

		if (!allow) {
			log("  Skipped: pass -allow-plus1-latency to opt in to +1 cycle DSP48E1 MREG latency.\n");
			return;
		}

		int total = 0;
		for (auto module : design->selected_modules()) {
			int mod_cnt = 0;
			for (auto cell : module->selected_cells()) {
				if (cell->type != ID(DSP48E1))
					continue;
				int mreg = cell->hasParam(ID(MREG)) ? cell->getParam(ID(MREG)).as_int() : 0;
				if (mreg != 0)
					continue;
				cell->setParam(ID(MREG), 1);
				if (cell->hasPort(ID(CEP)))
					cell->setPort(ID(CEM), cell->getPort(ID(CEP)));
				else
					cell->setPort(ID(CEM), RTLIL::State::S1);
				if (cell->hasPort(ID(RSTP)))
					cell->setPort(ID(RSTM), cell->getPort(ID(RSTP)));
				else
					cell->setPort(ID(RSTM), RTLIL::State::S0);
				mod_cnt++;
			}
			if (mod_cnt > 0) {
				log("  %s: enabled MREG=1 on %d DSP48E1 cell(s) (+1 cycle latency).\n",
				    log_id(module), mod_cnt);
				total += mod_cnt;
			}
		}

		log("Total DSP48E1 cells pipelined (MREG=0 -> 1): %d.\n", total);
	}
} PackDspMregPipePass;

PRIVATE_NAMESPACE_END
