import {useEffect,useRef,useState} from 'react'
import * as THREE from 'three'
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js'
import type {MotionDoc} from './types'
import {useWorkspaceState} from '../shared/WorkspaceState'

const LEG_BODIES=(doc:MotionDoc,leg:string)=>doc.scene.bodies.map((b,i)=>b.startsWith(leg+'_')?i:-1).filter(i=>i>=0)

function mesh(g:MotionDoc['scene']['geoms'][number]):THREE.Mesh|null{
  let geo:THREE.BufferGeometry
  if(g.type==='box')geo=new THREE.BoxGeometry(g.size[0]*2,g.size[1]*2,g.size[2]*2)
  else if(g.type==='sphere')geo=new THREE.SphereGeometry(g.size[0],16,12)
  else if(g.type==='capsule'){geo=new THREE.CapsuleGeometry(g.size[0],g.size[1]*2,6,12);geo.rotateX(Math.PI/2)} // three capsules run along Y; MuJoCo along local Z
  else return null
  const mat=new THREE.MeshStandardMaterial({color:new THREE.Color(g.rgba[0],g.rgba[1],g.rgba[2]),transparent:true,opacity:g.rgba[3],roughness:.6})
  const m=new THREE.Mesh(geo,mat)
  m.position.set(g.pos[0],g.pos[1],g.pos[2])
  m.quaternion.set(g.quat[1],g.quat[2],g.quat[3],g.quat[0])
  m.userData.baseOpacity=g.rgba[3]
  return m
}

