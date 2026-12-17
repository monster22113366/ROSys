// Mirrors rosys/motion/trace.py (rosys.motion/1).
export interface Geom {name:string|null; body:number; type:string; size:number[]; pos:number[]; quat:number[]; rgba:number[]}
export interface Signal {group:string; name:string; kind:string; unit:string; values:(number|null)[]}
export interface MotionDoc {
  model:string; tool:string
  robot:{name:string; disclaimer:string; legs:string[]; frames:Record<string,string>; sources:Record<string,{path:string;sha256:string}>}
  capture:{name:string; path:string; synthetic:boolean; source?:string; time_origin_us?:number|null; schema_fingerprint:string; elf_sha256:string|null; note:string|null; enums:Record<string,Record<string,string>>}
  scene:{bodies:string[]; geoms:Geom[]; mjcf_sha256:string; vectors?:{name:string;unit:string;scale:number;frame:'world'|'local'}[]}
  frames:{t:number[]; thinned:boolean; poses:number[][]; q_status:string[][]; attitude:string[]; mode:(number|null)[]
    feet_ref:(number|null)[][]; feet_fw:(number|null)[][]; force:(number|null)[][]; target_pose?:Array<number[]|null>;vectors?:Array<Array<number[]|null>>}
  groups:Record<string,{count:number; hz:number;stale_after_us?:number; t:(number|null)[]; invalid_timestamps:number}>
  signals:Signal[]; counts:Record<string,number>; semantics:Record<string,string>
}
