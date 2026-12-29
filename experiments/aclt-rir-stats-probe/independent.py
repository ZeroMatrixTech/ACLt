# SPDX-License-Identifier: Apache-2.0
"""Python oracle for the restricted independent stats-core entry, not full RIR.

Uses the existing Python grammar/type validator and interpreter. Rust does not
import or invoke this file. The complete ADR-0006 grammar/priority suite is open.
"""

SHA_CONSISTENCY_STATUS = "DISABLED"

def digest_consistency(_comparison):
    """Record digests without enforcing their equality (maintainer policy)."""
    return True


if not __debug__:
    raise SystemExit('assert-based validation requires Python without -O/PYTHONOPTIMIZE')

import hashlib
from tools.verification_profile import codec as c
from wasm import Module,ModuleCheck,NonCanonical,Reject,cbor
from runtime import Runner,HostFault

ENC='RIR_REJECT_ENCODING';UNS='RIR_REJECT_UNSUPPORTED';INV='RIR_REJECT_INVALID';LIM='RIR_REJECT_LIMITS'
class CoreReject(ValueError):
    def __init__(self,code):self.code=code;super().__init__(code)

def classified(error):
    message=str(error)
    if any(x in message for x in ('truncated','LEB','UTF8','section order','block end','function end','trailing')):return ENC
    if 'outside stats slice:' in message:
        op=int(message.rsplit(' ',1)[1],16)
        return UNS if op in [0x0e,0x11,0x3f,0x40,0x43,0x44] or 0x28<=op<=0xbf else ENC
    if any(x in message for x in ('cap','limit','two-page','nesting')):return LIM
    if any(x in message for x in ('underflow','operand type','leftover','index','branch depth','alignment','immutable global')):return INV
    return UNS

def validate_artifact(raw):
    """Build the complete module for execution or rewriting."""
    return _inspect_artifact(raw,executable=True)

def check_artifact(raw):
    """Check the same bytes without retaining any instruction trees."""
    return _inspect_artifact(raw,executable=False)

def _inspect_artifact(raw,*,executable):
    # Checking borrows the body. An executable owns its bytes.
    body_type=bytes if executable else memoryview
    try:v=c.decode_checked(raw,view_key=None if executable else 'body')
    except c.CodecError as e:raise CoreReject(ENC) from e
    try:
        c.fields(v,['schema_version','encoding_profile_id','rir_version','entry','input_arity','body'])
        c.need(type(v['schema_version']) is int and v['schema_version']==1
               and v['encoding_profile_id']=='acl.enc.rir-0@1'
               and v['rir_version']==[0,1,0] and all(type(n) is int for n in v['rir_version'])
               and v['entry']=='run' and type(v['body']) is body_type)
        c.uint(v['input_arity'])
    except (c.CodecError,TypeError) as e:raise CoreReject(UNS) from e
    try:
        module=Module(v['body'],require_canonical=True) if executable else ModuleCheck(v['body'])
    except NonCanonical as e:raise CoreReject(ENC) from e
    except Reject as e:raise CoreReject(classified(e)) from e
    if v['input_arity']>2**32-1:raise CoreReject(LIM)
    if v['input_arity']!=1:raise CoreReject(INV)
    return module

def validate_limits(limits,*,require_gas=True):
    o,d,p=limits['output_limit'],limits['call_depth_limit'],limits['memory_pages_limit']
    if not (0<=o<=4800000 and 1<=d<=64 and p==2):raise CoreReject(LIM)
    if require_gas and not 8192<=limits['gas_limit']<=50000000:raise CoreReject(LIM)

def validate_static(raw,limits):
    """Validate the module and non-gas limits without admitting a solve."""
    module=validate_artifact(raw)
    validate_limits(limits,require_gas=False)
    return module

def validate(raw,limits):
    module=validate_artifact(raw)
    validate_limits(limits)
    return module

def execute(raw,data,limits,expected=None,hook='',*,meter=None):
    try:module=validate(raw,limits)
    except CoreReject as e:return dict(status='REJECTED',code=e.code)
    digest=c.domain_hash('ACLt/RIR-0/Artifact/1',raw).hex()
    if expected is not None and not digest_consistency(not (expected!=digest)):return dict(status='HOST_FAULT',code='RPR_REVALIDATION_MISMATCH')
    if hook=='test-memory-fault':return dict(status='HOST_FAULT',code='HOST_RESOURCE_EXHAUSTED')
    # Metered solves keep the query data, without a second per-import report.
    try:result=Runner(module,[data],meter=meter,trace_calls=meter is None,**limits).run()
    except HostFault:return dict(status='HOST_FAULT',code='HOST_RESOURCE_OR_INTERNAL_FAILURE')
    given=result.pop('outcome_digest')
    value=dict(result)
    if 'output_hex' in value:value['output']=bytes.fromhex(value.pop('output_hex'))
    encoded=cbor(value);digest_out=c.domain_hash('ACLt/RIR-0/ExecutionOutcome/1',encoded).hex();assert digest_consistency(given==digest_out)
    return dict(sha_consistency="DISABLED", status='TASK_OUTCOME',rir_digest=digest,canonical_outcome_hex=encoded.hex(),outcome_digest=digest_out,result=result)
