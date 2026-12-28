# OpenXC7 Lab — One-command workflow shortcuts
.PHONY: doctor paths audit dashboard metrics formal egglog spectral

doctor:
	python3 runner/lab_doctor.py

paths:
	python3 analysis/critical_path_report.py

audit:
	python3 analysis/dsp48e1_sta_audit.py

dashboard:
	python3 analysis/build_dashboard.py

metrics:
	python3 analysis/export_master_metrics.py

formal:
	uv run --no-project --with bitwuzla python3 tests/bitwuzla_verify_all.py
	uv run --no-project --with bitwuzla python3 tests/bitwuzla_csd_cmp_proof.py
	uv run --no-project --with bitwuzla python3 tests/bitwuzla_pop_csa_proof.py

egglog:
	uv run --no-project --with egglog python3 egglog_pass/rtlil_egglog_v4.py
	uv run --no-project --with egglog python3 egglog_pass/egglog_rtlil_v3_roundtrip.py

spectral:
	uv run --no-project --with numpy --with scipy python3 analysis/spectral_netlist_analyzer.py
	uv run --no-project --with numpy --with scipy python3 analysis/spectral_floorplan_eval.py
