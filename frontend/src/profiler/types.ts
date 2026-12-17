// Mirrors rosys/profiler/analyze.py (rosys.profile/1).
export interface Call {zone:string; ctx:number|string; begin:number|null; end:number|null; complete:boolean; inclusive?:number|null; exclusive?:number|null; preempted?:number|null; depth?:number; parent?:string|null; reason?:string|null}
export interface Stat {zone:string; count:number; incomplete:number; contexts:(number|string)[]; total_us?:number; min_us?:number; max_us?:number; mean_us?:number; p50_us?:number; p95_us?:number; p99_us?:number; exclusive_total_us?:number|null; exclusive_mean_us?:number|null; preempted_total_us?:number|null;preempted_observed?:number;preempted_unknown?:number}
export interface Profile {model:string; source:string; clock_hz:number; zones:string[]; calls:Call[]; calls_truncated:boolean; t0:number
  stats:Record<string,Stat>; edges:{parent:string; child:string; count:number; total_us:number}[]; marks:{t:number; zone:string; ctx:number}[]
  overflows:{t:number; dropped:number}[]; dropped_total:number; problems:Record<string,number>; decode_errors:Record<string,number>
  budget:{records:number; bytes:number; span_s:number|null; bytes_per_s:number|null; link_bytes_per_s:number|null; link_fraction?:number}
  overhead:{pair_cycles:number|null; pair_us:number|null; note:string}; semantics:Record<string,string>
  clock_sync:{points:number; rate_ratio:number|null; note:string}|null; input_sha256:string
  common_time_axis?:boolean;
  execution_model?:string; project?:string; experiment?:string; build?:string; clock_domain?:string
  intervals?:Interval[]; cpu?:CPU; cpu_trend?:CPU[]; memory?:Pool[]; realtime?:Task[]
  quality?:{dropped:number|null;sync_error_us:number|null}
}
export const ctxName=(c:number)=>c===0?'Thread mode':`Exception ${c}${c>=16?` (IRQ${c-16})`:''}`

export interface Interval {start_us:number;end_us:number;kind:'task'|'function'|'isr'|'idle'|'unknown';context:string;name:string}
export interface CPU {start_us:number;end_us:number;duration_us:number;busy:number;idle:number;unknown:number;coverage:number;lower:number;upper:number;utilization:number|null}
export interface PoolSample {t_us:number;used_bytes:number;peak_bytes:number;allocations?:number;frees?:number;failures?:number}
export interface Pool {id:string;name:string;capacity_bytes:number|null;peak_method:string;samples:PoolSample[];latest:PoolSample|null}
export interface Job {t_us:number;response_us:number;cpu_us:number;slack_us:number;jitter_us:number|null;observed_period_us?:number|null;missed:boolean}
export interface Task {id:string;period_us:number;deadline_us:number;frequency_hz:number|null;missed:number|null;miss_fraction:number|null;max_response_us:number|null;mean_cpu_us:number|null;count:number;samples:Job[]
  p95_response_us?:number|null;p95_abs_jitter_us?:number|null;estimated_gap_cycles?:number}
