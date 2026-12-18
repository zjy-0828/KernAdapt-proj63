'use strict'
const $=id=>document.getElementById(id)
const data=JSON.parse($('source').textContent)
const clean=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const num=(x,k=2)=>x==null?'—':Number(x).toLocaleString('en-US',{minimumFractionDigits:k,maximumFractionDigits:k})
const pct=(x,s='%')=>x==null?'—':(x>0?'+':'')+num(x)+s
const micros=v=>num(v/1000,3)
const options=(el,items,a)=>{el.replaceChildren(...items.map(([value,text])=>new Option(text,value)))
 if(a && items.some(([v])=>v===a)) el.value=a}
const cell=(title,body,color='')=>`<div><span class="minor">${clean(title)}</span><strong class="${color}">${clean(body)}</strong></div>`
function table(headers,rows,cls=''){
 const head=headers.map(s=>`<th scope="col">${clean(s)}</th>`).join('')
 const body=rows.map(r=>'<tr>'+r.map((v,i)=>i===0?`<th scope="row">${v}</th>`:`<td>${v}</td>`).join('')+'</tr>').join('')
 return `<div class="scroll" tabindex="0"><table class="${cls}"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`
}
function download(name,rows){
 const csv=rows.map(r=>r.map(x=>'"'+String(x??'').replaceAll('"','""')+'"').join(',')).join('\r\n')
 const url=URL.createObjectURL(new Blob(['\ufeff',csv,'\r\n'],{type:'text/csv;charset=utf-8'}))
 const link=document.createElement('a')
 link.download=name
 link.href=url
 link.click()
 setTimeout(()=>URL.revokeObjectURL(url),2000)
}
const field=(x,y,text,fill='#fff',size=19,weight=500)=>`<text x="${x}" y="${y}" text-anchor="middle" font-size="${size}" font-weight="${weight}" fill="${fill}">${clean(text)}</text>`
function diagram(i,r){
 const rt=i===1,removed=i>=2,placed=i>=4,won=i>=6,done=i===7
 const hi='#7bf1ca',amber='#ffca76',faint='#bad2d7'
 function node(x,name,state,detail,hot,quiet=false){
  const col=hot?amber:quiet?faint:hi
  return `<rect x="${x-84}" y="26" width="168" height="123" rx="14" stroke="${col}" stroke-width="2" fill="${hot?'#4c4335':'#173947'}"${quiet?' stroke-dasharray="6 5"':''}/>`+
    field(x,62,name,col,26,720)+field(x,96,state,'#fff',21,650)+field(x,127,detail,faint,18)
 }
 function edge(x,lock,show,detail){
  const col=show?(rt?amber:hi):'#adc3c7'
  return `<path d="M${x-44} 87h88${show?'m-12 -8 12 8-12 8':''}" fill="none" stroke="${col}" stroke-width="2"${show?'':' stroke-dasharray="4 6"'}/>`+
    field(x,68,lock,col,21,700)+field(x,119,detail,col,18)
 }
 const first=node(89,'H',i===0?'尚未请求':removed?'已撤销':'等待 B','FIFO · 19',!removed&&i>0,removed)
 const second=node(363,'X',done?'已释放':won?'已得 A':placed?'等待交接':'持 B 等 A',rt?'RT · '+r.prio_x:'EXT · '+r.after_x,rt)
 const last=node(637,'L',placed?(i===4?'释放 A 中':'已释放'):i===3?'收到加片':'持有 A',rt?'RT · '+r.prio_l:'EXT · '+r.after_l,rt,placed)
 return `<svg viewBox="0 0 726 178" role="img" aria-label="${clean(steps[i][2])}">${first}${edge(226,'B',i===1,removed?'已撤销':rt?'等待':'未请求')}${second}${edge(500,'A',!placed,placed?'交接':'等待')}${last}</svg>`
}
const steps=[
 ['x_block','确认真实阻塞','X 持 B，再请求 A'],
 ['h_block','递归传递','H 阻塞在 B，优先级传给 X 和 L'],
 ['h_return','撤销后仍在等','H 已返回，X 仍然等 A'],
 ['write','有界加片','LockBoost 写入 L 的当前时间片'],
 ['nest_dsq','后继放置','LockNest 为 X 选择同一 vCPU'],
 ['m_end','后台先完成','后台 M 占用了交接的目标核'],
 ['x_got','首跑与获锁','X 在所选 vCPU 实际运行并取得 A'],
 ['x_b_drop','释放与恢复','X 先释放 A，再释放 B']
]
let index=2
const round=()=>data.rounds[Number($('round').value)]
function play(){
 const {record:r,events}=round()
 const at=name=>events.find(x=>x.label===name)
 const w=at('write'),n=at('nest_dsq')
 const desc=[
  'L 通过 trylock 取得 A。X 的普通请求已挂起，BPF 核对同一后端的持有者和等待节点，补齐原候选缺少的关联。',
  'Linux 把两位普通持锁者从优先级 120 提到 19，实际进入 RT。此时它们由实时调度类管理，LockCoop 没有加片资格。',
  '可中断请求返回 −EINTR。X、L 的有效优先级均回到 120，恢复 EXT。对 A 的普通等待关系仍然有效。',
  `同一持有者的 slice 从 ${num(w.before/1e6,1)} 增至 ${num(w.after/1e6,1)} ms。这是可用额度。长临界区正式比较使用 3.5 ms 参数。`,
  `锚点为 vCPU ${n.anchor}，允许掩码 0x${Number(n.mask).toString(16)} 对应 {1, 2}。已提交到 ${n.selected}，首跑时刻要另查内核切换。`,
  `L 在 +${micros(at('l_drop').relative_ns)} µs 解锁返回。M 在 +${micros(at('m_start').relative_ns)} µs 开始计算，随后完成，X 仍未首跑。`,
  `X 在 +${micros(at('x_switch').relative_ns)} µs 首跑于 vCPU ${r.x_switch_cpu}，随后在 vCPU ${r.x_got_cpu} 取得 A。选核、运行和获锁分别有记录。`,
  `A 在 +${micros(at('x_drop').relative_ns)} µs 完成解锁。B 随后释放，X 与 L 的有效优先级均为 120。全部事件可在下方核对。`
 ]
 const event=at(steps[index][0])
 $('stamp').textContent='+'+micros(event.relative_ns)+' µs'
 $('picture').innerHTML=diagram(index,r)
 $('stage').textContent=steps[index][2]
 $('storyText').textContent=desc[index]
 $('stepCount').textContent=`第 ${index+1} / ${steps.length} 步`
 $('back').disabled=index===0
 $('next').textContent=index===steps.length-1?'从头查看 ↺':'下一步 →'
 $('liveFacts').innerHTML=`<span>持锁者 L <b>${w.owner}</b></span><span>等待者 X <b>${w.waiter}</b></span><span>优先级 <b>${index===1?'19 / 19':'120 / 120'}</b></span>`
 Array.from($('steps').children).forEach((b,j)=>{
   b.setAttribute('aria-pressed',j===index?'true':'false')
   b.innerHTML=`<span>0${j+1}</span>${steps[j][1]}<span>${micros(at(steps[j][0]).relative_ns)} µs</span>`
 })
 $('identity').textContent=`A 0x${r.a} · 后端 0x${r.ab}   /   B 0x${r.b} · 后端 0x${r.bb} · 串口 SHA-256 ${data.boot.serial}`
 const headers=['相对 µs','来源','事件','owner','waiter','前值','后值']
 const fields=['origin','label','owner','waiter','before','after']
 $('eTable').innerHTML=table(headers,events.map(e=>[micros(e.relative_ns),...fields.map(k=>clean(e[k]??'—'))]),'events')
}
function traceSetup(){
 options($('round'),data.rounds.map((r,i)=>[String(i),`第 ${i+1} 轮 · index ${i}`]))
 $('steps').replaceChildren(...steps.map((s,i)=>{
   const b=document.createElement('button')
   b.type='button'
   b.onclick=()=>{index=i;play()}
   return b
 }))
 $('back').onclick=()=>{index=Math.max(0,index-1);play()}
 $('next').onclick=()=>{index=(index+1)%steps.length;play()}
 $('round').onchange=play
 $('exportTrace').onclick=()=>{
  const events=round().events,keys=Array.from(new Set(events.flatMap(Object.keys)))
  download('chain-K4-'+$('round').value+'.csv',[keys,...events.map(e=>keys.map(k=>e[k]))])
 }
 play()
}

