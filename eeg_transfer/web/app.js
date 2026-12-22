const $=q=>document.querySelector(q), all=q=>document.querySelectorAll(q)
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')
let token=sessionStorage.eegToken||'', state, page=0, selected='', job='', runs=[], runID=''
const tabs=['研究概览','数据准备','实验设计','运行实验','任务日志','结果与资料']
const actions={tests:'运行测试',verify:'校验原始数据',download:'下载并接入',audit:'重新审计',school:'生成展示计划',prepare:'生成完整计划',smoke:'四步冒烟',summary:'汇总所选清单',train:'单次训练'}
const labels={running:'运行中',complete:'已完成',failed:'失败',interrupted:'中断',stopping:'停止中',stopped:'已停止'}
const act=(a,n='',disabled=false)=>`<button data-act="${a}" data-n="${n}" ${disabled?'disabled':''}>${actions[a]}</button>`
const pill=(s,ok=true)=>`<span class="pill ${ok?'':'muted'}">${esc(s)}</span>`
const stats=items=>'<div class="stats">'+items.map(([name,v])=>`<section><small>${name}</small><b>${esc(v)}</b></section>`).join('')+'</div>'
const table=(heads,rows)=>`<div class="table"><table><thead><tr>${heads.map(x=>'<th>'+x+'</th>').join('')}</tr></thead><tbody>${rows.map(r=>'<tr>'+r.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`
const go=(p,s)=>`<button class="primary" data-go="${p}">${s}　→</button>`
const doc=(path,name)=>`<button data-file="${esc(path)}">${esc(name)}</button>`
const ready=()=>state.subjects.filter(s=>s.raw&&s.processed).length
const current=()=>state.manifests.find(m=>m.path===selected)
function error(e){const target=$('#auth').open?$('#auth p[role]'):$('#error');target.hidden=false;target.textContent=e.message;target.scrollIntoView()}
async function api(path,data){
 const res=await fetch('/api/'+path,{headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},method:data?'POST':'GET',body:JSON.stringify(data)})
 const value=await res.json()
 if(!res.ok){if(res.status===401&&!$('#auth').open)$('#auth').showModal();throw Error(value.error)}
 return value
}
async function sync(){
 state=await api('overview')
 const lastPlan=state.jobs.filter(j=>['school','prepare'].includes(j.action)&&j.state==='complete').at(-1)
 if(page!==3 && lastPlan && lastPlan.id!==sync.lastPlan){
  sync.lastPlan=lastPlan.id
  if(state.manifests.some(m=>m.path===lastPlan.output+'/rq1-manifest.json'))selected=lastPlan.output+'/rq1-manifest.json'
 }
 if(!current())selected=(state.manifests.filter(m=>m.school&&m.available).at(-1)||state.manifests.filter(m=>m.available).at(-1)||state.manifests.at(-1))?.path||''
 $('#foot').textContent=state.root+'　·　Python '+state.python+'　·　'+state.gpu
}
function montage(){
 const rows=[['Fz'],['FC3','FC1','FCz','FC2','FC4'],['C5','C3','C1','Cz','C2','C4','C6'],['CP3','CP1','CPz','CP2','CP4'],['P1','Pz','P2'],['POz']]
 const eight='Fz FC3 FC4 C3 Cz C4 CPz Pz'.split(' ')
 return `<div><svg viewBox="0 0 320 254" role="img" aria-label="22个电极示意，浅绿为固定八导联"><g fill="none" stroke="#76a5a1"><circle cx="160" cy="130" r="121"/><path d="M144 10L160 1L176 10M39 106Q17 130 39 154M281 106Q303 130 281 154"/><path opacity=".4" stroke-dasharray="4 5" d="M160 10V250M39 117H281"/></g>${rows.map((r,i)=>r.map((n,j)=>`<g transform="translate(${160+(j-(r.length-1)/2)*34} ${[34,76,117,158,197,232][i]})"><circle r="15" fill="${eight.includes(n)?'#c7edb8':'#31585d'}" stroke="#88aea8"/><text text-anchor="middle" y="4" font-size="11" fill="${eight.includes(n)?'#10383b':'white'}">${n}</text></g>`).join('')).join('')}</svg><div class="row legend">🟢 固定 8 导联　○ 其余 14 导联 · 位置示意</div></div>`
}
function groups(){return `<section><h2>三组如何比较</h2><p>每个色块代表一类更新。绿色为 22 导联，橙色为 8 导联。实际训练按固定随机顺序交错。</p>${[['A0　完整组',1000,0],['A2　混合组',500,500],['A2_exposure　曝光匹配组',500,0]].map(([g,a,b])=>`<b>${g}</b>　${a} + ${b} 步<div class="bar" style="width:${(a+b)/10}%"><i style="width:${100*a/(a+b)}%"></i></div>`).join('')}<small>先比较同为 1,000 步的 A2 和 A0，再比较拥有相同 500 次完整导联更新的 A2 和曝光匹配组。</small></section>`}
function overview(){
 const m=current(), next=ready()<9?1:!m?.available?2:3
 return `<div class="hero"><div><small>EEG LAB　 /　 运动想象脑电研究</small><h1>混入 8 导联数据，<br>会影响 22 导联重建吗？</h1><p>用同一批脑电记录模拟两种采集条件。把部分电极遮住，让模型补回波形，再用另一天的记录检验误差。</p>${go(next,['','准备数据','选择实验方案','查看实验清单'][next])}</div>${montage()}</div>
 ${stats([['本机数据齐备',ready()+' / 9 人'],['所选清单 · 可用项',m?.available||0],['进程完成 · 含仅验证',m?.completed||0]])}
 <div class="grid">${groups()}<section><h2>实验路线</h2>${['检查数据与试次','读懂对照组和指标','选择单项运行','查看训练曲线','汇总与解释结果'].map((t,i)=>`<div class="line"><span>0${i+1}　${t}</span><button data-go="${i+1}">进入 →</button></div>`).join('')}</section></div>`
}
function dataPage(){return `<h1>数据准备</h1><p>先校验 18 份 MAT。接入 S01 后做四步冒烟，再接入其余受试者。下表划分栏以历史审计中的试次数为准。</p>
<section><div class="row">${act('verify')}${act('tests')}${act('smoke','',!state.subjects[0].processed)}</div>
${state.subjects.some(s=>s.pointer)?'<p>疑似 LFS 指针或残缺文件。请先在项目目录执行 git lfs install 和 git lfs pull origin work。</p>':''}
${table(['编号','原始 T / E','处理后','训练 / 验证 / 测试（次）','操作'],state.subjects.map((s,i)=>[s.subject,pill(s.raw?'已找到':s.pointer?'检查 LFS':'缺失',s.raw),pill(s.processed?'已生成':'待生成',s.processed),['train','validation','test'].map(k=>s.splits[k]??'—').join(' / '),act('download',i+1,s.processed||s.pointer)+' '+act('audit',i+1,!s.raw)+' '+(s.audit?doc(s.audit,'历史审计'):'')]))}</section><div id="document"></div>`}
function design(){return `<h1>实验设计</h1><p>假设在总更新次数相同时，混合训练可能增大完整导联的重建误差。结果也可能持平或改善。</p>
<div class="grid">${groups()}<section><h2>哪些条件保持一致？</h2><p>每人各自训练。T 场次按试次分训练和验证，E 场次只做最终评价。统一模型 V2、初始化、窗口、评价遮罩和学习率。</p><h3>如何判断好坏？</h3><p>完整记录每窗遮住 6 个电极，计算所有目标采样点的均方根误差（RMSE）。A2 减 A0 为正表示混合组误差更大。分区比较只作探索。</p></section></div>
<section><h2>先选定方案，再查看测试结果</h2><p>高中展示版 · 9 人 × 2 个固定种子 × 3 组，共 54 项。完整研究版 · 9 人 × 3 个种子 × 10 组，共 270 项。生成计划不会开始训练。</p>
<div class="row">${act('school','',ready()!=9)}${act('prepare','',ready()!=9)}${doc('docs/RESEARCH.md','研究指导')}${doc('configs/school.json','展示参数')}${doc('reports/phase3/protocol-lock.json','历史协议锁')}</div>${ready()!=9?'需先完成九人数据接入。':''}</section><div id="document"></div>`}
function experiments(){return `<h1>运行实验</h1><p>按清单逐项执行。建议先在数据准备页做四步冒烟，避免正式输出被试运行占用。</p><section>
<select id="manifest" aria-label="实验清单">${state.manifests.map(m=>`<option value="${esc(m.path)}" ${selected===m.path?'selected':''}>${m.school?'展示':'完整'} · ${m.available}/${m.runs} 可用 · ${esc(m.path)}</option>`).join('')}</select>
<div class="row"><select id="subject" aria-label="受试者"><option value="">全部受试者</option>${state.subjects.map((s,i)=>`<option value="${i+1}">${s.subject}</option>`).join('')}</select><select id="group" aria-label="实验组"></select>${act('summary')}</div><div id="runs"></div></section>`}
async function fetchRuns(){
 const path=selected
 if(!path)return
 $('#runs').textContent='正在读取运行清单…'
 const list=await api('runs?manifest='+encodeURIComponent(path))
 if(page!==3||path!==selected)return
 runs=list
 $('#group').innerHTML='<option value="">全部组别</option>'+[...new Set(runs.map(r=>r.group))].map(g=>'<option>'+esc(g)+'</option>').join('')
 $('#group').onchange=$('#subject').onchange=filter
 filter()
}
function filter(){
 const rows=runs.filter(r=>(!$('#group').value||$('#group').value===r.group)&&(!$('#subject').value||+$('#subject').value===r.subject))
 $('#runs').innerHTML=table(['运行编号','种子','组别','状态','操作'],rows.map(r=>[esc(r.id),esc(r.seed),esc(r.group),pill(r.state,r.state==='已评价'),`<button data-run="${esc(r.id)}" ${r.state==='待运行'?'':'disabled'}>启动单项</button>`]))
}
function jobs(){
 if(!state.jobs.some(j=>j.id===job))job=state.jobs.at(-1)?.id
 return `<h1>任务日志</h1><div class="row">${act('tests')}${act('smoke','',!state.subjects[0].processed)}</div>
 <div class="grid" style="direction:rtl"><section dir="ltr" id="detail">选择任务查看日志。</section><section dir="ltr"><h2>本机任务</h2>${state.jobs.slice().reverse().map(j=>`<div class="line"><button data-job="${esc(j.id)}">${esc(actions[j.action])}<br><small>${esc(j.id)}</small></button>${pill(labels[j.state],j.state==='complete')}${j.state==='running'?'<button data-stop="'+esc(j.id)+'">停止</button>':''}</div>`).join('')||'还没有任务。'}</section></div>`
}
function results(d){
 if(!d)return ''
 const stats=d.statistics
 if(stats?.primary){
  const fmt=n=>Number(n).toFixed(3)
  const rows=stats.subjects
  const max=Math.max(...rows.map(r=>Math.abs(r.delta)),1e-9)
  return `<h2>跨场次重建误差 · µV</h2><p>混合组减完整组平均差 ${fmt(stats.primary.mean_delta)} µV，95% 区间 [${stats.primary.ci95_percentile.map(fmt).join(', ')}]。9 人中有 ${stats.worse} 人误差增大。</p>
  <svg viewBox="0 0 480 260" class="chart"><text x="70" y="16">← 混合组更低</text><text x="295" y="16">混合组更高 →</text><path stroke="#557" d="M235 24V258"/>${rows.map((r,i)=>`<text x="4" y="${43+i*25}">S0${r.subject}</text><rect x="${235+Math.min(0,r.delta/max*156)}" y="${31+i*25}" width="${Math.abs(r.delta/max*156)}" height="14" fill="${r.delta>0?'#c47739':'#18816c'}"/><text x="410" y="${43+i*25}">${fmt(r.delta)}</text>`).join('')}</svg>
  <p>曝光匹配比较平均差 ${fmt(stats.mean_control)} µV。总步数不同，无法由此确认梯度冲突。</p>
  ${table(['人','A0','A2','曝光组','A2−A0','A2−曝光组','组内8差','组外14差'],rows.map(r=>[r.subject,...['A0','A2','A2_exposure','delta','control','inside8','outside14'].map(k=>fmt(r[k]))]))}`
 }
 if(d.complete===false)return '<p>有 '+d.available_test_runs+' / '+d.expected_runs+' 项完整评价，尚缺 '+d.missing_runs.length+' 项。暂不统计组间差异。</p>'
 if(d.validation_random25?.overall)return '<p>验证集 RMSE '+(d.validation_random25.overall.rmse_V*1e6).toFixed(3)+' µV。仅用于检查模型。</p>'
 return ''
}
async function detail(){
 const id=job
 if(!id)return
 const d=await api('job?id='+encodeURIComponent(id))
 if(page!==4||job!==id)return
 const a=d.metrics.map(r=>r.loss), hi=Math.max(...a),lo=Math.min(...a)
 $('#detail').innerHTML=`<h2>${esc(actions[d.job.action])} · ${labels[d.job.state]}</h2><small>退出码 ${d.job.returncode??'—'}　${esc(d.job.output)}</small>
 ${a.length?`<h3>训练损失 · 最近 ${a.length} 步</h3><svg viewBox="0 0 500 115" class="chart"><polyline fill="none" stroke="#197363" stroke-width="2" points="${a.map((v,i)=>[5+490*i/Math.max(a.length-1,1),105-95*(v-lo)/(hi-lo||1)].join(',')).join(' ')}"/></svg>第 ${d.metrics.at(-1).optimizer_step} 步　loss ${a.at(-1).toFixed(4)}　梯度 L2 ${d.metrics.at(-1).gradient_norm_l2.toFixed(4)}`:''}
 <pre class="log">${esc(d.log||'暂无终端输出')}</pre>${results(d.evaluation)}
 <details><summary>命令与结果原文</summary><pre>${esc(d.job.command.join(' '))}\n${esc(JSON.stringify(d.evaluation,null,2))}</pre></details>`
}
function library(){
 const files=state.files.slice().sort((a,b)=>Number(b.endsWith('summary.json'))-Number(a.endsWith('summary.json')))
 return `<h1>结果与资料</h1><p>在运行实验页汇总所选清单。展示版全部完成后，这里会显示每人差值图。历史验证与冒烟记录不能代替正式结果。</p><section><select aria-label="资料文件" id="files"><option value="">选择文件</option>${files.map(f=>`<option>${esc(f)}</option>`).join('')}</select><div class="row">${doc('docs/RESEARCH.md','研究指导')}${doc('docs/CONSOLE.md','操作手册')}${doc('docs/DATASET.md','数据说明')}</div></section><div id="document"></div>`
}
async function openFile(path){
 if(!path)return
 const f=await api('file?path='+encodeURIComponent(path))
 let d
 try{d=JSON.parse(f.content)}catch{}
 if(!$('#document'))return
 $('#document').innerHTML='<section><h2>'+esc(path)+'</h2>'+results(d)+'<pre>'+esc(f.content)+'</pre></section>'
 $('#document').scrollIntoView()
}
function render(){
 $('nav').innerHTML=tabs.map((t,i)=>`<button class="${page===i?'on':''}" data-go="${i}">${t}</button>`).join('')
 $('article').innerHTML=[overview,dataPage,design,experiments,jobs,library][page]()
 if(page===3){$('#manifest').onchange=e=>{selected=e.target.value;fetchRuns().catch(error)};fetchRuns().catch(error)}
 if(page===4)detail().catch(error)
 if(page===5)$('#files').onchange=e=>openFile(e.target.value).catch(error)
}
async function launch(body){
 const j=await api('jobs',body)
 job=j.id;page=4
 await sync();render()
}
document.onclick=async e=>{
 const b=e.target.closest('button')
 if(!b)return
 const x=b.dataset
 $('#error').hidden=true
 try{
 if(x.go!=null&&state){page=+x.go;await sync();render();scrollTo(0,0)}
 if(x.file)await openFile(x.file)
 if(x.act)await launch({action:x.act,subject:Number(x.n),manifest:$('#manifest')?.value||selected})
 if(x.job){job=x.job;await detail()}
 if(x.stop&&window.confirm('停止后保留已有文件，不能从该步直接续训。确定停止？')){await api('stop',{id:x.stop});await sync();render()}
 if(x.run){runID=x.run;$('#confirm').dataset.manifest=selected;$('#confirm h2').textContent=runID;$('#confirm form').reset();$('#test').required=current().school;$('#hint').textContent=(current().school?'展示版须勾选最终评价。':'仅验证将占用当前输出目录，无法用于最终汇总。')+'请输入「启动单个正式实验」';$('#confirm').showModal()}
 }catch(err){error(err)}
}
$('#confirm form').onsubmit=e=>{e.preventDefault();$('#confirm').close();launch({action:'train',run_id:runID,manifest:selected,evaluate_test:$('#test').checked,confirmation:$('#phrase').value}).catch(error)}
$('#cancel').onclick=()=>$('#confirm').close()
$('#login').onclick=()=>$('#auth').showModal()
async function connect(){
 await sync();sessionStorage.eegToken=token;$('#auth').close();render()
}
$('#auth form').onsubmit=e=>{e.preventDefault();token=$('#auth input').value.trim();connect().catch(error)}
if(token)connect().catch(error);else $('#auth').showModal()
setInterval(async()=>{
 if(!state||$('dialog[open]'))return
 try{
 const before=JSON.stringify(state.jobs)
 await sync()
 if(before!==JSON.stringify(state.jobs)&&[0,1,4].includes(page))render()
 else if(page===4&&state.jobs.some(j=>j.id===job&&j.state==='running'))await detail()
 }catch(e){error(e)}
},4500)
