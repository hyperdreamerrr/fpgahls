"""Public solution outline and independent observation sidecar; never runs tools."""
import hashlib
import json
from pathlib import Path
import re

VERSION = 'process_trace_v1'
REVISION = 'runtime_process_trace_r3'
START = '/* PROCESS_TRACE_V1'
END = 'END_PROCESS_TRACE_V1 */'
MAX_TRACE_BYTES = 2048
FIELDS = {'schema', 'interface', 'algorithm_steps', 'type_notes', 'boundary_notes', 'optimization', 'risks'}
TEMPLATE_VALUES = frozenset({
    'top and input/output roles', 'up to four brief algorithm steps',
    'pointer/array levels and expression/intermediate types',
    'loop bounds and output write coverage', 'one justified strategy or none',
    'unresolved assumption or unknown',
})






def _unique_keys(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError('Duplicate JSON key: '+k)
        result[k]=v
    return result


def _reject_constant(value):
    raise ValueError('Non-finite JSON constant: '+value)


def _validate_payload(payload):
    if not isinstance(payload,dict) or set(payload)!=FIELDS or payload.get('schema')!=VERSION:
        raise ValueError('Invalid trace schema or fields')
    for key in ['interface','type_notes','boundary_notes','optimization']:
        value=payload[key]
        if not isinstance(value,str) or not value.strip() or len(value)>240:
            raise ValueError('Invalid short string: '+key)
    for key,minimum,maximum in [('algorithm_steps',1,4),('risks',0,3)]:
        value=payload[key]
        if not isinstance(value,list) or not minimum<=len(value)<=maximum:
            raise ValueError('Invalid list length: '+key)
        if any(not isinstance(s,str) or not s.strip() or len(s)>240 for s in value):
            raise ValueError('Invalid list item: '+key)
    values=[payload[key] for key in ['interface','type_notes','boundary_notes','optimization']]
    values+=payload['algorithm_steps']+payload['risks']
    normalized=lambda value:' '.join(value.casefold().split())
    if any(normalized(value) in TEMPLATE_VALUES for value in values):
        raise ValueError('Unfilled schema-example placeholder in trace values')
    if sum(len(value.split()) for value in values)>120:
        raise ValueError('Trace values exceed 120-word limit')
    text=json.dumps(payload,ensure_ascii=False)
    if any(token in text for token in ['/*','*/','OUTPUT_CODE','PROCESS_TRACE_V1']):
        raise ValueError('Reserved delimiter in trace value')


def parse_process_trace(source):
    """Return missing/invalid/recorded_only. Never execute, repair or strip source."""
    if not isinstance(source,str):raise TypeError('source must be the exact saved C++ text')
    identity=hashlib.sha256(source.encode('utf-8')).hexdigest()
    base={'schema':VERSION,'source_SHA256':identity,'semantic_checks_passed':None,
          'model_report_is_not_verification':True,'source_modified':False}
    if START not in source:
        return dict(base,status='missing',payload=None,diagnostic='No process trace comment recorded')
    try:
        if source.count(START)!=1 or source.count(END)!=1:
            raise ValueError('Missing or duplicate trace delimiters')
        match=re.match(r'\A\s*'+re.escape(START)+r'\s*\n(.*?)\n'+re.escape(END),source,re.S)
        if match is None:raise ValueError('Trace must be the first C++ comment with exact delimiters')
        if len(match.group(0).encode('utf-8'))>MAX_TRACE_BYTES:raise ValueError('Trace comment exceeds byte limit')
        payload=json.loads(match.group(1),object_pairs_hook=_unique_keys,parse_constant=_reject_constant)
        _validate_payload(payload)
        return dict(base,status='recorded_only',payload=payload,diagnostic=None,
                    comment_SHA256=hashlib.sha256(match.group(0).encode()).hexdigest())
    except (ValueError,TypeError,RecursionError) as exc:
        return dict(base,status='invalid',payload=None,diagnostic=str(exc))


def build_trace_record(source, *, stage_summary=None, evidence=None):
    """Attach existing observations, without rejudging or treating an outline as proof."""
    if stage_summary is not None and not isinstance(stage_summary,dict):
        raise TypeError('Stage summary must be a JSON object or None')
    if evidence is not None and not isinstance(evidence,dict):
        raise TypeError('Evidence must be a JSON object or None')
    trace=parse_process_trace(source)
    summary=dict(stage_summary or {})
    if 'source_sha256' in summary and summary['source_sha256']!=trace['source_SHA256']:
        raise ValueError('Stage summary belongs to a different source')
    observations=dict(evidence or {})
    if 'source_file_SHA256' in observations and observations['source_file_SHA256']!=trace['source_SHA256']:
        raise ValueError('Evidence belongs to a different source')
    stages={};blocked=False
    for key in ['pass_parse','pass_compile','pass_tb','pass_synth']:
        value=summary.get(key)
        if value is not None and type(value) is not bool:raise ValueError('Stage flags must be bool or null')
        if blocked and value is True:raise ValueError('Inconsistent stage ordering')
        stages[key]='not_entered' if blocked else 'unknown' if value is None else 'original_rule_completed' if value else 'failed'
        if key=='pass_tb' and value is True:stages[key]='process_completed'
        if value is False:blocked=True
    numerical=summary.get('numerical_check')
    if numerical is not None and type(numerical) is not bool:raise ValueError('Numeric observation must be bool or null')
    numeric_status='unknown' if numerical is None else 'passed_provided_check' if numerical else 'failed_provided_check'
    diagnostics=[]
    if numerical is False and (summary.get('pass_tb') is True or summary.get('pass_synth') is True):
        diagnostics.append('Numeric check failed despite process or synthesis completion; original flags retained')
    return {'schema':'process_trace_record_v2','revision':REVISION,'plan':trace,'observed_stage_status':stages,
            'original_summary_preserved':summary,'numeric_observation':numerical,
            'numeric_status':numeric_status,'diagnostics':diagnostics,
            'numeric_scope':summary.get('numerical_scope','unestablished'),
            'numeric_observation_is_not_general_correctness_proof':True,
            'plan_code_consistency_checked':False,
            'evidence':observations,'evidence_audit_status':'not_independently_audited_by_this_adapter',
            'trace_failure_does_not_replace_original_judge':True,
            'new_model_HLS_native_calls':0,'source_modified':False}


def write_trace_record(path, record):
    """Exclusive sidecar write; retain raw response/source and existing summaries."""
    with Path(path).open('x',encoding='utf-8',newline='\n') as f:
        json.dump(record,f,ensure_ascii=False,indent=2);f.write('\n')


def guidance():
    return """Keep exactly the two required C++ blocks: kernel first, self-test second.
At the start of the FIRST block only, include a concise public implementation outline
as one C-style comment. It is a model report, not evidence of tool success or private reasoning.
Fill this schema with actual interface roles, algorithm steps, types and loop bounds:
/* PROCESS_TRACE_V1
{"schema":"process_trace_v1","interface":"","algorithm_steps":[""],"type_notes":"","boundary_notes":"","optimization":"","risks":[]}
END_PROCESS_TRACE_V1 */
Keep all seven keys. algorithm_steps contains 1-4 strings; risks contains 0-3 strings.
Each string is at most 240 characters. All values together use at most 120 words;
the comment uses at most 2048 UTF-8 bytes. State unknown facts as unknown and list
the unresolved assumptions in risks. Do not copy example placeholders or include
comment delimiters inside JSON values. Never claim compilation or correctness was
verified. Preserve the supplied interface and semantics. Use the remaining output
budget for COMPLETE code in both blocks. Do not add an extra block or output file."""
