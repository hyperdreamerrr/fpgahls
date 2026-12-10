"""Offline regression tests: no model, compiler, network or EDA processes."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import main as agent_main
from agent import tools
from agent.knowledge import CORPUS, CORPUS_SHA256, enrich_task
from agent.llm import LLMResult, extract_blocks
from agent.process_trace import parse_process_trace
from agent.solution_evidence import write_solution_evidence
from agent.verification import inspect_self_test


def outlined_source():
    payload = {"schema": "process_trace_v1", "interface": "f returns an integer",
               "algorithm_steps": ["Return one"], "type_notes": "int result",
               "boundary_notes": "No array access", "optimization": "none",
               "risks": ["No official tests have run"]}
    return "/* PROCESS_TRACE_V1\n" + json.dumps(payload) + "\nEND_PROCESS_TRACE_V1 */\nint f() { return 1; }\n"


class TestRuntimeIntegration(unittest.TestCase):
    def test_corpus_identity_and_retrieval_provenance(self):
        self.assertEqual(hashlib.sha256(CORPUS.read_bytes()).hexdigest(), CORPUS_SHA256)
        description = "Compute the FFT using the fast Fourier transform butterflies."
        prompt, selection = enrich_task("EXACT TASK", description, "f")
        self.assertTrue(selection["references"])
        self.assertIn("EXACT TASK", prompt)
        rows = [json.loads(line) for line in CORPUS.read_text(encoding="utf-8").splitlines()]
        for ref in selection["references"]:
            self.assertIn(ref["text"], rows[ref["corpus_index"]]["text"])
            self.assertTrue(ref["url"].startswith("https://github.com/"))
            self.assertTrue(ref["license"])

    def test_unknown_operation_keeps_task_unchanged(self):
        prompt, selection = enrich_task("EXACT TASK", "Return a boolean flag.", "f")
        self.assertEqual(prompt, "EXACT TASK")
        self.assertEqual(selection["references"], [])

    def test_changed_corpus_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "fake.jsonl"
            p.write_text('{}\n', encoding="utf-8")
            with patch("agent.knowledge.CORPUS", p):
                with self.assertRaisesRegex(ValueError, "SHA256"):
                    enrich_task("task", "FFT", "f")

    def test_no_generic_success_text_is_treated_as_numeric_proof(self):
        for stdout in ("PASS\n", "All tests passed\n", 'HLS_AGENT_CHECK_V1 {"passed":true,"checks":0}'):
            self.assertIsNone(inspect_self_test(stdout, 0)["numerical_check"])

    def test_explicit_mismatch_is_retained_even_on_zero_exit(self):
        result = inspect_self_test('HLS_AGENT_CHECK_V1 {"passed":false,"checks":1}', 0)
        self.assertIs(result["numerical_check"], False)

    def test_valid_success_is_limited_to_self_test(self):
        result = inspect_self_test('HLS_AGENT_CHECK_V1 {"passed":true,"checks":3}', 0)
        self.assertIs(result["numerical_check"], True)
        self.assertFalse(result["general_correctness_verified"])

    def test_invalid_duplicate_and_contradictory_records_are_unknown(self):
        records = ['{"passed":true,"checks":1,"checks":2}',
                   '{"passed":1,"checks":1}',
                   '{"passed":true,"checks":NaN}',
                   '{"passed":true,"checks":true}']
        for record in records:
            self.assertIsNone(inspect_self_test('HLS_AGENT_CHECK_V1 ' + record, 0)["numerical_check"])
        line = 'HLS_AGENT_CHECK_V1 {"passed":true,"checks":1}'
        self.assertIsNone(inspect_self_test(line + '\n' + line, 0)["numerical_check"])
        self.assertIsNone(inspect_self_test(line, 1)["numerical_check"])

    def test_outline_survives_two_block_extraction(self):
        source = outlined_source()
        kernel, tb, _ = extract_blocks('```cpp\n' + source + '```\n```cpp\nint main(){return 0;}\n```', "f")
        self.assertEqual(parse_process_trace(kernel)["status"], "recorded_only")
        self.assertIn("int main", tb)
        self.assertIsNone(parse_process_trace(kernel)["semantic_checks_passed"])

    def test_source_bound_evidence_ignores_different_candidate(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            source = outlined_source()
            (p / "solution.cpp").write_text(source, encoding="utf-8", newline="\n")
            (p / "trace.jsonl").write_text(json.dumps({"tool": "selfcheck", "source_sha256": "other",
                                                      "stages": {"csim_run": {"rc": 0}},
                                                      "numerical_check": True}) + '\n', encoding="utf-8")
            record = write_solution_evidence(p / "solution.cpp", p / "trace.jsonl")
            self.assertEqual(record["numeric_status"], "unknown")
            self.assertEqual(record["evidence"]["tool_events"], [])
            self.assertEqual((p / "solution.cpp").read_text(encoding="utf-8"), source)

    def test_standalone_synthesis_does_not_mask_failed_testbench(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            source = outlined_source()
            sha = hashlib.sha256(source.encode()).hexdigest()
            (p / "solution.cpp").write_text(source, encoding="utf-8", newline="\n")
            events = [{"tool": "selfcheck", "source_sha256": sha,
                       "stages": {"csim_setup": {"rc": 1}}},
                      {"tool": "csynth", "source_sha256": sha, "rc": 0}]
            (p / "trace.jsonl").write_text('\n'.join(map(json.dumps, events)) + '\n', encoding="utf-8")
            record = write_solution_evidence(p / "solution.cpp", p / "trace.jsonl")
            self.assertIs(record["standalone_synthesis_observation"], True)
            self.assertIsNone(record["original_summary_preserved"]["pass_synth"])

    def test_actual_csim_path_rejects_reported_mismatch(self):
        with tempfile.TemporaryDirectory() as folder:
            hls = tools.HlsToolchain()
            hls.exe, hls.reason = "fake-vitis", ""
            def fake_run(cmd, cwd, timeout_s):
                if cmd[0] == "fake-vitis":
                    exe = Path(cwd) / tools.CSIM_EXE
                    exe.parent.mkdir(parents=True, exist_ok=True)
                    exe.write_text("fake", encoding="utf-8")
                    return 0, ""
                return 0, 'HLS_AGENT_CHECK_V1 {"passed":false,"checks":2}\n'
            with patch.object(hls, "_workdir", return_value=folder), \
                 patch.object(tools, "host_kernel_probe", return_value={"status": "ok", "rc": 0}), \
                 patch.object(tools, "_run", side_effect=fake_run):
                result = hls.csim("int f(){return 1;}", "int main(){return 0;}", "f")
            self.assertEqual(result["level"], 2)
            self.assertIs(result["numerical_check"], False)

    def test_main_entry_wires_retrieval_and_records_actual_final_source(self):
        class FakeLLM:
            max_tokens = 8192
            messages = []
            def describe(self):
                return {"backend": "test-fake"}
            def chat(self, messages, **kwargs):
                self.messages.append(messages)
                return LLMResult('```cpp\n' + outlined_source() +
                                 '```\n```cpp\nint main(){return 0;}\n```')
        class FakeHLS:
            available, exe, reason = True, "fake-tool", ""
            part, period_ns = "test-part", 5
            def __init__(self, **kwargs):
                pass
            def csim(self, *args, **kwargs):
                return {"level": 3, "env": "", "rc": 0, "log": "", "note": "fake check",
                        "stages": {"csim_setup": {"rc": 0}, "csim_run": {"rc": 0}},
                        "numerical_check": False,
                        "numerical_scope": "test-only"}
            def csynth(self, *args, **kwargs):
                return 0, "fake synthesis"
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            inp, out = p / "in", p / "out"
            inp.mkdir()
            (inp / "prompt.txt").write_text("FFT fast Fourier transform. Return one in this test fixture.", encoding="utf-8")
            (inp / "interface.txt").write_text("int f();", encoding="utf-8")
            (inp / "top.txt").write_text("f", encoding="utf-8")
            (inp / "forbidden_tb.cpp").write_text("NEVER INCLUDE THIS SECRET", encoding="utf-8")
            with patch.object(agent_main, "LLM", FakeLLM), \
                 patch.object(agent_main, "HlsToolchain", FakeHLS), \
                 patch.object(agent_main, "MAX_ROUNDS", 1), \
                 patch.object(agent_main, "CSYNTH_MODE", "always"):
                self.assertEqual(agent_main.main(["--input", str(inp), "--output", str(out)]), 0)
            delivered = (out / "solution.cpp").read_bytes()
            record = json.loads((out / "process_trace_record.json").read_text(encoding="utf-8"))
            self.assertEqual(record["plan"]["status"], "recorded_only")
            self.assertEqual(record["evidence"]["source_file_SHA256"], hashlib.sha256(delivered).hexdigest())
            self.assertIs(record["numeric_observation"], False)
            self.assertTrue(record["diagnostics"])
            self.assertIs(record["signature_observation"], True)
            messages = json.dumps(FakeLLM.messages)
            self.assertIn("Retrieved technical evidence", messages)
            self.assertIn("PROCESS_TRACE_V1", messages)
            self.assertNotIn("NEVER INCLUDE THIS SECRET", messages)


if __name__ == "__main__":
    unittest.main(verbosity=2)
