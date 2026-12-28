/*
 *  yosys -- Yosys Open SYnthesis Suite
 *
 *  OpenXC7 Lab pass: split_fanout
 *  Automatically replicates high-fanout register bits ($dff/$sdff/$dffe/$sdffe)
 *  so no single FF Q-output drives more than `-max <n>` cell inputs.
 *  Targets high-throughput BNN / systolic broadcast nets (e.g., x_bits[63:0]
 *  driving 192x LUT6 pop6 arrays on XC7Z010).
 *
 *  Build:
 *      yosys-config --build split_fanout.so split_fanout.cc
 */

#include "kernel/yosys.h"
#include "kernel/sigtools.h"

USING_YOSYS_NAMESPACE
PRIVATE_NAMESPACE_BEGIN

struct SplitFanoutPass : public Pass {
	SplitFanoutPass() : Pass("split_fanout", "replicate high-fanout flip-flops into balanced copies") {}

	void help() override
	{
		log("\n    split_fanout [-max <n>] [selection]\n\n");
		log("Replicates single-bit/bus FFs whose output bits exceed fanout <n>.\n\n");
	}

	void execute(std::vector<std::string> args, RTLIL::Design *design) override
	{
		int max_fo = 32;
		size_t argidx;
		for (argidx = 1; argidx < args.size(); argidx++) {
			if (args[argidx] == "-max" && argidx + 1 < args.size()) {
				max_fo = std::stoi(args[++argidx]);
				continue;
			}
			break;
		}
		extra_args(args, argidx, design);
		if (max_fo < 2)
			log_error("split_fanout: -max must be >= 2.\n");

		log_header(design, "Executing SPLIT_FANOUT pass (max_fanout=%d).\n", max_fo);
		int total_clones = 0;

		for (auto module : design->selected_modules()) {
			SigMap sigmap(module);
			// Map each SigBit -> list of (cell*, port_id, bit_index_in_port)
			dict<RTLIL::SigBit, std::vector<std::tuple<RTLIL::Cell *, RTLIL::IdString, int>>> readers;
			for (auto cell : module->cells()) {
				for (auto &conn : cell->connections()) {
					if (!cell->input(conn.first))
						continue;
					RTLIL::SigSpec rhs = sigmap(conn.second);
					for (int i = 0; i < rhs.size(); i++)
						readers[rhs[i]].push_back(std::make_tuple(cell, conn.first, i));
				}
			}

			int mod_clones = 0;
			std::vector<RTLIL::Cell *> ff_cells;
			for (auto cell : module->selected_cells()) {
				if (cell->type == ID($dff) || cell->type == ID($dffe) ||
				    cell->type == ID($sdff) || cell->type == ID($sdffe))
					ff_cells.push_back(cell);
			}

			for (auto ff : ff_cells) {
				RTLIL::SigSpec q_sig = sigmap(ff->getPort(ID::Q));
				int max_bit_fo = 0;
				for (auto b : q_sig) {
					auto it = readers.find(b);
					if (it != readers.end())
						max_bit_fo = std::max(max_bit_fo, static_cast<int>(it->second.size()));
				}
				if (max_bit_fo <= max_fo)
					continue;

				int n_copies = (max_bit_fo + max_fo - 1) / max_fo;
				// Cap replicas at 8 per FF to prevent excessive bloat
				n_copies = std::min(n_copies, 8);
				if (n_copies <= 1)
					continue;

				std::vector<RTLIL::SigSpec> q_replicas;
				q_replicas.push_back(ff->getPort(ID::Q));
				for (int r = 1; r < n_copies; r++) {
					RTLIL::Wire *qw = module->addWire(NEW_ID, q_sig.size());
					RTLIL::Cell *cl = module->addCell(NEW_ID, ff->type);
					cl->parameters = ff->parameters;
					for (auto &conn : ff->connections()) {
						if (conn.first == ID::Q)
							cl->setPort(ID::Q, qw);
						else
							cl->setPort(conn.first, conn.second);
					}
					q_replicas.push_back(RTLIL::SigSpec(qw));
					mod_clones++;
				}

				// Round-robin distribute each high-fanout bit's readers across replicas
				for (int bi = 0; bi < q_sig.size(); bi++) {
					auto it = readers.find(q_sig[bi]);
					if (it == readers.end())
						continue;
					auto &uses = it->second;
					if (static_cast<int>(uses.size()) <= max_fo)
						continue;
					for (size_t u = 0; u < uses.size(); u++) {
						int rep = u % n_copies;
						if (rep == 0)
							continue;
						RTLIL::Cell *c;
						RTLIL::IdString pid;
						int idx;
						std::tie(c, pid, idx) = uses[u];
						RTLIL::SigSpec cur = c->getPort(pid);
						if (idx < cur.size()) {
							cur[idx] = q_replicas[rep][bi];
							c->setPort(pid, cur);
						}
					}
				}
			}

			if (mod_clones > 0) {
				log("  %s: added %d FF replica(s) (max_fo=%d).\n", log_id(module), mod_clones, max_fo);
				total_clones += mod_clones;
			}
		}

		log("Total FF replicas inserted: %d.\n", total_clones);
	}
} SplitFanoutPass;

PRIVATE_NAMESPACE_END
