import {useEffect,useRef,useState} from 'react'
import * as THREE from 'three'
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js'
import type {MotionDoc} from './types'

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
export function Scene({doc,frame,showTargets,showForces}:{doc:MotionDoc;frame:number;showTargets:boolean;showForces:boolean}){
  const host=useRef<HTMLDivElement>(null)
  const api=useRef<{update:(i:number,targets:boolean,forces:boolean)=>void}|undefined>(undefined)
  const [error,setError]=useState('')
  useEffect(()=>{
    const el=host.current!
    let renderer:THREE.WebGLRenderer
    try{renderer=new THREE.WebGLRenderer({antialias:true})}catch(err){setError('WebGL 不可用：三维视图已停用，曲线与状态仍可使用（'+(err as Error).message+'）');return}
    renderer.setPixelRatio(Math.min(2,window.devicePixelRatio))
    el.appendChild(renderer.domElement)
    const scene=new THREE.Scene();scene.background=new THREE.Color('#1f2335')
    const camera=new THREE.PerspectiveCamera(45,1,0.01,50);camera.up.set(0,0,1);camera.position.set(1.1,-1.2,0.8)
    const controls=new OrbitControls(camera,renderer.domElement);controls.target.set(0,0,0.2);controls.update()
    scene.add(new THREE.HemisphereLight(0xdde6ff,0x223,1.4));const sun=new THREE.DirectionalLight(0xffffff,1.2);sun.position.set(1,-1,2);scene.add(sun)
    const grid=new THREE.GridHelper(3,30,0x3b4261,0x2a2f45);grid.rotateX(Math.PI/2);scene.add(grid)
    const bodies=doc.scene.bodies.map(()=>{const g=new THREE.Group();scene.add(g);return g})
    for(const g of doc.scene.geoms){const m=mesh(g);if(m)bodies[g.body].add(m)}
    const legBodies=Object.fromEntries(doc.robot.legs.map(l=>[l,LEG_BODIES(doc,l)]))
    const marker=(color:number,wire:boolean)=>{const m=new THREE.Mesh(new THREE.SphereGeometry(wire?0.02:0.012,12,8),new THREE.MeshBasicMaterial({color,wireframe:wire}));scene.add(m);return m}
    const refs=doc.robot.legs.map(()=>marker(0x9ece6a,true)),fws=doc.robot.legs.map(()=>marker(0xe0af68,false))
    const arrows=doc.robot.legs.map(()=>{const a=new THREE.ArrowHelper(new THREE.Vector3(0,0,1),new THREE.Vector3(),0.1,0xf7768e);scene.add(a);return a})
    function resize(){const w=el.clientWidth||400,h=el.clientHeight||300;renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix()}
    const ro=new ResizeObserver(resize);ro.observe(el);resize()
    let raf=0
    const loop=()=>{renderer.render(scene,camera);raf=requestAnimationFrame(loop)};loop()
    api.current={update(i,targets,forces){
      const pose=doc.frames.poses[i]
      if(!pose)return
      bodies.forEach((b,k)=>{b.position.set(pose[k*7],pose[k*7+1],pose[k*7+2]);b.quaternion.set(pose[k*7+4],pose[k*7+5],pose[k*7+6],pose[k*7+3])})
      doc.robot.legs.forEach((leg,l)=>{
        const known=doc.frames.q_status[i][l]==='measured'
        for(const b of legBodies[leg])bodies[b].traverse(o=>{const m=(o as THREE.Mesh).material as THREE.MeshStandardMaterial|undefined
          if(m){m.opacity=known?o.userData.baseOpacity:0.18;m.wireframe=!known}})
        const put=(m:THREE.Mesh,v:(number|null)[],show:boolean)=>{const p=v.slice(l*3,l*3+3);m.visible=show&&p.every(x=>x!==null);if(m.visible)m.position.set(p[0]!,p[1]!,p[2]!)}
        put(refs[l],doc.frames.feet_ref[i],targets);put(fws[l],doc.frames.feet_fw[i],targets)
        const f=doc.frames.force[i].slice(l*3,l*3+3),origin=doc.frames.feet_fw[i].slice(l*3,l*3+3)
        const ok=forces&&f.every(x=>x!==null)&&origin.every(x=>x!==null)
        arrows[l].visible=!!ok
        if(ok){const v=new THREE.Vector3(f[0]!,f[1]!,f[2]!),len=v.length();if(len>1e-6){arrows[l].position.set(origin[0]!,origin[1]!,origin[2]!);arrows[l].setDirection(v.normalize());arrows[l].setLength(Math.min(0.4,len/300))}else arrows[l].visible=false}
      })
    }}
    return ()=>{cancelAnimationFrame(raf);ro.disconnect();controls.dispose();renderer.dispose();el.removeChild(renderer.domElement);api.current=undefined}
  },[doc])
  useEffect(()=>{api.current?.update(frame,showTargets,showForces)},[frame,showTargets,showForces,doc])
  return <div className="scene" ref={host} role="img" aria-label="机器人三维视图">{error&&<p role="alert">{error}</p>}</div>
}