/** MuJoCo-driven 3D view. Poses come from Python mj_forward; this only places meshes. */
type Pose=Record<string,unknown>
type Vec=[number,number,number]
export function Scene({doc,frame,showTargets,showForces,trajectory,liveFrame,liveFrames,offset,showActual=true,trailLength=3}:{
  doc:MotionDoc;frame:number;showTargets:boolean;showForces:boolean;trajectory?:number;liveFrame?:Pose;liveFrames?:Pose[];offset?:Vec;showActual?:boolean;trailLength?:number
}){
  const host=useRef<HTMLDivElement>(null)
  const info=useRef<HTMLOutputElement>(null)
  const api=useRef<{update:(i:number,targets:boolean,forces:boolean,trajectory:number|undefined,live:Pose|undefined,offset:Vec|undefined,actual:boolean,length:number,history:Pose[]|undefined)=>void}|undefined>(undefined)
  const [error,setError]=useState('')
  const [view,setView]=useWorkspaceState<{position:Vec;target:Vec}>('camera',{position:[1.1,-1.2,.8],target:[0,0,.2]})
  const savedView=useRef(view)
  savedView.current=view
  useEffect(()=>{
    const el=host.current!
    let renderer:THREE.WebGLRenderer
    try{renderer=new THREE.WebGLRenderer({antialias:true})}catch(err){setError('WebGL 不可用：三维视图已停用，曲线与状态仍可使用（'+(err as Error).message+'）');return}
    renderer.setPixelRatio(Math.min(2,window.devicePixelRatio))
    el.appendChild(renderer.domElement)
    const scene=new THREE.Scene();scene.background=new THREE.Color('#1f2335')
    const camera=new THREE.PerspectiveCamera(45,1,0.01,50);camera.up.set(0,0,1);camera.position.set(...savedView.current.position)
    const controls=new OrbitControls(camera,renderer.domElement);controls.target.set(...savedView.current.target);controls.update()
    controls.addEventListener('end',()=>setView({position:camera.position.toArray(),target:controls.target.toArray()}))
    scene.add(new THREE.HemisphereLight(0xdde6ff,0x223,1.4));const sun=new THREE.DirectionalLight(0xffffff,1.2);sun.position.set(1,-1,2);scene.add(sun)
    const grid=new THREE.GridHelper(3,30,0x3b4261,0x2a2f45);grid.rotateX(Math.PI/2);scene.add(grid)
    const bodies=doc.scene.bodies.map(()=>{const g=new THREE.Group();scene.add(g);return g})
    for(const g of doc.scene.geoms){const m=mesh(g);if(m)bodies[g.body].add(m)}
    const overlay=doc.scene.bodies.map(()=>{const g=new THREE.Group();scene.add(g);return g})
    for(const g of doc.scene.geoms){const m=mesh(g);if(m){m.material=new THREE.MeshBasicMaterial({color:0x9ece6a,wireframe:true,transparent:true,opacity:.27});overlay[g.body].add(m)}}
    const trail=new THREE.Line(new THREE.BufferGeometry(),new THREE.LineBasicMaterial({color:0x7dcfff}));scene.add(trail)
    const legBodies=Object.fromEntries(doc.robot.legs.map(l=>[l,LEG_BODIES(doc,l)]))
    const marker=(color:number,wire:boolean)=>{const m=new THREE.Mesh(new THREE.SphereGeometry(wire?0.02:0.012,12,8),new THREE.MeshBasicMaterial({color,wireframe:wire}));scene.add(m);return m}
    const tracked=marker(0x7dcfff,false)
    const refs=doc.robot.legs.map(()=>marker(0x9ece6a,true)),fws=doc.robot.legs.map(()=>marker(0xe0af68,false))
    const arrows=doc.robot.legs.map(()=>{const a=new THREE.ArrowHelper(new THREE.Vector3(0,0,1),new THREE.Vector3(),0.1,0xf7768e);scene.add(a);return a})
    const vectorArrows=(doc.scene.vectors??[]).map(()=>{const a=new THREE.ArrowHelper(new THREE.Vector3(0,0,1),new THREE.Vector3(),.1,0xff9e64);scene.add(a);return a})
    function resize(){const w=el.clientWidth||400,h=el.clientHeight||300;renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix()}
    const ro=new ResizeObserver(resize);ro.observe(el);resize()
    let raf=0
    const loop=()=>{renderer.render(scene,camera);raf=requestAnimationFrame(loop)};loop()
    api.current={update(i,targets,forces,point,live,local=[0,0,0],actual,length,history){
      const pose=(live?.poses as number[]|undefined)??doc.frames.poses[i]
      if(!pose)return
      const attitude=live?.attitude??doc.frames.attitude[i]
      bodies.forEach((b,k)=>{b.visible=actual;b.position.set(pose[k*7],pose[k*7+1],pose[k*7+2]);b.quaternion.set(pose[k*7+4],pose[k*7+5],pose[k*7+6],pose[k*7+3])})
      const base=bodies[0]
      base?.traverse(o=>{const m=(o as THREE.Mesh).material as THREE.MeshStandardMaterial|undefined
        if(m){m.wireframe=attitude!=='measured';m.opacity=attitude==='measured'?o.userData.baseOpacity:.22}})
      const target=(live?.target_pose as number[]|undefined)??doc.frames.target_pose?.[i]
      overlay.forEach((b,k)=>{b.visible=targets&&!!target;if(target){b.position.set(target[k*7],target[k*7+1],target[k*7+2]);b.quaternion.set(target[k*7+4],target[k*7+5],target[k*7+6],target[k*7+3])}})
      const vectors=(live?.vectors??doc.frames.vectors?.[i]) as Array<number[]|null>|undefined
      vectorArrows.forEach((arrow,k)=>{
        const sample=vectors?.[k],spec=doc.scene.vectors![k]
        arrow.visible=false
        if(!forces||!sample||spec.frame==='local'&&attitude!=='measured')return
        const vector=new THREE.Vector3(sample[0],sample[1],sample[2])
        const magnitude=vector.length()
        if(magnitude<=1e-6)return
        if(spec.frame==='local')vector.applyQuaternion(base.quaternion)
        arrow.position.copy(base.position);arrow.setDirection(vector.normalize())
        arrow.setLength(Math.min(.6,magnitude*spec.scale));arrow.visible=true
      })
      trail.visible=tracked.visible=false
      if(point!=null){
        const vectors:THREE.Vector3[]=[]
        const legIndex=doc.robot.legs.findIndex(leg=>doc.scene.bodies[point].startsWith(leg+'_'))
        const push=(p:number[],status:unknown,legStatus:string[]|undefined)=>{
          if(status!=='measured'||legIndex>=0&&legStatus?.[legIndex]!=='measured'){vectors.length=0;return}
          const k=point*7
          const rotation=new THREE.Quaternion(p[k+4],p[k+5],p[k+6],p[k+3])
          vectors.push(new THREE.Vector3(...local).applyQuaternion(rotation).add(new THREE.Vector3(p[k],p[k+1],p[k+2])))
        }
        const cutoff=Number(live?.t??doc.frames.t[i])-length*1e6
        if(live){
          for(const h of history??[live])if(Number(h.t)>=cutoff)push(h.poses as number[],h.attitude,h.q_status as string[])
        }else{
          let start=i
          while(start>0&&doc.frames.t[start-1]>=cutoff)start--
          for(let j=start;j<=i;j++)push(doc.frames.poses[j],doc.frames.attitude[j],doc.frames.q_status[j])
        }
        trail.geometry.dispose();trail.geometry=new THREE.BufferGeometry().setFromPoints(vectors)
        const latest=vectors.at(-1)
        trail.visible=vectors.length>1
        if(latest){tracked.visible=true;tracked.position.copy(latest)}
        if(info.current){
          const moving=latest&&vectors.some(v=>v.distanceToSquared(latest)>1e-10)
          info.current.value=latest?latest.toArray().map(n=>n.toFixed(3)).join(', ')+' m · '+(moving?'在移动':vectors.length>1?'当前窗口静止':'首个有效点'):'当前时刻点位无效'
        }
      }
      const status=(live?.q_status as string[]|undefined)??doc.frames.q_status[i]
      const ref=(live?.feet_ref as (number|null)[]|undefined)??doc.frames.feet_ref[i]
      const fw=(live?.feet_fw as (number|null)[]|undefined)??doc.frames.feet_fw[i]
      const force=(live?.force as (number|null)[]|undefined)??doc.frames.force[i]
      doc.robot.legs.forEach((leg,l)=>{
        const known=status[l]==='measured'
        for(const b of legBodies[leg])bodies[b].traverse(o=>{const m=(o as THREE.Mesh).material as THREE.MeshStandardMaterial|undefined
          if(m){m.opacity=known?o.userData.baseOpacity:0.18;m.wireframe=!known}})
        const put=(m:THREE.Mesh,v:(number|null)[],show:boolean)=>{const p=v.slice(l*3,l*3+3);m.visible=show&&p.every(x=>x!==null);if(m.visible)m.position.set(p[0]!,p[1]!,p[2]!)}
        put(refs[l],ref,targets);put(fws[l],fw,targets)
        const f=force.slice(l*3,l*3+3),origin=fw.slice(l*3,l*3+3)
        const ok=forces&&f.every(x=>x!==null)&&origin.every(x=>x!==null)
        arrows[l].visible=!!ok
        if(ok){const v=new THREE.Vector3(f[0]!,f[1]!,f[2]!),len=v.length();if(len>1e-6){arrows[l].position.set(origin[0]!,origin[1]!,origin[2]!);arrows[l].setDirection(v.normalize());arrows[l].setLength(Math.min(0.4,len/300))}else arrows[l].visible=false}
      })
    }}
    return ()=>{cancelAnimationFrame(raf);ro.disconnect();controls.dispose();scene.traverse(o=>{if(o instanceof THREE.Mesh||o instanceof THREE.Line){o.geometry.dispose();if(!Array.isArray(o.material))o.material.dispose()}});renderer.dispose();el.removeChild(renderer.domElement);api.current=undefined}
  },[doc,setView])
  useEffect(()=>{api.current?.update(frame,showTargets,showForces,trajectory,liveFrame,offset,showActual,trailLength,liveFrames)},
    [frame,showTargets,showForces,doc,trajectory,liveFrame,offset,showActual,trailLength,liveFrames])
  return <div><div className="scene" ref={host} role="img" aria-label="机器人三维视图">{error&&<p role="alert">{error}</p>}</div>
    {trajectory!=null&&<output ref={info} aria-label="追踪点世界坐标"/>}</div>
}
