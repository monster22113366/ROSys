// Types mirror rosys/assets/contracts/memory.contract.json (rosys.memory/2).
export interface Stats {sum:number; union:number; span:number; gaps:number; overlap:number; intervals:number[][]}
export interface Declaration {name:string; start:number; size:number; crossing:boolean}
export type CapacityStatus='fixed'|'confirmed'|'unknown'
export interface Region {
  name:string; start:number; capacity:number|null; capacity_status:CapacityStatus; min:number; max:number; shared:boolean
  declared:number; allocated:number; occupied:number; reserved:number; fill:number; unallocated:number
  over_capacity:number; outside_declarations:number; occupied_end:number; symbol_union?:number; symbol_sum?:number
  runtime:Stats; image:Stats; segment_file:Stats; segment_memory:Stats; declarations:Declaration[]
}
export interface Section {id:number; name:string; vma:number; lma:number|null; size:number; alloc:boolean; type:string
  image:'loaded'|'nobits'|'unknown'|'none'; region:string|null; image_region:string|null}
export interface SymbolRow {name:string; display_name?:string; address:number; raw_address:number; lma:number|null; size:number; type:string
  binding:string; kind:string; locatable:boolean; region:string|null; section:string; object:string|null
  archive:string|null; member:string|null; source:string|null; origin:string; table:string}
export interface Part {section:string; section_id:number; address:number; size:number; kind:string; reason:string|null
  object:string|null; archive:string|null; member:string|null; source:string|null; lines:number[]}
export interface Mod {kind:string; object:string|null; archive:string|null; member:string|null; source:string|null; size:number}
export interface Comparable {name:string; size:number; addresses:(number|null)[]; detail:unknown; pairable?:boolean}
export type Index=Record<string,Comparable[]>
export interface Diagnostic {level:'error'|'warning'|'info'; code:string; message:string}
export interface FeasibilityRow {index:number; option:Record<string,number>; feasible:boolean; reasons:string[]}
export interface Report {
  model:string; chip:string; physical_bytes:number; complete:boolean; regions:Region[]; sections:Section[]
  symbols:SymbolRow[]; modules:Mod[]; contributions:Part[]
  segments:{vma:number; lma:number; filesz:number; memsz:number; offset:number}[]
  comparison:Index; confirmed_partition:Record<string,number>|null; shared:{pool:number; options:Record<string,number>[]}|null
  feasibility:{applicable:boolean; options:FeasibilityRow[]; feasible:number[]}
  identity:{status:string; proven:boolean; matched_sections:number; matched_symbols:number; note?:string}
  diagnostics:Diagnostic[]; warnings:string[]
  metadata:{project_name:string; analyzed_at:string; inputs:Record<string,{path:string; sha256:string; bytes?:number}>}
}
export type Space='vma'|'lma'
