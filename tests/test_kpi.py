"""kpi.py (v0.31): defect staging and the report, no LLM."""
import sys
from pathlib import Path

S = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(S))
import kpi  # noqa: E402


def test_explicit_stage_wins_then_date_then_keywords():
    h2 = kpi.ts("2026-11-15T02:43:42+00:00")
    assert kpi.defect_stage("# PR\n- Stage: post-H2 (SIA)\n- Found: 2026-11-13 B14", None, h2)[0] == "post-H2"
    t = "# PR\n- Found: 2026-11-16 by T-13.6.sh\n"
    assert kpi.defect_stage(t, kpi.found_time(t), h2)[0] == "post-H2"
    t = "# PR\n| Found | 2026-11-13, B14 attended live run |\n"
    assert kpi.defect_stage(t, kpi.found_time(t), h2)[0] == "live"
    t = "# PR\n- Found: 2026-11-14 by the B11 integration run\n"
    assert kpi.defect_stage(t, kpi.found_time(t), h2)[0] == "integration"


def test_report_renders_from_a_minimal_collection():
    k = {"req": "REQ-X", "feature": "f", "state": "baselined", "title": "t",
         "lead_time_h": {"request_to_H1": 1.0, "H1_to_H2": 2.0, "request_to_H2": 3.0},
         "size": {"SYS": 2, "SWR": 3, "packages": 1},
         "effort": {"sessions_b": 4, "llm_visits": 5, "visit_budget": 80, "context_tokens_m": 1.0, "output_tokens_k": 2,
                    "usd_b": 3.0, "llm_hours_b": 0.5, "team_questions": 0},
         "system_pass": "1 of 2", "defects": [{"id": "PR-001", "stage": "live", "found": None, "title": "x", "by": ""}],
         "defects_by_stage": {"live": 1}, "escaped_H2": 0, "changes": {"total": 0, "fast": 0},
         "phase_b_steps": [{"step": "B5", "sessions": 4, "context": 1e6, "usd": 3, "llm_s": 1800, "wall_s": 3600,
                            "found": 1, "passed": 1}],
         "quality": {"implementation": {"tasks": 2, "first_time_right_pct": 50, "max_attempt": 2}},
         "system_tests": {"SYS-T-01": {"verdict": "PASS", "where": "B14 live"}}}
    m = kpi.md(k)
    assert "| Escaped H2 (found after the H2 approval) | 0 |" in m and "| SYS-T-01 | PASS | B14 live |" in m
    assert "| implementation | 2 | 50 % | 2 |" in m
