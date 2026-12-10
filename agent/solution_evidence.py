"""Bind the final delivered source to existing tool observations and its outline."""
import hashlib
import json
import os
from pathlib import Path
from .process_trace import build_trace_record


def write_solution_evidence(source_path, trace_path):
    source_path, trace_path = Path(source_path), Path(trace_path)
    raw = source_path.read_bytes()
    source = raw.decode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    summary = {"source_sha256": digest}
    matched = []
    standalone_synthesis = None
    signature_observation = None
    for line in trace_path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if event.get("source_sha256") != digest:
            continue
        matched.append(event)
        if event.get("tool") == "signature" and type(event.get("ok")) is bool:
            signature_observation = event["ok"]
        if event.get("tool") == "selfcheck":
            # Only actual staged tool observations establish these flags.
            stages = event.get("stages") or {}
            for stage, flag in (("csim_setup", "pass_compile"),
                                ("csim_run", "pass_tb")):
                rc = stages.get(stage, {}).get("rc")
                if type(rc) is int:
                    summary[flag] = (None if rc < 0 or (stage == "csim_setup" and rc == 124)
                                     else rc == 0)
            summary["numerical_check"] = event.get("numerical_check")
            summary["numerical_scope"] = event.get("numerical_scope", "unestablished")
        if event.get("tool") == "csynth" and type(event.get("rc")) is int:
            # Negative rc denotes environment failure, not a design verdict.
            summary["pass_synth"] = (None if event["rc"] < 0 else event["rc"] == 0)
            standalone_synthesis = summary["pass_synth"]
    # Some existing branches synthesize the kernel even if the self-written TB
    # cannot compile. Keep that observation separate from a sequential pass.
    if any(summary.get(key) is False for key in ("pass_compile", "pass_tb")):
        summary["pass_synth"] = None
    record = build_trace_record(source, stage_summary=summary,
                                evidence={"source_file_SHA256": digest,
                                          "tool_events": matched,
                                          "trace_file_SHA256": hashlib.sha256(
                                              trace_path.read_bytes()).hexdigest()})
    dest = source_path.parent / "process_trace_record.json"
    record["standalone_synthesis_observation"] = standalone_synthesis
    record["signature_observation"] = signature_observation
    tmp = dest.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(record, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, dest)
    return record