const modeText={
 k:'K0 默认 PI　·　K1 仅观测　·　K2 加片　·　K3 同锁放置　·　K4 双开　·　K5 双开但关闭 PI 新增的关联依据',
 r:'F 默认 PI　·　O 仅观测　·　C 为仍处于 EXT 的登记读者提供有界服务　·　L 原 FIFO50 辅助线程',
 a:'A 始终默认 PI　·　B 固定增强（mutex 用 K4，读者用 L）　·　C 由 KernAdapt 选择。逐组实际选择见控制面。'
}
function compare(){
 const scene=$('scene').value,metric=$('metric').value,pair=$('pair').value
 const z=data.tables[scene],t=z.metrics[metric][pair],split=pair.split('/')
 const [name,unit,scale]=data.metrics[metric]
 const amount=v=>num(v/scale,unit==='次'?(v%1?1:0):3)
 const median=a=>{const v=a.slice().sort((x,y)=>x-y);return (v[5]+v[6])/2}
 const neutral=t.unit==='delta',pp=t.unit==='pp'
 const measure=pp?' 个百分点':neutral?' '+unit:'%'
 const values=t.rows.map(r=>r[2]).filter(x=>x!=null)
 const high=Math.max(0,...values.map(Math.abs))
 const improve=values.filter(v=>v>0).length,equal=values.filter(v=>v===0).length
 const worse=values.length-improve-equal
 const sign=v=>v===null?'—':neutral?num(v/scale,unit==='次'&&Number.isInteger(v)?0:2):pct(v,pp?' pp':'%')
 const left=median(t.rows.map(r=>r[0])),right=median(t.rows.map(r=>r[1]))
 $('modes').textContent=modeText[z.kind]
 $('readout').innerHTML=cell(split[0]+' · 启动级中位数',amount(left)+' '+unit)+
  cell(split[1]+' · 启动级中位数',amount(right)+' '+unit)+
  cell(neutral?'配对差值中位数':pp?'配对增量中位数':'配对改善中位数',sign(t.mid),!neutral&&t.mid<0?'rust':'')+
  (neutral?cell('差值可计算',values.length+' / 12 对'):
  cell((pp?'增加':'改善')+' / 持平 / '+(pp?'减少':'退化'),`${improve} / ${equal} / ${worse}${values.length<12?' *':''}`))
 const desc={'0':'未通过计时资格。保留原值，仅描述，不据此主张时延收益。','1':'双方都通过预检稳定性与逐请求读钟门槛。','':'计数、速率或资源指标，不套用逐请求时延门槛。'}
 $('qualification').className=t.gate==='0'?'warn':''
 $('qualification').textContent=desc[t.gate]+(values.length<12?`  * 有 ${12-values.length} 对无法求相对变化。`:'')
 const rows=t.rows.map(([a,b,v],i)=>{
   const wide=high?Math.abs(v)/high*50:0
   const chart=v==null?'—':`<div class="plot" aria-hidden="true"><i class="${v<0?'neg':v===0?'zero':''}" style="width:${wide}%;left:${v<0?50-wide:50}%"></i></div>`
   return [String(i+1).padStart(2,'0'),amount(a),amount(b),chart,sign(v)]
 })
 $('comparison').innerHTML=table(['组',split[0]+' ('+unit+')',split[1]+' ('+unit+')','← 负值　　0　　正值 →',neutral?'原值差':pp?'百分点差':'配对改善'],rows,'pairs')
 const hints={delta:'差值为干预减基准，动作多寡不代表优劣。',higher_pct:'完成量或速率增加为正。',lower_pct:'时延或开销降低为正。',pp:'同核比例增加为正，pp 为百分点，不能推断缓存命中。'}
 $('direction').textContent=hints[t.unit]+(high?` 每项独立对称刻度，范围为 ±${num(high/(neutral?scale:1),3)}${measure}。`:'')+
    (scene==='quiet'&&metric==='m.migrations'?' 夹具每轮先把 X 迁回 CPU2。':'')
 $('exportPair').onclick=()=>download([scene,metric,pair.replace('/','-')].join('-')+'.csv',
   [['scene','metric','unit','gate','block',split[0],split[1],'paired_change'],...t.rows.map((r,i)=>[scene,metric,t.unit,t.gate,i+1,...r])])
}
function metricSetup(next){
 const z=data.tables[$('scene').value],metrics=z.metrics
 const pairs=metrics[$('metric').value]
 options($('pair'),data.pairs[z.kind].filter(p=>p in pairs).map(p=>[p,p.replace('/',' → ')]),next)
 compare()
}
function sceneSetup(){
 const n=$('scene').value,z=data.tables[n]
 const key={quiet:'m.same_pct',hot:'m.same_pct',periodic:'m.ordinary_rate',handoff:'m.same_pct',clients:'m.ordinary_rate'}[n]||'t.wait.p50'
 options($('metric'),Object.keys(z.metrics).map(k=>[k,data.metrics[k][0]]),key)
 metricSetup(n==='quiet'?'K1/K3':n.endsWith('-fifo')?'F/L':null)
}
function setupComparisons(){
 options($('scene'),Object.keys(data.labels).filter(k=>k in data.tables).map(k=>[k,data.labels[k]]))
 $('scene').onchange=sceneSetup
 $('metric').onchange=()=>metricSetup($('pair').value)
 $('pair').onchange=compare
 sceneSetup()
}
function reader(){
 const v=data.peer
 $('readerProof').innerHTML=`<div><span class="minor">真实等待 · 写者 W</span><strong>TID ${v.writer}</strong><p>rwsem，两名登记读者。首轮写者已在 guard 等待。</p></div>
 <div><span class="minor">直接获赠 · R0</span><strong>prio ${v.primary_prio}</strong><p>TID ${v.primary} 进入 RT，真实捐赠由 Linux 管理。</p></div>
 <div><span class="minor">仍属 EXT · R1</span><strong>prio ${v.peer_prio}</strong><p>TID ${v.peer} 在 vCPU ${v.cpu} 面对已入队的 ${v.load_tid}，获 ${num((v.after-v.before)/1e6,1)} ms 额度。</p></div>`
}
function policy(){
 const list=data.decisions.filter(v=>v.scene===$('policyScene').value)
 const chosen=arm=>list.filter(v=>v.arm===arm)
 const C=chosen('C'),B=chosen('B')
 const sum=(arr,k)=>arr.reduce((v,r)=>v+Number(r[k]),0)
 const count=C.filter(v=>v.verdict==='rollback').length
 const headlines='B 启动辅助服务 '+sum(B,'service')+' 次，C 启动 '+sum(C,'service')+' 次。C 的实测恢复 '+count+' 次。'
 const fees='12 次前置观测合计 '+num(sum(C,'profile_ns')/1e9,1)+' s，三种清单的决策及守卫合计 '+num(sum(C,'decision_and_guard_ns')/1e6,1)+' ms，另计确认启动 '+num(sum(C,'confirmation_ns')/1e9,1)+' s。'
 $('policyText').textContent=headlines+fees+' 用时均按 WSL 宿主单调钟，仅作描述。'
 const verdict={default:'默认',rollback:'回退',keep:'保持'}
 $('policyRows').innerHTML=table(['组','A','B','C 决策','C 派工','评价','确认配置','评价原因或选择依据'],
  C.map((v,i)=>[v.block,'K0',clean(B[i].chosen),clean(v.chosen),v.jobs,verdict[v.verdict],clean(v.applied_next),clean(v.reasons||v.reason)]))
}
function control(){
 if(!data.decisions.length){$('policyBody').textContent='预览 · 此处不展示未完成批次。';return}
 const names=Array.from(new Set(data.decisions.map(v=>v.scene)))
 options($('policyScene'),names.map(n=>[n,data.labels[n]]))
 $('policyScene').onchange=policy
 policy()
}
traceSetup()
setupComparisons()
reader()
control()
$('print').onclick=()=>window.print()
document.documentElement.classList.add('js')
