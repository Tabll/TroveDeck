import * as T from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { cyclePose, cycleDuration, ease, spring, type VaultModule } from './motion'

export interface VaultScene {
  setMotion(playing: boolean, reduced: boolean): void
  selectModule(module: VaultModule | null): void
  explore(): void
  rotate(horizontal: number, vertical?: number): void
  resetView(): void
  dispose(): void
}

// This scene owns all GPU resources and listeners. The Vue wrapper owns the UI.
export function createVaultScene(mount: HTMLElement, stage: HTMLElement, onFailure: () => void): VaultScene {
  const renderer = new T.WebGLRenderer({alpha: true, antialias: true, powerPreference: 'low-power'})
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.7))
  renderer.setClearColor(0x070a11, 0)
  renderer.outputColorSpace = T.SRGBColorSpace
  renderer.domElement.setAttribute('aria-hidden', 'true')
  mount.append(renderer.domElement)
  const scene = new T.Scene(), camera = new T.PerspectiveCamera(35, 1, .1, 40)
  const cameraHome = new T.Vector3(-2.5, 1.7, 6.45), targetHome = new T.Vector3(0, .04, .14)
  camera.position.copy(cameraHome)
  const controls = new OrbitControls(camera, renderer.domElement)
  controls.target.copy(targetHome)
  controls.enableDamping = true
  controls.dampingFactor = .08
  controls.enablePan = false
  controls.minDistance = 6.6
  controls.maxDistance = 13
  controls.minPolarAngle = .3
  controls.maxPolarAngle = 2.7
  controls.rotateSpeed = .58
  controls.zoomSpeed = .55
  controls.update()
  const vault = new T.Group()
  vault.rotation.z = -.08
  scene.add(vault)
