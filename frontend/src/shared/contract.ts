// Interpreter for rosys/assets/contracts/*.contract.json (same rules as rosys/contract.py).
export interface Contract {model:string; root:string; objects:Record<string,Record<string,string>>}

function scalar(kind:string,v:unknown):boolean{
  switch(kind){
    case 'string':return typeof v==='string'
    case 'int':return typeof v==='number'&&Number.isInteger(v)
    case 'number':return typeof v==='number'
    case 'bool':return typeof v==='boolean'
    case 'object':return typeof v==='object'&&v!==null&&!Array.isArray(v)
    case 'array':return Array.isArray(v)
    case 'any':return true
    default:return false
  }
}

export function validate(contract:Contract,value:unknown,limit=20):string[]{
  const problems:string[]=[]
  const check=(spec:string,v:unknown,path:string):void=>{
    if(problems.length>=limit)return
    const nullable=spec.endsWith('|null')
    const base=nullable?spec.slice(0,-5):spec
    if(v===null||v===undefined){if(!nullable||v===undefined)problems.push(path+': 不能为 null');return}
    if(base.startsWith('array<')){
      if(!Array.isArray(v)){problems.push(path+': 应为数组');return}
      const inner=base.slice(6,-1)
      v.forEach((item,i)=>check(inner,item,`${path}[${i}]`))
      return
    }
    const fields=contract.objects[base]
    if(fields){
      if(typeof v!=='object'||Array.isArray(v)){problems.push(path+': 应为对象');return}
      for(const [key,sub] of Object.entries(fields)){
        if(!(key in (v as object)))problems.push(`${path}.${key}: 缺少必需字段`)
        else check(sub,(v as Record<string,unknown>)[key],`${path}.${key}`)
      }
      return
    }
    if(!scalar(base,v))problems.push(`${path}: 类型应为 ${base}`)
  }
  check(contract.root,value,'$')
  return problems
}

export function require<T>(contract:Contract,value:unknown):T{
  const model=(value as {model?:unknown}|null)?.model
  if(typeof value!=='object'||value===null||model!==contract.model)
    throw new Error(`不兼容的数据模型: 需要 ${contract.model}，得到 ${JSON.stringify(model??null)}`)
  const problems=validate(contract,value)
  if(problems.length)throw new Error(`数据不符合 ${contract.model} 契约: ${problems.join('; ')}`)
  return value as T
}
