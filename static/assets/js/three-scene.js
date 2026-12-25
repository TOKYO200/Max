import * as THREE from 'https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js';
export function createMax(container){
 const scene=new THREE.Scene(); scene.background=null;
 const camera=new THREE.PerspectiveCamera(34,1,.1,100); camera.position.set(0,0,7.4);
 const renderer=new THREE.WebGLRenderer({alpha:true,antialias:true}); renderer.setPixelRatio(Math.min(devicePixelRatio,2)); renderer.outputColorSpace=THREE.SRGBColorSpace; container.appendChild(renderer.domElement);
 scene.add(new THREE.HemisphereLight(0xb9d8ff,0x26104d,2.1)); const key=new THREE.DirectionalLight(0xffffff,2.3);key.position.set(3,4,5);scene.add(key);const rim=new THREE.PointLight(0x6d5bff,22,10);rim.position.set(-3,1,2);scene.add(rim);
 const root=new THREE.Group();scene.add(root);
 const mat=(color,metalness=0,roughness=.45)=>new THREE.MeshStandardMaterial({color,metalness,roughness});
 const skin=mat(0x8c9fff,.18,.32), dark=mat(0x151a38,.35,.3), glow= new THREE.MeshStandardMaterial({color:0x70e7ff,emissive:0x1b9fff,emissiveIntensity:1.8,metalness:.25,roughness:.25}), white=mat(0xf1f4ff,.1,.24);
 function ball(parent,x,y,z,sx,sy,sz,material){const m=new THREE.Mesh(new THREE.SphereGeometry(1,32,24),material);m.position.set(x,y,z);m.scale.set(sx,sy,sz);parent.add(m);return m;}
 // Stylized 3D mascot assembled from actual meshes; no external model file required.
 const body=new THREE.Group();root.add(body);ball(body,0,-.95,0,.76,.88,.52,dark);ball(body,0,-.35,.02,.7,.62,.48,skin);ball(body,0,.75,0,.94,1.05,.72,skin);
 // Face plate and eyes
 ball(body,0,.55,.625,.72,.47,.12,mat(0x222b55,.2,.2)); const eyeL=ball(body,-.31,.62,.744,.095,.14,.045,glow);const eyeR=ball(body,.31,.62,.744,.095,.14,.045,glow);
 const smile=new THREE.Mesh(new THREE.TorusGeometry(.19,.025,8,32,Math.PI),white);smile.position.set(0,.32,.75);smile.rotation.z=Math.PI;body.add(smile);
 // Side ear pods
 ball(body,-.94,.78,0,.2,.36,.28,dark);ball(body,.94,.78,0,.2,.36,.28,dark);ball(body,-.98,.8,.2,.075,.13,.08,glow);ball(body,.98,.8,.2,.075,.13,.08,glow);
 const armL=new THREE.Group(),armR=new THREE.Group();armL.position.set(-.68,-.48,0);armR.position.set(.68,-.48,0);body.add(armL,armR);ball(armL,0,-.35,0,.19,.48,.2,skin);ball(armR,0,-.35,0,.19,.48,.2,skin);ball(armL,0,-.7,.04,.22,.22,.22,white);ball(armR,0,-.7,.04,.22,.22,.22,white);
 const ring=new THREE.Mesh(new THREE.TorusGeometry(1.38,.018,8,100),new THREE.MeshBasicMaterial({color:0x7165ff,transparent:true,opacity:.55}));ring.position.y=-.4;ring.rotation.x=1.12;root.add(ring);
 let mood='idle',until=0;const clock=new THREE.Clock();
 function resize(){const w=container.clientWidth||300,h=container.clientHeight||300;renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();}new ResizeObserver(resize).observe(container);resize();
 function setMood(m){mood=m;until=performance.now()+3500;}
 function animate(){requestAnimationFrame(animate);const t=clock.getElapsedTime();root.position.y=Math.sin(t*1.5)*.07;root.rotation.y=Math.sin(t*.55)*.16;ring.rotation.z=t*.18;body.rotation.z=Math.sin(t*.8)*.025;
  if(mood==='wave'){armR.rotation.z=-Math.PI/2+Math.sin(t*12)*.42;}else armR.rotation.z*=.9;
  if(mood==='dance'){root.rotation.z=Math.sin(t*7)*.16;root.rotation.y=Math.sin(t*5)*.38;}else root.rotation.z*=.92;
  if(mood==='happy'){body.position.y=Math.abs(Math.sin(t*7))*.13;}else body.position.y*=.9;
  if(mood==='think'){root.rotation.y=.3;armL.rotation.z=-.8;}else armL.rotation.z*=.9;
  if(performance.now()>until && mood!=='idle'){mood='idle';armL.rotation.z=0;}
  eyeL.scale.y=eyeR.scale.y=(Math.sin(t*2.2)>0.985?.025:.14);renderer.render(scene,camera);
 }animate();return {setMood,dispose(){renderer.dispose();}};
}