let seed=28471,totalParticles=0;function rnd(){seed=(1664525*seed+1013904223)>>>0;return seed/4294967296;}function jitter(s: number){return (rnd()-.5)*s;}
const uniforms={time:{value:0},scale:{value:800},pointer:{value:new T.Vector3(9,9,0)},aspect:{value:1},scatter:{value:0},brightness:{value:1}};
const materials: T.ShaderMaterial[] = [];
const geometries: T.BufferGeometry[] = [];
const vertexShader=`
 uniform float uTime,uScale,uScatter,uAspect,uReveal,uSize;uniform vec3 uPointer;
 attribute vec4 aSeed;attribute vec3 aDrift;attribute float aStrength;
 varying float vAlpha,vTone;
 void main(){
  vec3 p=position;float phase=aSeed.x*6.28318;
  float stream=sin(uTime*.42+p.y*3.3+p.x*1.7+phase)*.5+.5;
  float flow=.016*(1.-clamp(aStrength,0.,1.)*.6);
  p+=aDrift*(flow*sin(uTime*.52+phase)+uScatter*(.65+aSeed.y));
  p.x+=uScatter*.22*sin(uTime*.5+phase);p.y+=uScatter*.20*cos(phase+uTime*.4);
  vec4 mv=modelViewMatrix*vec4(p,1.);vec4 clip=projectionMatrix*mv;
  vec2 screen=clip.xy/clip.w;vec2 delta=(screen-uPointer.xy)*vec2(uAspect,1.);
  float wake=exp(-dot(delta,delta)*22.)*uPointer.z;
  float sparkle=.82+.18*sin(uTime*.35+phase);
  gl_Position=clip;
  gl_PointSize=clamp(aSeed.z*uSize*uScale/max(1.,-mv.z)*(1.+wake*.24),.8,7.);
  vAlpha=aStrength*uReveal*sparkle*(.8+.20*stream+ .32*wake);
  vTone=aSeed.w;
 }
`;
const fragmentShader=`
 uniform vec3 uColor,uAccent;uniform float uBrightness;varying float vAlpha,vTone;
 void main(){vec2 p=gl_PointCoord*2.-1.;float r=dot(p,p);if(r>1.)discard;
 float core=exp(-r*7.);float haze=exp(-r*3.5)*.12;
 vec3 color=mix(uColor,uAccent,vTone*.55);
 gl_FragColor=vec4(color,(core+haze)*vAlpha*uBrightness*1.35);
 #include <colorspace_fragment>
 }
`;
function cloud(records: number[][], parent: T.Group = vault, {opacity=1,size=1,reveal=1,color=0xb5c9e3}={}){
 const geo=new T.BufferGeometry(),pos=[],seeds=[],drift=[],strength=[];
 for(const r of records){pos.push(r[0],r[1],r[2]);seeds.push(rnd(),rnd(),(.018+rnd()*.021)*(rnd()<.018?1.4:1),rnd());drift.push(jitter(2.8),jitter(2.8),jitter(2.8));strength.push((r[3]??1)*opacity);}
 geo.setAttribute('position',new T.Float32BufferAttribute(pos,3));geo.setAttribute('aSeed',new T.Float32BufferAttribute(seeds,4));geo.setAttribute('aDrift',new T.Float32BufferAttribute(drift,3));geo.setAttribute('aStrength',new T.Float32BufferAttribute(strength,1));
 const mat=new T.ShaderMaterial({vertexShader,fragmentShader,uniforms:{uTime:uniforms.time,uScale:uniforms.scale,uPointer:uniforms.pointer,uAspect:uniforms.aspect,uScatter:uniforms.scatter,uBrightness:uniforms.brightness,uReveal:{value:reveal},uSize:{value:size},uColor:{value:new T.Color(color)},uAccent:{value:new T.Color(0x779ed0)}},transparent:true,depthWrite:false,blending:T.AdditiveBlending});
 geometries.push(geo);
 const points=new T.Points(geo,mat);points.frustumCulled=false;parent.add(points);materials.push(mat);totalParticles+=records.length;return points;
}
function linePoints(out: number[][], from: number[], to: number[], count: number, strength=1, width=.006){for(let j=0;j<count;j++){const t=(j+rnd()*.8)/count;out.push([from[0]+(to[0]-from[0])*t+jitter(width),from[1]+(to[1]-from[1])*t+jitter(width),from[2]+(to[2]-from[2])*t+jitter(width),strength*(.70+rnd()*.6)]);}}
function polyPoints(out: number[][], points: number[][], z: number, count: number, strength: number, width=.007){for(let i=0;i<points.length;i++)linePoints(out,[...points[i],z],[...points[(i+1)%points.length],z],count,strength,width);}
function hex(r: number){return Array.from({length:6},(_,i)=>{const a=Math.PI/2+i*Math.PI/3;return [Math.cos(a)*r,Math.sin(a)*r];});}
function perimeter(t: number, r: number){const f=((t%1)+1)%1*6,i=Math.floor(f),u=f-i,p=hex(r);return [p[i][0]*(1-u)+p[(i+1)%6][0]*u,p[i][1]*(1-u)+p[(i+1)%6][1]*u];}
const body: number[][]=[];
for(let i=0;i<6400;i++){const p=perimeter(rnd(),1.43+jitter(.04)),z=-.65+rnd()*.94;body.push([p[0],p[1],z,.12+rnd()*.18]);}
for(const z of [-.66,-.61,.27])polyPoints(body,hex(1.43),z,155,z===.27?.95:.50,.009);
for(let j=0;j<7;j++)polyPoints(body,hex(1.43-j*.034),.27-j*.008,115,.18,.012);
polyPoints(body,hex(1.17),.20,140,.66,.009);
for(let i=0;i<6;i++){const p=hex(1.43)[i];linePoints(body,[...p,-.64],[...p,.26],100,.62,.010);}
const bodyCloud=cloud(body,vault,{opacity:.85,size:1});
const petals: {group: T.Group; angle: number; index: number; points: Points}[]=[],diamond=[[0,-.75],[1.299,0],[0,.75],[-1.299,0]];
for(let i=0;i<3;i++){
 const angle=Math.PI/2+i*Math.PI*2/3,group=new T.Group();vault.add(group);
 const particles: number[][]=[];
 for(let j=0;j<3600;j++){const y=jitter(1.49),x=jitter(2.598*(1-Math.abs(y)/.75));particles.push([x,y,jitter(.048),.24+rnd()*.40]);}
 polyPoints(particles,diamond,0,190,.72,.01);polyPoints(particles,diamond.map(p=>p.map(v=>v*.94)),.013,150,.30,.008);
 const points=cloud(particles,group,{opacity:.86,size:1.02});petals.push({group,angle,index:i,points});
}
const sealGroup=new T.Group();sealGroup.position.z=.54;vault.add(sealGroup);const sealPoints: number[][]=[];
for(const [r,count,alpha] of [[.37,260,.9],[.43,220,.55]])for(let i=0;i<count;i++){const a=i/count*Math.PI*2;if(a>1.0&&a<1.25)continue;sealPoints.push([Math.cos(a)*r,Math.sin(a)*r,0,alpha]);}
for(let i=0;i<3;i++){const y=.12-i*.12;polyPoints(sealPoints,[[0,y+.09],[.14,y],[0,y-.09],[-.14,y]],.015,23,.94,.003);}
const seal=cloud(sealPoints,sealGroup,{size:.86,color:0xd0deed});
type Points = T.Points<T.BufferGeometry, T.ShaderMaterial>;
interface ModulePanel {group: T.Group; index: number; frame: Points; parts: Points[]; unfold: number; focus: number}
const modules = {} as Record<VaultModule, ModulePanel>;
function panel(id: VaultModule, index: number){const group=new T.Group();vault.add(group);const surface: number[][]=[];for(let i=0;i<600;i++)surface.push([jitter(.78),jitter(1.05),jitter(.018),.12]);polyPoints(surface,[[-.41,-.58],[.41,-.58],[.41,.58],[-.41,.58]],0,85,.55,.004);linePoints(surface,[-.32,.39,.02],[.29,.39,.02],80,.45,.003);const frame=cloud(surface,group,{size:.92,reveal:0});modules[id]={group,index,frame,parts:[],unfold:0,focus:0};return modules[id];}
const book=panel('knowledge',0);const bookGroup=new T.Group();book.group.add(bookGroup);const bookPts: number[][]=[];
for(let i=0;i<3;i++){const dx=i*.035,dy=-i*.025,z=.045+i*.024;polyPoints(bookPts,[[-.25+dx,-.29+dy],[.20+dx,-.29+dy],[.20+dx,.23+dy],[-.25+dx,.23+dy]],z,45,.78,.003);if(i===2)for(let j=0;j<5;j++)linePoints(bookPts,[-.16+dx,.12-j*.075+dy,z],[.12+dx-(j===4?.10:0),.12-j*.075+dy,z],38,.92,.004);}
const bookCloud=cloud(bookPts,bookGroup,{size:.84,reveal:0,color:0xd9e6f2});book.parts.push(bookCloud);
const network=panel('data',1),netPts: number[][]=[],nodeCenters=[[-.24,.16,.08],[.12,.24,.06],[.28,-.05,.07],[-.05,-.14,.12],[-.24,-.34,.06],[.22,-.35,.08]],links=[[0,1],[1,2],[0,3],[1,3],[2,3],[3,4],[3,5],[4,5]];
for(const [a,b] of links)linePoints(netPts,nodeCenters[a],nodeCenters[b],45,.65,.004);
for(const n of nodeCenters)for(let i=0;i<45;i++){const a=rnd()*Math.PI*2,r=.022*Math.sqrt(rnd());netPts.push([n[0]+Math.cos(a)*r,n[1]+Math.sin(a)*r,n[2]+jitter(.015),1.5]);}
network.parts.push(cloud(netPts,network.group,{size:.84,reveal:0,color:0xe0eaf5}));
const pulsePts=links.map(([a])=>[...nodeCenters[a],1.4]);const pulses=cloud(pulsePts,network.group,{size:2,reveal:0,color:0xebf4ff});network.parts.push(pulses);
const finance=panel('finance',2),barPts: number[][]=[],barHeights=[.15,.27,.23,.38,.48,.43];
barHeights.forEach((h,i)=>{const x=-.28+i*.105;for(let k=0;k<120;k++){barPts.push([x+jitter(.048),-.34+rnd()*h,.06+jitter(.035),.65+rnd()*.6]);}polyPoints(barPts,[[x-.025,-.34],[x+.025,-.34],[x+.025,-.34+h],[x-.025,-.34+h]],.081,18,.90,.003);});
linePoints(barPts,[-.33,-.36,.06],[.33,-.36,.06],90,.65,.004);const bars=cloud(barPts,finance.group,{size:.8,reveal:0,color:0xcbdff1});finance.parts.push(bars);
const ambientPts=[];for(let i=0;i<330;i++){const a=rnd()*Math.PI*2,r=1.75+Math.pow(rnd(),2)*.65;ambientPts.push([Math.cos(a)*r,Math.sin(a)*r*.8,-.15+jitter(2.1),.07+rnd()*.14]);}const atmosphere=cloud(ambientPts,vault,{size:.83});
const streams: Points[]=[];for(let k=0;k<2;k++){const pts=[];for(let j=0;j<90;j++)pts.push([0,0,0,.12+.35*Math.sin(j/90*Math.PI)]);streams.push(cloud(pts,vault,{size:.85,color:0x8aafd8}));}

  let disposed = false, visible = true, playing = true, reduced = false, frameId = 0
  let open = 0, velocity = 0, time = 0, activity = 1, scatter = .24, scatterVelocity = 0
  let last = performance.now(), baseFov = 35, manualUntil = 0, selected: VaultModule | null = null
  let interacting = false, interactionGrace = 0, driftTime = 0, driftActivity = 1, frame = 0
  let viewTween: {from: T.Vector3; to: T.Vector3; fromTarget: T.Vector3; toTarget: T.Vector3; progress: number} | null = null
  const hover = new T.Vector3(9, 9, 0), pointerTarget = new T.Vector3(9, 9, 0)
  const listeners = new AbortController()

  function wake() {
    if (disposed || frameId || document.hidden || !visible) return
    last = performance.now()
    frameId = requestAnimationFrame(animate)
  }
  function setView(position: T.Vector3, target: T.Vector3) {
    viewTween = {from: camera.position.clone(), to: position.clone(), fromTarget: controls.target.clone(), toTarget: target.clone(), progress: 0}
    wake()
  }
  function rotate(horizontal: number, vertical = 0) {
    const spherical = new T.Spherical().setFromVector3(camera.position.clone().sub(controls.target))
    spherical.theta += horizontal * Math.PI / 9
    spherical.phi = T.MathUtils.clamp(spherical.phi + vertical * Math.PI / 12, controls.minPolarAngle, controls.maxPolarAngle)
    setView(controls.target.clone().add(new T.Vector3().setFromSpherical(spherical)), controls.target)
    interactionGrace = 1.5
  }
  controls.addEventListener('start', () => { viewTween = null; interacting = true; interactionGrace = .8; wake() })
  controls.addEventListener('end', () => { interacting = false; interactionGrace = .8; wake() })
  controls.addEventListener('change', () => {
    stage.dataset.azimuth = controls.getAzimuthalAngle().toFixed(4)
    stage.dataset.polar = controls.getPolarAngle().toFixed(4)
    wake()
  })
  renderer.domElement.addEventListener('pointermove', event => {
    const bounds = renderer.domElement.getBoundingClientRect()
    pointerTarget.set((event.clientX - bounds.left) / bounds.width * 2 - 1, -((event.clientY - bounds.top) / bounds.height * 2 - 1), 1)
    wake()
  }, {signal: listeners.signal})
  renderer.domElement.addEventListener('pointerleave', () => { pointerTarget.z = 0; wake() }, {signal: listeners.signal})
  renderer.domElement.addEventListener('webglcontextlost', event => {
    event.preventDefault()
    dispose()
    onFailure()
  }, {signal: listeners.signal})

  function resize() {
    const width = mount.clientWidth, height = mount.clientHeight
    if (!width || !height || disposed) return
    renderer.setSize(width, height, false)
    camera.aspect = width / height
    baseFov = T.MathUtils.radToDeg(2 * Math.atan(Math.tan(T.MathUtils.degToRad(35) / 2) * Math.max(1, 1.33 / camera.aspect)))
    updateProjection()
    uniforms.aspect.value = camera.aspect
    wake()
  }
  function updateProjection() {
    camera.fov = baseFov + open * 8
    camera.updateProjectionMatrix()
    uniforms.scale.value = mount.clientHeight * renderer.getPixelRatio() / (2 * Math.tan(T.MathUtils.degToRad(camera.fov) / 2))
  }
  const observer = new ResizeObserver(resize)
  observer.observe(mount)
  const visibility = new IntersectionObserver(entries => {
    visible = entries[0].isIntersecting
    if (!visible) { cancelAnimationFrame(frameId); frameId = 0 } else wake()
  }, {threshold: .01})
  visibility.observe(stage)
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { cancelAnimationFrame(frameId); frameId = 0 } else wake()
  }, {signal: listeners.signal})

  function render(dt: number) {
    activity = reduced ? 0 : T.MathUtils.damp(activity, playing ? 1 : 0, 8, dt)
    if (activity < .0001) activity = 0
    const motionDt = dt * activity
    time += motionDt
    uniforms.time.value = time
    const pose = cyclePose(time, open, manualUntil)
    if (reduced) { open = 1; velocity = 0; scatter = 0 }
    else {
      ;[open, velocity] = spring(open, velocity, pose.open, 5, motionDt)
      ;[scatter, scatterVelocity] = spring(scatter, scatterVelocity, pose.scatter, 5, motionDt)
    }
    open = T.MathUtils.clamp(open, 0, 1)
    uniforms.scatter.value = scatter
    interactionGrace = Math.max(0, interactionGrace - dt)
    driftActivity = T.MathUtils.damp(driftActivity, interacting || interactionGrace > 0 ? 0 : 1, 4, dt)
    driftTime += motionDt * driftActivity
    vault.rotation.y = Math.sin(driftTime * .18) * .10
    vault.rotation.z = -.08 + Math.sin(driftTime * .12) * .012
    vault.position.y = Math.sin(time * .5) * .018
    for (const petal of petals) {
      const reveal = ease(open, petal.index * .025, .74 + petal.index * .025), distance = .75 + reveal * .86
      petal.group.position.set(Math.cos(petal.angle) * distance, Math.sin(petal.angle) * distance, .48 + reveal * .08 + Math.sin(reveal * Math.PI) * .07)
      petal.group.rotation.set(reveal * .63, 0, petal.angle - Math.PI / 2 + reveal * .18)
      petal.points.material.uniforms.uReveal.value = 1 - reveal * .32
    }
    seal.material.uniforms.uReveal.value = 1 - ease(open, 0, .52)
    sealGroup.rotation.z = .04 * Math.sin(time * .2)
    bodyCloud.material.uniforms.uReveal.value = 1 - ease(open) * .27
    for (const [id, panel] of Object.entries(modules)) {
      const index = panel.index - 1, reveal = ease(open, .28 + panel.index * .06, .84 + panel.index * .06)
      const focus = open > .2 ? (selected ? Number(selected === id) : pose.focus[panel.index]) : 0
      panel.unfold = reveal
      panel.focus = reduced ? focus : T.MathUtils.damp(panel.focus, focus, 5, motionDt)
      panel.group.position.set(index * (.03 + .64 * reveal) * (1 - panel.focus * .25), (.07 - index * .07) * reveal + Math.sin(reveal * Math.PI) * .1 + Math.sin(time * .45 + panel.index) * .012 * reveal, -.15 + panel.index * .055 + reveal * .84 + panel.focus * .29)
      panel.group.rotation.set(-.05 * Math.sin(reveal * Math.PI), index * .20 * reveal * (1 - panel.focus * .7), -index * .055 * reveal)
      panel.group.scale.setScalar(.82 + .18 * reveal + panel.focus * .04)
      panel.frame.material.uniforms.uReveal.value = .03 + reveal * .70
      panel.parts.forEach(points => { points.material.uniforms.uReveal.value = ease(reveal, .18, .96) })
    }
    bookGroup.rotation.y = Math.sin(time * .45) * .045 * modules.knowledge.unfold
    const pulsePositions = pulses.geometry.attributes.position, pulseAlpha = pulses.geometry.attributes.aStrength
    for (let index = 0; index < links.length; index++) {
      const phase = (time * .10 + index * .19) % 1, from = nodeCenters[links[index][0]], to = nodeCenters[links[index][1]]
      pulsePositions.setXYZ(index, from[0] + (to[0] - from[0]) * phase, from[1] + (to[1] - from[1]) * phase, from[2] + (to[2] - from[2]) * phase)
      pulseAlpha.setX(index, Math.sin(phase * Math.PI) * 1.4)
    }
    pulsePositions.needsUpdate = true
    pulseAlpha.needsUpdate = true
    bars.scale.y = .96 + .04 * Math.sin(time * .5)
    atmosphere.rotation.y = Math.sin(time * .08) * .06
    for (let index = 0; index < streams.length; index++) {
      const attribute = streams[index].geometry.attributes.position
      for (let j = 0; j < 90; j++) {
        const phase = j / 89, angle = time * .10 + index * Math.PI + phase * .84, radius = 1.62 + .28 * Math.sin(phase * Math.PI)
        attribute.setXYZ(j, Math.cos(angle) * radius, Math.sin(angle) * radius * .75, (phase - .5) * 1.7 - .1)
      }
      attribute.needsUpdate = true
      streams[index].material.uniforms.uReveal.value = .55 + .25 * ease(open)
    }
    hover.lerp(pointerTarget, reduced ? 1 : 1 - Math.exp(-7 * dt))
    uniforms.pointer.value.copy(hover)
    if (viewTween) {
      viewTween.progress = Math.min(1, viewTween.progress + dt / .7)
      const progress = reduced ? 1 : ease(viewTween.progress)
      camera.position.lerpVectors(viewTween.from, viewTween.to, progress)
      controls.target.lerpVectors(viewTween.fromTarget, viewTween.toTarget, progress)
      if (progress === 1) viewTween = null
    }
    if (Math.abs(camera.fov - (baseFov + open * 8)) > .001) updateProjection()
    controls.dampingFactor = reduced ? 1 : 1 - Math.exp(-10 * dt)
    const cameraChanged = controls.update(dt)
    renderer.render(scene, camera)
    // Small read-only diagnostics support real browser acceptance without exposing scene internals.
    if (frame++ % 8 === 0 || !activity) {
      stage.dataset.aperture = open.toFixed(3)
      stage.dataset.animationTime = time.toFixed(2)
      stage.dataset.loop = String(Math.floor(time / cycleDuration))
      stage.dataset.particles = String(totalParticles)
    }
    return activity > 0 || viewTween !== null || cameraChanged || hover.distanceToSquared(pointerTarget) > .00001
  }
  function animate(now: number) {
    // Keep the scheduled ID until rendering ends: controls.change must not queue a second loop.
    if (disposed) return
    const elapsed = (now - last) / 1000
    if (elapsed < 1 / 62) { frameId = requestAnimationFrame(animate); return }
    last = now
    let continuing = false
    try { continuing = render(Math.min(.05, Math.max(.001, elapsed))) }
    catch { dispose(); onFailure(); return }
    frameId = 0
    if (continuing && visible && !document.hidden && !disposed) frameId = requestAnimationFrame(animate)
  }
  function dispose() {
    if (disposed) return
    disposed = true
    cancelAnimationFrame(frameId)
    listeners.abort()
    observer.disconnect()
    visibility.disconnect()
    controls.dispose()
    geometries.forEach(geometry => geometry.dispose())
    materials.forEach(material => material.dispose())
    renderer.dispose()
    renderer.forceContextLoss()
    renderer.domElement.remove()
    scene.clear()
  }
  renderer.debug.onShaderError = () => { dispose(); onFailure() }
  resize()
  return {
    setMotion(nextPlaying, nextReduced) { playing = nextPlaying; reduced = nextReduced; wake() },
    selectModule(module) { selected = module; manualUntil = module ? time + 8 : 0; wake() },
    explore() { selected = null; manualUntil = time + 8; wake() },
    rotate,
    resetView() { setView(cameraHome, targetHome) },
    dispose,
  }
}
