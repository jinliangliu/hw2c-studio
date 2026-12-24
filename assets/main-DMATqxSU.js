import{A as e,B as t,C as n,D as r,E as i,G as a,J as o,L as s,M as c,O as l,T as u,a as ee,b as d,c as f,f as p,h as m,i as h,j as g,n as _,r as v,t as y,v as b,w as x,y as te,z as ne}from"./three.module-C7Gy81zl.js";var S={hero:{pos:[2.8,1.8,7.8],look:[-2.5,0,0],spin:.16,tint:3900150,ring:.9},positioning:{pos:[-3.4,1.2,6.4],look:[0,0,0],spin:.1,tint:2282478,ring:1},features:{pos:[3.6,2.4,5.8],look:[0,0,0],spin:.22,tint:1096065,ring:1.1},flow:{pos:[.2,3.4,6.6],look:[0,0,0],spin:.14,tint:9133302,ring:1.2},pomodoro:{pos:[2.6,1,5.4],look:[0,0,0],spin:.26,tint:16096779,ring:1},project:{pos:[-2.6,2,6.2],look:[0,0,0],spin:.08,tint:3900150,ring:.8}},re={pins:{pos:[.1,4.6,4.2],look:[0,0,0],tint:2282478},tasks:{pos:[4.6,1.2,4.4],look:[0,0,0],tint:1096065},luigi:{pos:[-4.6,1.2,4.4],look:[0,0,0],tint:10980346},project:{pos:[0,1,4.2],look:[0,0,0],tint:6333946},eda:{pos:[-3.2,3.8,5],look:[0,0,0],tint:2282478},debug:{pos:[4.8,.3,3.8],look:[0,0,0],tint:16096779}};function ie(ie){let C;try{C=new y({canvas:ie,antialias:!0,alpha:!0,powerPreference:`high-performance`})}catch{return document.body.classList.add(`no-webgl`),{setPhase(){},setFocus(){},pulseSignal(){},setPaused(){},dispose(){}}}let w=window.matchMedia(`(max-width: 780px)`).matches,ae=window.matchMedia(`(prefers-reduced-motion: reduce)`).matches;C.setPixelRatio(Math.min(window.devicePixelRatio||1,w?1.5:2)),C.setSize(window.innerWidth,window.innerHeight,!1),C.setClearColor(0,0);let T=new ne,E=new l(42,window.innerWidth/window.innerHeight,.1,100);E.position.set(...S.hero.pos),T.add(new _(9684477,.65));let D=new e(3900150,42,22);D.position.set(3,4,5),T.add(D);let O=new e(2282478,26,18);O.position.set(-4,-1.5,-3),T.add(O);let k=new m;T.add(k);let A=new n(new v(6.2,.12,6.2),new u({color:991795,roughness:.85,metalness:.15}));A.position.y=-.42,k.add(A);let j=new d(new p(A.geometry),new te({color:1920728,transparent:!0,opacity:.45}));j.position.copy(A.position),k.add(j);let M=new n(new v(2.5,.34,2.5),new u({color:1120295,roughness:.42,metalness:.35}));M.position.y=-.16,k.add(M);let N=new d(new p(M.geometry),new te({color:6333946,transparent:!0,opacity:.7}));N.position.copy(M.position),k.add(N);let P=new u({color:1982639,emissive:3900150,emissiveIntensity:1.1,roughness:.2,metalness:.6}),F=new n(new v(1.15,.04,1.15),P);F.position.y=.03,k.add(F);let I=new n(new s(.82,.88,4),new x({color:2282478,side:2,transparent:!0,opacity:.8}));I.rotation.x=-Math.PI/2,I.rotation.z=Math.PI/4,I.position.y=.06,k.add(I);let L=new b(new v(.22,.06,.075),new u({color:9741240,roughness:.3,metalness:.85}),64),R=new i,z=0;for(let e=0;e<4;e++)for(let t=0;t<16;t++){let n=(t-7.5)*.145;e===0&&(R.position.set(n,-.16,1.36),R.rotation.y=0),e===1&&(R.position.set(1.36,-.16,-n),R.rotation.y=Math.PI/2),e===2&&(R.position.set(-n,-.16,-1.36),R.rotation.y=0),e===3&&(R.position.set(-1.36,-.16,n),R.rotation.y=Math.PI/2),R.updateMatrix(),L.setMatrixAt(z++,R.matrix)}k.add(L);let B=[{pos:[-.58,-.12,1.36],color:2282478,name:`KEY1`},{pos:[0,-.12,1.36],color:1096065,name:`KEY2`},{pos:[.58,-.12,1.36],color:16096779,name:`WKUP`},{pos:[1.36,-.12,0],color:10980346,name:`LED`}],V=B.map(e=>{let t=new n(new v(.25,.09,.1),new u({color:e.color,emissive:e.color,emissiveIntensity:1.2}));return t.position.set(...e.pos),k.add(t),t}),H=new m;k.add(H);let U=[3900150,2282478,1096065,10980346,16096779,6333946];for(let e=0;e<6;e++){let t=e/6*Math.PI*2,r=new n(new v(.52,.06,.28),new u({color:U[e],emissive:U[e],emissiveIntensity:.7,transparent:!0,opacity:.88}));r.position.set(Math.cos(t)*2.35,.32+Math.sin(t*2)*.12,Math.sin(t)*2.35),r.rotation.y=-t,H.add(r)}let W=new n(new a(3.05,.014,8,96),new x({color:3900150,transparent:!0,opacity:.55}));W.rotation.x=Math.PI/2,W.position.y=.15,k.add(W);let G=new m;k.add(G);for(let e=0;e<8;e++){let t=e/8*Math.PI*2,i=new n(new r(.085,0),new u({color:e===2?16096779:2282478,emissive:e===2?16096779:2282478,emissiveIntensity:.9}));i.position.set(Math.cos(t)*3.05,.15,Math.sin(t)*3.05),G.add(i)}let K=w?180:420,q=new Float32Array(K*3);for(let e=0;e<K;e++)q[e*3]=(Math.random()-.5)*16,q[e*3+1]=(Math.random()-.5)*10,q[e*3+2]=(Math.random()-.5)*14;let J=new ee;J.setAttribute(`position`,new h(q,3));let oe=new g(J,new c({color:8246268,size:.035,transparent:!0,opacity:.55,blending:2}));T.add(oe);let Y=[];function se(e){let r={KEY1:0,KEY2:1,WKUP:2,LED:3},i=B[r[e]??0];if(!i)return;let a=new n(new t(.09,12,12),new x({color:i.color,transparent:!0,opacity:.95}));a.position.set(i.pos[0]*2.6,.45,i.pos[2]*2.6),k.add(a),Y.push({mesh:a,target:new o(0,.1,0),t:0}),V[r[e]??0].material.emissiveIntensity=3}let X={...S.hero,tint:new f(S.hero.tint)},Z=new o(...S.hero.pos),ce=new o(0,0,0),Q=new f(S.hero.tint),le=ae,ue=S.hero.spin,de=0,fe=performance.now(),$={x:0,y:0};function pe(e){let t=S[e];t&&(X={...t,tint:new f(t.tint)},ue=t.spin)}function me(e){let t=re[e];t&&(X={...X,pos:t.pos,look:t.look,tint:new f(t.tint)})}function he(e){le=e,e||(fe=performance.now())}function ge(){E.aspect=window.innerWidth/window.innerHeight,E.updateProjectionMatrix(),C.setSize(window.innerWidth,window.innerHeight,!1)}function _e(e){$.x=(e.clientX/window.innerWidth-.5)*2,$.y=(e.clientY/window.innerHeight-.5)*2}window.addEventListener(`resize`,ge,{passive:!0}),window.addEventListener(`pointermove`,_e,{passive:!0});function ve(e){de=requestAnimationFrame(ve);let t=Math.min((e-fe)/1e3,.05);if(fe=e,le)return;let n=e*.001;Z.lerp(new o(...X.pos),1-Math.exp(-t*2.2)),ce.lerp(new o(...X.look),1-Math.exp(-t*2.2)),Q.lerp(X.tint,1-Math.exp(-t*2)),E.position.set(Z.x+$.x*.18,Z.y-$.y*.12,Z.z),E.lookAt(ce),k.rotation.y+=t*ue,H.rotation.y-=t*.12,G.rotation.y+=t*.22,oe.rotation.y+=t*.008,P.emissiveIntensity=.95+Math.sin(n*2.2)*.28,P.emissive.copy(Q),W.material.color.copy(Q),D.color.copy(Q),V.forEach((e,r)=>{e.material.emissiveIntensity+=(1.15-e.material.emissiveIntensity)*Math.min(1,t*4),r===3&&(e.material.emissiveIntensity=1.1+Math.sin(n*3)*.35)});for(let e=Y.length-1;e>=0;e--){let n=Y[e];n.t+=t*2.4,n.mesh.position.lerpVectors(n.mesh.userData.start??(n.mesh.userData.start=n.mesh.position.clone()),n.target,Math.min(n.t,1)),n.mesh.material.opacity=Math.max(0,1-n.t),n.t>=1&&(k.remove(n.mesh),n.mesh.geometry.dispose(),n.mesh.material.dispose(),Y.splice(e,1),P.emissiveIntensity=2.2)}C.render(T,E)}return de=requestAnimationFrame(ve),{setPhase:pe,setFocus:me,pulseSignal:se,setPaused:he,isPaused:()=>le,dispose(){cancelAnimationFrame(de),window.removeEventListener(`resize`,ge),window.removeEventListener(`pointermove`,_e),C.dispose()}}}var C=[{title:`STEP 01 · 输入意图`,code:`> 用户：把这块 STM32 板子配置成番茄时钟

[EDA] 上传 .epro2 / 网表 + BOM
[parser] MCU  STM32G0B1RET6 @ 16 MHz
[parser] PINS PC0=LED, PA0/PD4/PD5=KEY
[parse]  hardware.yaml 已生成（0 conflicts）`,note:`设计真源：嘉立创原理图 / 网表 → 六层 YAML 契约`},{title:`STEP 02 · 可视化编排`,code:`[YAML] hardware.yaml  ·  LQFP64 引脚复用校验通过
[YAML] task.yaml       ·  + pomodoro_task (prio 5, stack 1024)
[YAML] bind.yaml       ·  PA0/PD4/PD5 EXTI → pomodoro_task
[YAML] components.yaml ·  + pomodoro (25 / 5 / 15 min)
[clock] HSI 16 MHz · FreeRTOS tick 1 kHz`,note:`图形编辑与文本编辑双向同步，冲突即时高亮`},{title:`STEP 03 · Luigi 自检与确认`,code:`[Luigi] run_validation → 6 层合并 + 交叉校验
        ✓ 0 CRITICAL · 0 ERROR · 0 WARNING
[Luigi] apply_workspace_config 提案已生成
[card]  待确认 · 应用工作区配置
        影响：覆盖 task/components/bind/params/pubsub
[card]  用户确认 → 已执行（支持撤销本次配置）`,note:`写操作全部经确认卡闸门，引擎校验通过后才落盘`},{title:`STEP 04 · 生成固件工程`,code:`$ parser.cli gen -i hardware.yaml -o pomodoro \\
    --task task.yaml --components components.yaml \\
    --bind bind.yaml --params params.yaml --pubsub pubsub.yaml

[OK] Three-layer merge complete
[OK] Bind cross-reference validation passed
[OK] Pydantic model validation passed
[OK] Generated 48 files · CMakeLists.txt · toolchain.cmake`,note:`内联 hw2c 引擎，Generate 后自动跳转应用内工程视图`},{title:`STEP 05 · 工程视图配置`,code:`[工程视图] src/main.c · pomodoro.c · event_mgr.c
[编译选项] -O2  -g3  -Wall -Wextra
[编译选项] HW2C_FLOAT_PRINTF=ON · --gc-sections
[宏定义]   USE_HAL_DRIVER · HCLK_FREQ=16000000
[导出]     pomodoro_project.zip（源码 + CMake 工程）`,note:`一级视图常驻，切换标签不丢失；修改仅写入导出的 ZIP`},{title:`STEP 06 · 编译 / 烧录 / 调试`,code:`$ cmake -B build -DCMAKE_TOOLCHAIN_FILE=toolchain.cmake
$ cmake --build build -j
[build] pomodoro.elf · pomodoro.bin · pomodoro.hex

[flash] dry-run → 回读对拍 → 写入 0x08000000
[debug] pyOCD gdbserver + GDB/MI · 断点 / 运行控制 / SSE 日志`,note:`烧录与在线调试由 HW2C_ENABLE_FLASH=1 显式开启`}],w=[{key:`focus`,label:`专注`,seconds:1500,color:`#22d3ee`},{key:`short`,label:`短休`,seconds:300,color:`#10b981`},{key:`long`,label:`长休`,seconds:900,color:`#f59e0b`}],ae={task:`# task.yaml — 由 Luigi 提案并确认
project:
  name: pomodoro
  version: "1.0.0"
event_task:
  name: event_task
  entry: vEventTask
  priority: 3
  stack_size: 1024
  queue_depth: 32
app_tasks:
  - name: pomodoro_task
    priority: 5
    stack_size: 1024
behavior:
  initial_state: IDLE
  states:
    - name: IDLE
      transitions:
        - event: BUTTON_SHORT_PRESS
          target: FOCUS
          actions: [ "publish pomodoro_state" ]`,components:`# components.yaml — 番茄时钟业务组件
components:
  - name: pomodoro
    type: PomodoroTimer
    config:
      work_ms: 1500000       # 25 min
      short_break_ms: 300000 # 5 min
      long_break_ms: 900000  # 15 min
      cycles_before_long_break: 4`,bind:`# bind.yaml — 按键中断 → FreeRTOS 任务
bindings:
  - source: PA0
    signal: EXTI_RISING
    event: KEY1_START_STOP
    target: pomodoro_task
  - source: PD4
    signal: EXTI_RISING
    event: KEY2_RESET
    target: pomodoro_task
  - source: PD5
    signal: EXTI_RISING
    event: WKUP_SKIP_PHASE
    target: pomodoro_task
  - source: pomodoro_task
    event: PHASE_CHANGED
    target: PC0`,params:`# params.yaml — 可调运行参数
params:
  work_ms: 1500000
  short_break_ms: 300000
  long_break_ms: 900000
  cycles_before_long_break: 4
  tick_ms: 500`,pubsub:`# pubsub.yaml — 发布订阅主题
topics:
  - name: pomodoro_state
    type: enum
    values: [IDLE, FOCUS, SHORT_BREAK, LONG_BREAK]
  - name: pomodoro_remaining
    type: uint32
    unit: ms`};function T(e){let t=e.confirmed!==!1,n=e.cancelled===!0;return`
<div class="dialog-bubble user"><div class="who">你</div>把这块 STM32 板子配置成番茄时钟：25 分钟专注、5 分钟短休、4 轮后 15 分钟长休，KEY1 启停、KEY2 复位、WKUP 跳过阶段。</div>
<div class="dialog-bubble bot"><div class="who">Luigi</div>已读取工作区：PC0=LED，PA0 / PD4 / PD5 可用作 EXTI 按键。校验通过（5 个覆盖层 + hardware 合并，0 issue）。提交配置：</div>
<div class="dialog-card">
  ${n?`<div class="dc-title cancelled">已取消 · 应用工作区配置</div>未执行任何操作，工作区保持不变。`:t?`<div class="dc-title">已执行 · 应用工作区配置</div>新增 <code>pomodoro_task</code>（prio 5 / stack 1024）、<code>pomodoro</code> 组件与三个按键绑定；hardware.yaml 保持不变。`:`<div class="dc-title pending">待确认 · 应用工作区配置</div>将覆盖 task / components / bind / params / pubsub.yaml 并重载模型；hardware.yaml 保持不变，支持「撤销本次配置」。`}
  ${n?`<div class="dc-actions"><button type="button" class="dc-btn" data-demo-card="reset">重新发起提案</button></div>`:t?`<div class="dc-done">✓ 已应用 5 层 YAML 并重载模型（0 个警告）</div>
         <div class="dc-next">当前固件状态：<code>${e.phaseLabel}</code> · 剩余 <code>${e.clock}</code> · <code>pomodoro_state=${e.topicState}</code> / <code>pomodoro_remaining=${e.remainingMs}</code> ms</div>
         <div class="dc-actions"><button type="button" class="dc-btn primary" data-demo-card="generate">下一步：生成固件 →</button><button type="button" class="dc-btn" data-demo-card="reset">撤销本次配置</button></div>`:`<div class="dc-actions"><button type="button" class="dc-btn primary" data-demo-card="confirm">确认执行</button><button type="button" class="dc-btn" data-demo-card="cancel">取消</button></div>`}
</div>`}var E=2*Math.PI*96;function D(e){let t=Math.max(0,Math.ceil(e));return`${String(Math.floor(t/60)).padStart(2,`0`)}:${String(t%60).padStart(2,`0`)}`}function O({stage:e,onPhaseChange:t}){let n={ring:document.getElementById(`timer-ring`),progress:document.getElementById(`ring-progress`),phase:document.getElementById(`timer-phase`),time:document.getElementById(`timer-time`),cycle:document.getElementById(`timer-cycle`),log:document.getElementById(`signal-log`),body:document.getElementById(`contract-body`),speed:document.getElementById(`demo-speed`),pause:document.getElementById(`demo-pause`),keys:[...document.querySelectorAll(`.hw-key`)],tabs:[...document.querySelectorAll(`.tab-row .tab`)]},r=0,i=1,a=w[0].seconds,o=!0,s=!1,c=Number(n.speed?.value||60),l=`luigi`,u=`pending`,ee=-1;function d(){return w[r]}function f(){return[`FOCUS`,`SHORT_BREAK`,`LONG_BREAK`][r]}function p(){let e=new Date;return[e.getHours(),e.getMinutes(),e.getSeconds()].map(e=>String(e).padStart(2,`0`)).join(`:`)}function m(e){if(!n.log)return;let t=document.createElement(`div`);for(t.innerHTML=`<b>[${p()}]</b> ${e}`,n.log.prepend(t);n.log.children.length>6;)n.log.lastElementChild.remove()}function h(){if(n.body)if(l===`luigi`)n.body.innerHTML=T({confirmed:u===`done`,cancelled:u===`cancelled`,phaseLabel:d().label,clock:D(a),topicState:f(),remainingMs:Math.round(a*1e3)}),n.body.querySelectorAll(`[data-demo-card]`).forEach(t=>{t.addEventListener(`click`,()=>{let n=t.dataset.demoCard;n===`confirm`?(u=`done`,m(`[Luigi] 确认卡已确认 → 已应用 5 层 YAML，引擎校验 0 issue`),e?.pulseSignal(`LED`)):n===`cancel`?(u=`cancelled`,m(`[Luigi] 确认卡已取消 → 未执行任何操作`)):n===`reset`?(u=`pending`,m(`[Luigi] 重新发起 apply_workspace_config 提案`)):n===`generate`&&(m(`[Generate] 调用 hw2c gen → 工程视图已打开（可配置编译选项并导出）`),document.getElementById(`project`)?.scrollIntoView({behavior:`smooth`})),g(!0)})});else{let e=(ae[l]||``).replace(/&/g,`&amp;`).replace(/</g,`&lt;`);n.body.innerHTML=`<pre><code>${e}</code></pre>`}}function g(e=!1){let r=d(),o=Math.ceil(a);!e&&o===ee||(ee=o,n.time&&(n.time.textContent=D(a)),n.phase&&(n.phase.textContent=r.label),n.cycle&&(n.cycle.textContent=`第 ${i} / 4 轮`),n.ring&&(n.ring.dataset.phase=r.key),n.progress&&(n.progress.style.strokeDasharray=String(E),n.progress.style.strokeDashoffset=String(E*(1-a/r.seconds))),t&&t(r.key),h())}function _(t){r===0?i>=4?(r=2,i=1):r=1:(r=0,t===`WKUP`&&r===0&&(i=Math.min(i+1,4))),a=d().seconds,m(`${t} → EXTI → pomodoro_task → publish pomodoro_state=${f()} · remaining=${Math.round(a*1e3)}ms`),e&&e.pulseSignal(`LED`),g(!0)}function v(t){e?.pulseSignal(t);let r=n.keys.find(e=>e.dataset.key===t);r&&(r.classList.add(`pressed`),setTimeout(()=>r.classList.remove(`pressed`),220)),t===`KEY1`?(o=!o,m(`KEY1(PA0) ↓ → EXTI_RISING → pomodoro_task → ${o?`START`:`PAUSE`} · pomodoro_state=${o?f():`IDLE`}`)):t===`KEY2`?(a=d().seconds,m(`KEY2(PD4) ↓ → EXTI_RISING → pomodoro_task → RESET · pomodoro_remaining=${Math.round(a*1e3)}ms`)):t===`WKUP`&&(m(`WKUP(PD5) ↓ → EXTI_RISING → pomodoro_task → SKIP_PHASE`),_(`WKUP`)),g(!0)}n.keys.forEach(e=>e.addEventListener(`click`,()=>v(e.dataset.key))),n.tabs.forEach(e=>e.addEventListener(`click`,()=>{l=e.dataset.layer,n.tabs.forEach(t=>{let n=t===e;t.classList.toggle(`active`,n),t.setAttribute(`aria-selected`,String(n))}),h()})),n.speed?.addEventListener(`change`,()=>{c=Number(n.speed.value)}),n.pause?.addEventListener(`click`,()=>{s=!s,n.pause.textContent=s?`继续演示`:`暂停演示`}),m(`固件启动 · pomodoro_task 就绪 · 主题 pomodoro_state / pomodoro_remaining 已发布`),g(!0);let y=performance.now();function b(e){requestAnimationFrame(b);let t=Math.min((e-y)/1e3,.25);y=e,!(s||!o)&&(a-=t*c,a<=0?_(`TICK`):g())}return requestAnimationFrame(b),{pressKey:v,isPaused:()=>s}}var k=ie(document.getElementById(`stage`)),A=document.getElementById(`webgl-notice`);document.body.classList.contains(`no-webgl`)&&A&&(A.hidden=!1);var j=new IntersectionObserver(e=>{e.forEach(e=>{e.isIntersecting&&(e.target.classList.add(`in`),j.unobserve(e.target))})},{threshold:.12,rootMargin:`0px 0px -40px 0px`});document.querySelectorAll(`.reveal`).forEach(e=>j.observe(e)),document.querySelectorAll(`.hero .reveal`).forEach(e=>e.classList.add(`in`));var M=[...document.querySelectorAll(`section[data-phase]`)],N=new IntersectionObserver(e=>{let t=null;for(let n of e)n.isIntersecting&&(!t||n.intersectionRatio>t.intersectionRatio)&&(t=n);t&&k.setPhase(t.target.dataset.phase)},{threshold:[.15,.35,.55,.75]});M.forEach(e=>N.observe(e));var P={pins:`当前视角：LQFP64 引脚矩阵`,tasks:`当前视角：FreeRTOS 任务环`,luigi:`当前视角：Luigi 校验与确认闸门`,project:`当前视角：CMake 固件工程`,eda:`当前视角：EDA 原理图导入`,debug:`当前视角：GDB/MI 调试通道`},F=document.getElementById(`focus-badge`),I=[...document.querySelectorAll(`.feature-card`)];I.forEach(e=>e.addEventListener(`click`,()=>{I.forEach(t=>t.classList.toggle(`active`,t===e)),k.setFocus(e.dataset.focus),F&&(F.textContent=P[e.dataset.focus]||`当前视角：芯片总览`)}));var L=[...document.querySelectorAll(`.flow-step`)],R=document.getElementById(`flow-console-title`),z=document.getElementById(`flow-console-code`),B=document.getElementById(`flow-console-note`);function V(e){let t=C[e];if(!t)return;L.forEach(t=>t.classList.toggle(`active`,Number(t.dataset.step)===e)),R&&(R.textContent=t.title),z&&(z.textContent=t.code),B&&(B.textContent=t.note);let n=[`hero`,`eda`,`luigi`,`flow`,`project`,`debug`][e];k.setPhase(n)}L.forEach(e=>e.addEventListener(`click`,()=>V(Number(e.dataset.step)))),V(0),O({stage:k});var H=document.getElementById(`motion-toggle`),U=H?.querySelector(`.pause-glyph`),W=k.isPaused?.()??!1;function G(){document.body.classList.toggle(`paused`,W),k.setPaused(W),H&&(H.setAttribute(`aria-label`,W?`恢复 3D 动效`:`暂停 3D 动效`),H.setAttribute(`aria-pressed`,String(W))),U&&(U.textContent=W?`▶`:`❚❚`)}H?.addEventListener(`click`,()=>{W=!W,G()}),G();var K=document.getElementById(`nav-toggle`),q=document.getElementById(`topnav-mobile`);function J(){q&&(q.hidden=!0,K?.setAttribute(`aria-expanded`,`false`),K?.setAttribute(`aria-label`,`展开菜单`),K.textContent=`☰`)}K?.addEventListener(`click`,()=>{let e=q.hidden;q.hidden=!e,K.setAttribute(`aria-expanded`,String(e)),K.setAttribute(`aria-label`,e?`收起菜单`:`展开菜单`),K.textContent=e?`×`:`☰`}),document.addEventListener(`click`,e=>{!q||q.hidden||!q.contains(e.target)&&!K?.contains(e.target)&&J()}),document.addEventListener(`keydown`,e=>{e.key===`Escape`&&J()}),q?.querySelectorAll(`a`).forEach(e=>e.addEventListener(`click`,J));