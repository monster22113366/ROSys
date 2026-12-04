// Mirrors rosys/profiler/analyze.py (rosys.profile/1).
export interface Call {zone:string; ctx:number; begin:number|null; end:number|null; complete:boolean; inclusive?:number|null; exclusive?:number|null; preempted?:number|null; depth?:number; parent?:string|null; reason?:string|null}
export interface Stat {zone:string; count:number; incomplete:number; contexts:number[]; total_us?:number; min_us?:number; max_us?:number; mean_us?:number; p50_us?:number; exclusive_total_us?:number; exclusive_mean_us?:number; preempted_total_us?:number}
export interface Profile {model:string; source:string; clock_hz:number; zones:string[]; calls:Call[]; calls_truncated:boolean; t0:number
  stats:Record<string,Stat>; edges:{parent:string; child:string; count:number; total_us:number}[]; marks:{t:number; zone:string; ctx:number}[]
  overflows:{t:number; dropped:number}[]; dropped_total:number; problems:Record<string,number>; decode_errors:Record<string,number>
  budget:{records:number; bytes:number; span_s:number; bytes_per_s:number|null; link_bytes_per_s:number|null; link_fraction?:number}
  overhead:{pair_cycles:number|null; pair_us:number|null; note:string}; semantics:Record<string,string>
  clock_sync:{points:number; rate_ratio:number|null; note:string}|null; input_sha256:string}
export const ctxName=(c:number)=>c===0?'Thread mode':`Exception ${c}${c>=16?` (IRQ${c-16})`:''}`
