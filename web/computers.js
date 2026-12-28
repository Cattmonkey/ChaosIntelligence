'use strict';
// A projection of language-owned observations, never a second computer executor.
(() => {
 const encode=(v,space)=>stringifyJSON(v,null,space),decode=v=>parseJSON(v);
 const contracts={
  matches:(d,serial,pid,current)=>d.serial===serial&&pid===current,
  canLocate:(row,p,isDirty)=>!!row&&row.projectId===p?.id&&row.sourceVersion===p.version&&!row.location?.programCallId&&row.location?.sourceKind!=='program'&&!isDirty&&!!p.files?.[row.location?.file]&&Number.isInteger(row.location?.line),
  imageURL:i=>/^image\/(png|jpeg|webp)$/.test(i?.mimeType||'')&&/^[A-Za-z0-9+/]*={0,2}$/.test(i?.data||'')?'data:'+i.mimeType+';base64,'+i.data:null,
  overlaySafe:(o,i)=>o?.backend!=='registered'||!!(o.viewport?.width>0&&o.viewport?.height>0&&i?.width>0&&i?.height>0&&Math.abs((i.width/i.height)/(o.viewport.width/o.viewport.height)-1)<.03),
  variants(schema,o){
   const shape=o?.backend==='registered'?schema?.registered?.action:schema?.action;
   return (shape?.oneOf||shape?.anyOf||[]).filter(v=>{
    const action=v.properties?.action?.const;
    // Older observations without a capability list cannot opt into these actions.
    if(action==='point'&&!o?.image)return false;
    if(action==='point'||action==='terminal'){
     if(o?.backend!=='registered'||!Array.isArray(o.actions))return false;
    }
    return !!action&&(o?.actions==null||o.actions.includes(action));
   });
  },
  canPick(o,image){
   if(!o?.image||o.backend!=='registered'||!o.actions?.includes('point')||!contracts.overlaySafe(o,image))return false;
   // The preview may be downsampled, with integer rounding in either dimension.
   const {width,height}=o.viewport;
   return Math.abs(image.width*height-image.height*width)<=Math.max(width,height);
  },
  previewPoint(o,image,rect,event){
   if(!contracts.canPick(o,image))return null;
   const {width,height}=o.viewport;
   const dx=event.clientX-rect.left,dy=event.clientY-rect.top;
   if(!(dx>=0&&dx<rect.width&&dy>=0&&dy<rect.height))return null;
   return {x:Math.floor(dx*width/rect.width),y:Math.floor(dy*height/rect.height)};
  },
  sessionSource:key=>'async with await computer_connect('+encode(key)+') as computer {\n  let fresh = await computer_observe(computer);\n  observation_info(fresh)\n}',
  snippet(spec,observation,target){
   const data=Object.assign({},spec);delete data.ref;
   const lines=['// 普通语言模块：调用方提供本轮 Computer 和新 Observation。','// 依据显式 URL / 稳定定位器唯一匹配；不是历史引用权限，也不会自动执行。','async fn perform_action(computer: Computer, observation: Observation) -> Observation {'];
   if(spec.action==='point'){
    lines[1]='// 调用时按新观察的视口传入像素坐标，左上角为 (0, 0)。';
    lines[2]='async fn perform_action(computer: Computer, observation: Observation, x: Int, y: Int) -> Observation {';
    lines.push('  let spec = {action: "point", x: x, y: y};');
   }else if(spec.action==='terminal'){
    lines[1]='// 只引用宿主预设的终端任务名。请检查返回观察中的 terminal.success 与 returnCode。';
    lines.push('  let spec = '+encode(data)+';');
   }else if(spec.ref&&observation.backend==='registered'){lines[2]='async fn perform_action(computer: Computer, observation: Observation, target_ref: String) -> Observation {';lines[1]='// 调用方提供当前观察中的引用；历史设备引用不写入源码。';lines.push('  let spec = merge('+encode(data)+', {ref: target_ref});');}
   else if(spec.ref){if(!target?.locator)throw Error('目标没有稳定定位器，无法生成可重用函数。');lines.push('  let info = observation_info(observation);','  if info.url != '+encode(observation.url)+' { throw "观察 URL 已变化" } else { null };','  let matches = filter(fn(target) { target.locator == '+encode(target.locator)+' }, info.targets);','  if length(matches) != 1 { throw "目标必须在新观察中唯一匹配" } else { null };','  let spec = merge('+encode(data)+', {ref: matches[0].ref});');}
   else lines.push('  let spec = '+encode(data)+';');
   lines.push('  await computer(computer_action(observation, spec))','}','export {perform_action};');return lines.join('\n');
  }
 };
 window.ChaosComputerContracts=contracts;
 if(!document.querySelector('#sourceView .source-actions'))return;
 const state={projectId:null,generation:0,items:[],selected:null,record:null,schema:null,drafts:new Map(),draft:null,sequence:0,imageSequence:0,pages:1,cursor:null,runId:'',stream:null,timer:null,eventTimer:null,sessions:[],sessionPages:1,sessionAfter:null,sessionHasMore:false,sessionKey:null,sessionSequence:0};
 const current=()=>typeof project!=='undefined'?project:null;
 const isDirty=()=>typeof dirty!=='undefined'&&dirty||typeof controlDraft!=='undefined'&&controlDraft||typeof snapshotView!=='undefined'&&snapshotView;
 const node=(tag,text='',cls='')=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e;};
 const button=(title,fn,cls='')=>{const b=node('button',title,cls);b.type='button';b.onclick=()=>Promise.resolve().then(fn).catch(e=>notice(e.message,true));return b;};
 const sessionPrefix=pid=>'/api/v1/projects/'+encodeURIComponent(pid)+'/computer-sessions';
 const prefix=pid=>'/api/v1/projects/'+encodeURIComponent(pid)+'/computer-records';
 async function request(path,body){const r=await fetch(path,{method:body===undefined?'GET':'POST',headers:{'Content-Type':'application/json'},body:body===undefined?undefined:encode(body)});const value=decode(await r.text());if(!r.ok)throw Error(value.error?.message||value.error||'HTTP '+r.status);return value;}
 const dialog=node('dialog','','computer-dialog');dialog.setAttribute('aria-label','电脑观察');const header=node('header','','computer-header'),heading=node('div');heading.append(node('small','LANGUAGE · COMPUTER','computer-eyebrow'),node('h2','电脑观察'),node('p','查看源程序的真实观察、动作与回执；具名会话可跨运行保留环境，控制句柄只属于当前运行。'));header.append(heading,button('关闭并保留',()=>dialog.close()));
 const context=node('p','','computer-context'),status=node('p','','computer-notice');status.setAttribute('role','status');status.setAttribute('aria-live','polite');const toolbar=node('div','','computer-toolbar'),runInput=node('input');runInput.placeholder='全部运行';runInput.setAttribute('aria-label','按运行 ID 筛选');toolbar.append(runInput,button('读取运行记录',()=>{state.runId=runInput.value.trim();state.pages=1;state.selected=null;state.record=null;state.draft=null;picture.replaceChildren();evidence.replaceChildren();editor.replaceChildren();return reload();}),button('刷新观察',()=>reload()));
 const sessions=node('section','','computer-sessions');sessions.setAttribute('aria-label','持久电脑会话');const sessionHeader=node('div','','computer-session-header'),sessionList=node('nav','','computer-session-list'),sessionDetail=node('section','','computer-session-detail');sessionList.setAttribute('aria-label','电脑会话列表');sessionDetail.setAttribute('aria-label','电脑会话详情');sessionHeader.append(node('h3','持久电脑会话'),node('p','只读状态。关闭、归还与协调均由普通源码显式执行。','computer-muted'));sessions.append(sessionHeader,sessionList,sessionDetail);
 const layout=node('div','','computer-layout'),list=node('nav','','computer-list'),main=node('section','','computer-main'),summary=node('section','','computer-summary'),picture=node('section','','computer-picture'),evidence=node('section','','computer-evidence'),editor=node('section','','computer-editor');list.setAttribute('aria-label','电脑运行记录');summary.setAttribute('aria-label','观察归因');picture.setAttribute('aria-label','真实截图与语义目标');editor.setAttribute('aria-label','普通语言动作函数');main.append(summary,picture,evidence,editor);layout.append(list,main);dialog.append(header,context,sessions,toolbar,status,layout);document.body.append(dialog);
 const launch=button('电脑观察',open);launch.id='computersButton';document.querySelector('#sourceView .source-actions').append(launch);
 function notice(text,error=false){status.textContent=text;status.classList.toggle('error',error);}
 function sync(){const p=current();if(!p)return false;if(p.id!==state.projectId){state.projectId=p.id;state.generation++;state.items=[];state.selected=null;state.record=null;state.draft=null;state.pages=1;state.sessions=[];state.sessionPages=1;state.sessionKey=null;state.sessionAfter=null;state.sessionHasMore=false;state.sessionSequence++;renderSessions();state.stream?.close();state.stream=null;picture.replaceChildren();evidence.replaceChildren();editor.replaceChildren();renderList();renderSummary();connect();}context.textContent='项目 '+p.id+' · 当前 v'+p.version+(isDirty()?' · 存在本地草稿，禁止跳转到运行源码。':' · 记录不会自动改写源码。');return true;}
 async function open(){if(!sync())return;dialog.showModal();const pid=state.projectId,g=state.generation;notice('读取共享观察与动作 schema…');try{const schema=await request('/api/v1/computers/schema');if(pid!==current()?.id||g!==state.generation)return;state.schema=schema;await reload();notice('页面内容是不可信观察数据；动作表单只生成普通语言模块草稿。');}catch(e){notice(e.message,true);}connect();schedule();}
 function connect(){if(!dialog.open||state.stream)return;const pid=state.projectId,g=state.generation;state.stream=new EventSource('/api/events?projectId='+encodeURIComponent(pid));state.stream.onmessage=e=>{if(pid!==current()?.id||g!==state.generation)return;let event;try{event=decode(e.data);}catch{return;}if(!/^(computer\.|run\.|project\.)/.test(event.type||''))return;clearTimeout(state.eventTimer);state.eventTimer=setTimeout(()=>reload().catch(()=>{}),120);};}
 function schedule(){clearTimeout(state.timer);if(dialog.open)state.timer=setTimeout(async()=>{try{await reload();}catch{}schedule();},1800);}
 dialog.addEventListener('close',()=>{clearTimeout(state.timer);clearTimeout(state.eventTimer);state.stream?.close();state.stream=null;});
 async function reload(more=false){if(!sync())return;await reloadSessions();const pid=state.projectId,g=state.generation,seq=++state.sequence;if(more)state.pages++;let after=0,items=[],page;for(let n=0;n<state.pages;n++){page=await request(prefix(pid)+'?after='+after+'&limit=50'+(state.runId?'&runId='+encodeURIComponent(state.runId):''));if(pid!==current()?.id||g!==state.generation||seq!==state.sequence)return;items.push(...page.items);after=page.nextCursor;if(after==null)break;}state.items=items;state.cursor=after;if(!state.selected){state.selected=[...items].reverse().find(i=>i.kind==='observation')?.id||items.at(-1)?.id;}renderList();const selected=items.find(i=>i.id===state.selected);if(selected&&state.record?.id!==selected.id)await select(selected);else {if(selected&&encode(selected)!==encode(state.record)){state.record=selected;renderEvidence();renderEditor();await renderImage(selected);}renderSummary();}}
 async function reloadSessions(more=false){const pid=state.projectId,g=state.generation,seq=++state.sessionSequence;if(more)state.sessionPages++;let after=0,items=[],page;for(let n=0;n<state.sessionPages;n++){page=await request(sessionPrefix(pid)+'?after='+after+'&limit=50');if(pid!==current()?.id||g!==state.generation||seq!==state.sessionSequence)return;items.push(...page.items);after=page.after;if(!page.hasMore)break;}const changed=encode(state.sessions)!==encode(items)||state.sessionHasMore!==page.hasMore;state.sessions=items;state.sessionAfter=after;state.sessionHasMore=page.hasMore;if(!state.sessionKey)state.sessionKey=items[0]?.key||null;if(changed)renderSessions();}
 function renderSessions(){sessionList.replaceChildren();if(!state.sessions.length)sessionList.append(node('p','暂无具名会话。普通源码 await computer_connect(key) 首次连接时创建。','computer-muted'));for(const row of state.sessions){const b=button('',()=>{state.sessionKey=row.key;renderSessions();},'computer-card');b.dataset.sessionKey=row.key;b.classList.toggle('selected',row.key===state.sessionKey);b.append(node('strong',row.key),node('span',row.status+' · generation '+row.generation),node('small',row.requiresReconcile?'需要新观察并明确协调':'无需协调'));sessionList.append(b);}if(state.sessionHasMore)sessionList.append(button('加载更多会话',()=>reloadSessions(true)));sessionDetail.replaceChildren();const row=state.sessions.find(item=>item.key===state.sessionKey);if(!row)return;sessionDetail.append(node('h4',row.key),node('p','状态 '+row.status+' · generation '+row.generation,'computer-tags'),node('p','浏览器 '+row.driverState+' · 占用运行 '+(row.heldByRun||'无'),'computer-hash'),node('p','稳定会话 '+row.id,'computer-hash'),node('p',row.requiresReconcile?'需要协调：先取得本轮新观察，核对已发生的效果，再调用 computer_reconcile。协调前不能行动。':'无待协调效果；行动仍需本轮新观察。',row.requiresReconcile?'error':'computer-muted'),node('p','上次 URL '+(row.lastUrl||'about:blank'),'computer-url'));const sample=contracts.sessionSource(row.key);if(window.ChaosCode)sessionDetail.append(window.ChaosCode.render(sample,{language:'chaos',label:'连接并观察会话源码',analyze:true,wrap:true}));else sessionDetail.append(node('p','共享代码视图尚未加载。','computer-muted'));sessionDetail.append(node('p','此示例只观察；作用域结束归还租约。重启后恢复 cookies/localStorage，页面从 about:blank 开始，不恢复 DOM，也不自动导航。','computer-muted'));}
 function renderList(){list.replaceChildren();if(!state.items.length)list.append(node('p','暂无电脑记录。运行包含 computer_open / computer_attach / computer_observe 的普通程序后显示。','computer-muted'));for(const item of [...state.items].reverse()){const b=button('',()=>select(item),'computer-card');b.classList.toggle('selected',item.id===state.selected);b.dataset.recordId=item.id;b.append(node('strong',({observation:'观察',action:'动作',lifecycle:'生命周期'})[item.kind]||item.kind),node('span',(item.data?.binding?item.data.binding+' · ':'')+item.status+' · v'+item.sourceVersion),node('small','#'+item.seq+' · '+item.runId));list.append(b);}if(state.cursor!=null)list.append(button('加载更早范围后的记录',()=>reload(true)));}
 async function select(row){state.record=row;state.selected=row.id;const key=state.projectId+':'+row.id;state.draft=state.drafts.get(key)||{serial:0,action:'click',values:{},target:null,validated:null,source:null};state.drafts.set(key,state.draft);renderList();renderSummary();renderEvidence();picture.replaceChildren();renderEditor();await renderImage(row);}
 function renderSummary(){summary.replaceChildren();const row=state.record;if(!row)return;const p=current(),location=row.location||{},old=row.sourceVersion!==p?.version;summary.append(node('h3',row.data?.title||({action:'动作回执',lifecycle:'电脑生命周期'})[row.kind]||'观察'),node('p',(old?'历史源码 ':'源码 ')+'v'+row.sourceVersion+' · '+(location.file||'无文件位置')+(location.line?':'+location.line:'')+' · '+row.status,'computer-tags'),node('p','运行 '+row.runId+' · 电脑 '+row.computerId,'computer-hash'));if(row.data?.binding)summary.append(node('p','逻辑目标 '+row.data.binding+' · '+row.data.profile+(row.data.actions?.length===0?' · 只读':''),'computer-tags'));if(row.data?.sessionKey)summary.append(node('p','会话 '+row.data.sessionKey+' · generation '+row.data.generation,'computer-hash'));const jump=button('定位同版本源码',()=>locate(row));jump.disabled=!contracts.canLocate(row,p,isDirty());summary.append(jump);if(location.programCallId)summary.append(node('p','子程序调用 '+location.programCallId+' · 上方位置属于子程序，不能映射到父项目源码。','computer-muted'));if(old||isDirty())summary.append(node('p','源码版本不同或存在草稿，仅查看证据，不定位到可能变化的行。','computer-muted'));}
 function locate(row){if(!contracts.canLocate(row,current(),isDirty()))throw Error('源码已变化，保留草稿并查看历史归因。');window.ChaosIDE.switchFile(row.location.file);const cm=window.ChaosIDE.editor(),line=Math.min(row.location.line,cm.state.doc.lines);cm.dispatch({selection:{anchor:cm.state.doc.line(line).from},scrollIntoView:true});dialog.close();cm.focus();}
 function detail(title,value){const d=node('details');d.append(node('summary',title),node('pre',typeof value==='string'?value:encode(value,2)));return d;}
 const variants=()=>contracts.variants(state.schema,state.record?.data);
 const canChooseTarget=()=>variants().some(v=>v.properties.ref);
 function renderEvidence(){
  const row=state.record;evidence.replaceChildren();
  if(row.kind!=='observation'){evidence.append(detail('持久记录（不会自动重试）',row.data));return;}
  const o=row.data;
  if(o.url)evidence.append(node('p',o.url,'computer-url'));
  if(o.receipt)evidence.append(node('p','实际动作 '+o.receipt.action+' · '+o.receipt.status+' · 回执 '+o.receipt.id,'computer-receipt'));
  if(o.terminal){
   const t=o.terminal;
   evidence.append(node('h4','终端任务 · '+t.recipe),
    node('p',(t.success?'执行成功':'执行失败')+' · 退出码 '+t.returnCode+(t.truncated?' · 输出已截断':''),t.success?'computer-receipt':'error'),
    node('pre',t.output||'（无输出）'));
  }
  evidence.append(detail('可访问文本'+(o.truncated?.text?' · 已截断':''),o.text||''),detail('观察身份与图像缩放',{observation:o.id,sessionId:o.sessionId,controlEpoch:o.controlEpoch,snapshotId:o.snapshotId,viewport:o.viewport,image:o.image,truncated:o.truncated}));
  const targets=node('div','','computer-targets'),interactive=canChooseTarget();
  for(const target of o.targets||[]){
   const label=target.tag==='focus'?target.ref+' · 当前键盘焦点':target.ref+' · '+target.tag+' · '+(target.text||'无文字');
   if(!interactive){targets.append(node('span',label,'computer-hash'));continue;}
   const b=button(label,()=>chooseTarget(target));b.dataset.targetRef=target.ref;targets.append(b);
  }
  evidence.append(targets);
 }
 function syncPicker(){
  const frame=picture.querySelector('.computer-image-frame'),d=state.draft;
  if(!frame||!frame.hasAttribute('data-point'))return;
  const picking=d?.action==='point',caption=picture.querySelector('[data-coordinates]');
  frame.classList.toggle('computer-picking',picking);
  const marker=frame.querySelector('circle[data-point]');
  if(marker)marker.remove();
  caption.textContent='';
  if(!picking)return;
  const {width,height}=state.record.data.viewport,x=Number(d.values.x),y=Number(d.values.y);
  if(!Number.isInteger(x)||!Number.isInteger(y)||d.values.x===''||d.values.y===''||x<0||y<0||x>=width||y>=height){
   caption.textContent='点击截图可将坐标填入草稿，设备不会收到点击。';return;
  }
  const svg=frame.querySelector('svg'),dot=document.createElementNS(svg.namespaceURI,'circle');
  dot.setAttribute('cx',x+.5);dot.setAttribute('cy',y+.5);dot.setAttribute('r',Math.max(width,height)/110);
  dot.setAttribute('data-point','');svg.append(dot);
  caption.textContent='草稿坐标 ('+x+', '+y+') · 点击截图重新取点，不会操作设备。';
 }
 async function renderImage(row){
  const pid=state.projectId,g=state.generation,seq=++state.imageSequence;
  const active=()=>pid===current()?.id&&g===state.generation&&seq===state.imageSequence&&state.selected===row.id;
  picture.replaceChildren();
  if(row.kind!=='observation'||!row.data.image){picture.append(node('p','此记录没有捕获图像。','computer-muted'));return;}
  picture.append(node('p','读取该观察的真实图像…'));
  try{
   const result=await request(prefix(pid)+'/'+encodeURIComponent(row.id)+'/image?variant=preview');
   if(!active())return;
   const src=contracts.imageURL(result);if(!src)throw Error('不支持的图像编码');
   const frame=node('div','','computer-image-frame'),img=node('img');img.src=src;img.alt='观察 '+row.id+' 的真实设备截图';
   const o=row.data,svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
   svg.setAttribute('viewBox','0 0 '+o.viewport.width+' '+o.viewport.height);
   svg.setAttribute('preserveAspectRatio','none');
   svg.setAttribute('aria-label','语义目标框、虚拟光标与草稿坐标');
   const safe=contracts.overlaySafe(o,result),interactive=canChooseTarget();
   for(const target of (safe?o.targets:[])||[]){
    const b=target.bbox;if(!b)continue;
    const rect=document.createElementNS(svg.namespaceURI,'rect');
    for(const k of ['x','y','width','height'])rect.setAttribute(k,b[k]);
    if(interactive){rect.setAttribute('data-ref',target.ref);rect.onclick=()=>chooseTarget(target);}
    const title=document.createElementNS(svg.namespaceURI,'title');title.textContent=target.ref+' '+target.text;rect.append(title);svg.append(rect);
   }
   if(o.cursor&&safe){
    const cursor=document.createElementNS(svg.namespaceURI,'circle');cursor.setAttribute('cx',o.cursor.x);cursor.setAttribute('cy',o.cursor.y);
    cursor.setAttribute('r',7);cursor.classList.add('computer-cursor');svg.append(cursor);
   }
   frame.append(img,svg);
   const caption=node('small',result.width+'×'+result.height+' 图像 · 视口 '+o.viewport.width+'×'+o.viewport.height+(safe?'':' · 截图比例与视口不同，未叠加坐标框'));
   picture.replaceChildren(frame,caption);
   if(!variants().some(v=>v.properties.action.const==='point'))return;
   const hint=node('small');hint.dataset.coordinates='';hint.setAttribute('aria-live','polite');picture.append(hint);
   await img.decode();if(!active())return;
   if(img.naturalWidth!==result.width||img.naturalHeight!==result.height||
      !contracts.canPick(o,result)){
    hint.textContent='截图尺寸无法与视口对齐，已关闭取点。';return;
   }
   frame.dataset.point='';
   img.onclick=event=>{
    if(!active()||!dialog.open||!img.isConnected||state.draft?.action!=='point'||!variants().some(v=>v.properties.action.const==='point'))return;
    const point=contracts.previewPoint(o,result,img.getBoundingClientRect(),event);
    if(!point)return;
    const d=state.draft;Object.assign(d.values,point);change(d);renderEditor();
   };
   syncPicker();
  }catch(e){if(active())picture.replaceChildren(node('p',e.message,'error'));}
 }
 function chooseTarget(target){
  const d=state.draft;if(state.record?.kind!=='observation')return;
  const choices=variants().filter(v=>v.properties.ref);
  if(!choices.length)return;
  if(['point','terminal'].includes(d.action))d.action=choices[0].properties.action.const;
  d.target=target;d.values.ref=target.ref;change(d);renderEditor();
 }
 function change(d){d.serial++;d.validated=null;d.source=null;updateEditor();}
 let validateButton,importButton,code;
 function updateEditor(){if(!state.draft||!importButton)return;importButton.disabled=!state.draft.source;const source=state.draft.source||'';if(window.ChaosCode&&code.tagName==='PRE')window.ChaosCode.update(code,source,{language:'chaos',label:'动作函数源码',analyze:!!source});else code.value=source;}
 function renderEditor(){
  editor.replaceChildren();importButton=validateButton=code=null;
  const row=state.record,d=state.draft;if(row?.kind!=='observation')return;
  const choices=variants(),o=row.data;
  if(!choices.some(v=>v.properties.action.const===d.action)){
   const preferred=o.actions?.find(action=>choices.some(v=>v.properties.action.const===action));
   d.action=preferred||choices[0]?.properties.action.const||'';d.validated=null;d.source=null;if(d.serial)d.serial++;
  }
  syncPicker();
  if(o.actions?.length===0){
   editor.append(node('h3','只读观察'),node('p','此目标仅提供观察，未开放设备操作。','computer-muted'));return;
  }
  if(o.actions?.includes('point')&&!o.image)editor.append(node('p','缺少截图。请重新获取包含图像的观察，再使用坐标点击。','computer-muted'));
  if(!choices.length)return;
  editor.append(node('h3','生成普通动作函数'),node('p','表单不会控制电脑。导入只新增本地模块草稿；调用方显式提供本轮 Computer 和新 Observation。','computer-muted'));
  const select=node('select');select.setAttribute('aria-label','动作类型');
  for(const variant of choices){
   const action=variant.properties.action.const;
   const option=node('option',({navigate:'导航',click:'点击目标',type:'填充文字',press:'按键',scroll:'滚动',input:'追加文字',button:'设备按键',launch:'启动应用',swipe:'滑动',point:'坐标点击',terminal:'终端任务'})[action]||action);
   option.value=action;select.append(option);
  }
  select.value=d.action;select.onchange=()=>{d.action=select.value;change(d);renderEditor();};editor.append(select);
  const variant=choices.find(v=>v.properties.action.const===d.action);
  if(d.action==='point')editor.append(node('p','左上角为 (0, 0)。下方坐标只用于校验草稿，调用函数时须按新观察提供 x、y。','computer-muted'));
  if(d.action==='terminal')editor.append(node('p','仅填写宿主已配置的任务名，不能输入命令。结构校验不会检查目标是否配置了此任务。','computer-muted'));
  for(const [key,spec]of Object.entries(variant.properties)){
   if(key==='action')continue;
   const label=node('label'),input=node(key==='text'?'textarea':'input');
   const title=({url:'目标 URL',ref:'新观察匹配目标',text:'输入文字',key:'按键',deltaX:'横向滚动',deltaY:'纵向滚动',button:'设备按键',packageName:'应用标识',direction:'滑动方向',distance:'滑动距离',x:'横坐标 X',y:'纵坐标 Y',recipe:'预设任务名'})[key]||key;
   label.append(node('span',title));input.setAttribute('aria-label',title);
   if(d.action==='point'){
    input.type='number';input.min=spec.minimum;input.max=Math.min(spec.maximum,o.viewport[key==='x'?'width':'height']-1);
    input.step='1';input.required=true;input.placeholder='0 – '+input.max;
   }
   if(key==='recipe'){input.required=true;input.spellcheck=false;input.autocomplete='off';}
   input.value=d.values[key]??'';if(key==='ref')input.readOnly=true;
   const checkRecipe=()=>{if(key==='recipe'&&spec.pattern)input.setCustomValidity(new RegExp(spec.pattern).test(input.value)?'':'请填写宿主预设的任务名。');};
   checkRecipe();
   input.oninput=()=>{
    checkRecipe();
    d.values[key]=input.value;change(d);if(d.action==='point')syncPicker();
   };
   input.dataset.schemaType=spec.type;input.dataset.field=key;label.append(input);editor.append(label);
  }
  if(d.target&&variant.properties.ref)editor.append(node('p','选定 '+d.target.ref+(d.target.locator?' · '+encode(d.target.locator):''),'computer-hash'));
  const actions=node('div','','computer-toolbar');
  validateButton=button('校验并生成源码',validate);
  importButton=button('导入模块草稿',()=>{window.ChaosIDE.importSourceModule(d.source,'computer_action','modules');dialog.close();},'primary');
  actions.append(validateButton,importButton);
  code=window.ChaosCode?window.ChaosCode.render('',{language:'chaos',label:'动作函数源码',analyze:false}):node('textarea');
  if(!window.ChaosCode){code.readOnly=true;code.spellcheck=false;}
  code.setAttribute('aria-label','动作函数源码');editor.append(actions,code);updateEditor();
 }
 async function validate(){
  const d=state.draft,row=state.record,pid=state.projectId,g=state.generation,serial=d.serial,spec={action:d.action};
  for(const input of editor.querySelectorAll('[data-field]')){
   if(!input.reportValidity())return;
   spec[input.dataset.field]=d.action==='point'?input.valueAsNumber:
    ['number','integer'].includes(input.dataset.schemaType)?decode(input.value):input.value;
  }
  notice('共享语言校验器检查动作结构…');try{const body={spec};if(row.data?.backend==='registered')body.registered=true;const result=await request('/api/v1/computers/validate',body);if(state.draft!==d||g!==state.generation||!contracts.matches(d,serial,pid,current()?.id)||row.id!==state.selected)return;d.validated=result.spec||result;d.source=contracts.snippet(d.validated,row.data,d.target);updateEditor();notice('结构校验通过。源码仍需在运行中取得新观察；导入不会执行或授予能力。');}catch(e){if(state.draft===d&&g===state.generation&&contracts.matches(d,serial,pid,current()?.id))notice(e.message,true);}}
 window.addEventListener('beforeunload',e=>{if([...state.drafts.values()].some(d=>d.serial)){e.preventDefault();e.returnValue='';}});
 window.ChaosComputers={open,reload,get state(){return state;}};
})();
