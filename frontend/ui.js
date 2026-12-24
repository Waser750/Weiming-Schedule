'use strict';
const $=s=>document.querySelector(s), side=$('#side'),bar=$('#bar'),page=$('#page'),panel=$('#panel');
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const i=(k,size=18)=>`<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[k]}</svg>`;
const btn=(act,html,value='',cls='',title='')=>`<button type="button" class="${cls}" data-act="${act}" data-value="${esc(value)}" ${title?'title="'+esc(title)+'" aria-label="'+esc(title)+'"':''}>${html}</button>`;
const pad=n=>('0'+n).slice(-2), iso=d=>d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate()), date=s=>new Date(s+'T12:00:00');
const offset=(s,n)=>{const d=date(s);d.setDate(d.getDate()+n);return iso(d)};
const week=s=>'日一二三四五六'[date(s).getDay()],md=s=>+s.slice(5,7)+' 月 '+ +s.slice(8)+' 日',stamp=t=>t?new Date(t).toLocaleString('sv-SE').slice(0,16):'尚未导入';
const nav={home:['PanelsTopLeft','今日概览'],all:['ListChecks','全部事项'],course:['BookOpen','课程作业'],cal:['CalendarDays','日历'],activity:['Compass','校园活动'],articles:['NotebookTabs','公众号推文'],review:['CircleHelp','待核实'],history:['History','历史记录'],feeds:['Database','数据来源']};
const stat={open:'待处理',done:'已完成',submitted:'已提交',archived:'已归档'};
const origin={external:['MessagesSquare','外部消息'],manual:['NotebookTabs','导入'],mp:['NotebookTabs','公众号'],teaching:['GraduationCap','教学网'],wechat:['MessagesSquare','微信'],mail:['Mail','邮箱'],user:['NotebookPen','个人'],local:['Pencil','本地']};
const tone=t=>Object.hasOwn({作业:1,考试:2,报名:3,活动:4,讲座:5,通知:6},t)?({作业:'blue',考试:'rose',报名:'purple',活动:'green',讲座:'teal',通知:'orange'})[t]:'gray';
const pill=t=>`<span class="pill ${tone(t)}">${esc(t)}</span>`;
const src=r=>`${i((origin[r.source]||origin.manual)[0],15)} ${esc((origin[r.source]||origin.manual)[1])}`;
const pretty=e=>e.title;
const work=e=>e.tags.some(t=>['课程','作业','考试','慕课','课程通知','论文'].includes(t))||e.source==='teaching'||/期末考试/.test(e.title);
const activity=e=>e.tags.some(t=>['活动','报名','讲座','竞赛','比赛','志愿','社团'].includes(t));
const uncertain=e=>/未核实|待核实|待定|未定|待确认|未确认/.test(e.title)||(!e.due&&/截止.{0,4}(未核实|待定|未确认)/.test(e.desc));
const reason=e=>e.conflict?'时间信息不一致':e.dedupNote?'疑似重复待核对':e.refs.find(r=>r.uncertain)?.uncertain||(uncertain(e)?(!e.due?'未确认日期':'信息待核实'):similar(e).length?'可能重复':'');
const byId=id=>db.events.find(e=>e.id===id);
let today=iso(new Date()),tomorrow=offset(today,1),month=today.slice(0,7),picked='',view='home',tag='',q='',filter='',cards=false;
let db,active,checks,historyItems,selected,alertTimer,busy=false;
const order=e=>(e.due||'9999')+(e.time||'24:00')+e.priority;
function similar(e){
 if(!e.due)return [];
 const key=t=>t.normalize('NFKC').toLowerCase().replace(/笔试/g,'考试').replace(/[\s\d\W_]/gu,c=>/[\u4e00-\u9fa5]/.test(c)?c:'');
 const grams=t=>{let a=key(t);return new Set(Array.from(a.slice(1),(_,k)=>a.slice(k,k+2)))};
 const a=grams(e.title);
 return active.filter(x=>{
   if(x===e||x.due!==e.due)return false;
   const b=grams(x.title),hits=[...a].filter(s=>b.has(s)).length;
   return hits>=3&&hits>=.45*Math.min(a.size,b.size);
 });
}
function index(data){
 db=data;
 active=db.events.filter(e=>e.status==='open').sort((a,b)=>order(a).localeCompare(order(b)));
 checks=active.filter(e=>!e.reviewed&&reason(e)).sort((a,b)=>Number(b.conflict)-Number(a.conflict)||a.priority.localeCompare(b.priority)||b.refs.length-a.refs.length||Number(!!a.due)-Number(!!b.due)||Number(!a.tags.includes('作业'))-Number(!b.tags.includes('作业'))||(b.refs[0].updated||'').localeCompare(a.refs[0].updated||''));
 historyItems=db.events.filter(e=>e.status!=='open').sort((a,b)=>(b.local!=='open')-(a.local!=='open')||(b.refs[0].updated||'').localeCompare(a.refs[0].updated||''));
}
function notice(t){
 const el=panel.open?$('#message'):$('#toast');el.textContent=t;el.hidden=false;
 clearTimeout(alertTimer);alertTimer=setTimeout(()=>el.hidden=true,4000);
}
function sidebar(){
 const link=(k,num='')=>btn('nav',i(nav[k][0])+nav[k][1]+(num!==''?`<small>${num}</small>`:''),k,'nav '+(view===k?'on':''));
 side.innerHTML=`<div class="brand"><img src="mark.svg" alt="">未名日程</div>
 <nav>${Object.keys(nav).slice(0,-1).map(k=>link(k,k==='review'?checks.length:k==='all'?active.length:'')).join('')}
 <div class="divider"></div><div class="taghead">常用标签 ${btn('tags',i('ChevronRight',16),'','icon','全部标签')}</div>
 ${['作业','考试','活动','报名','通知'].map(t=>btn('tag','<b class="dot '+tone(t)+'"></b>'+t+'<small>'+active.filter(e=>e.tags.includes(t)).length+'</small>',t,'nav sub '+(view==='tag'&&tag===t?'on':''))).join('')}</nav>
 <footer>${link('feeds')}
 <div class="stamp">${i('Database',14)} 最近导入 · ${db.info.stamp?esc(stamp(db.info.stamp).slice(5)):'暂无'}</div></footer>`;
}
const moonIcon='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z"/></svg>';
const themeIcons={
 auto:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2.5"/><path d="M12 17v4m-4 0h8"/></svg>',
 light:i('Sun'),dark:moonIcon
};
function appearanceMenu(){
 return `<div class="appearance-wrap">
 <button type="button" class="appearance" id="appearance" aria-haspopup="menu" aria-expanded="false" aria-controls="theme-menu">
 <span class="dayicon">${themeIcons.light}</span><span class="nighticon">${moonIcon}</span></button>
 <div class="option-menu popup" id="theme-menu" role="menu" aria-label="外观模式" hidden>
 ${Object.entries(themeMode.modes).map(([key,label])=>`<button type="button" value="${key}" role="menuitemradio" tabindex="-1">${themeIcons[key]}${label}${i('Check',16)}</button>`).join('')}
 </div></div>`;
}
function setupAppearance(){
 const trigger=$('#appearance'),menu=$('#theme-menu'),items=[...menu.children];
 themeMode.apply();
 function close(restore){
   trigger.setAttribute('aria-expanded','false');
   menu.hidden=true;
   if(restore)trigger.focus({preventScroll:true});
 }
 function open(item){
   menu.hidden=false;
   trigger.setAttribute('aria-expanded','true');
   (item||menu.querySelector('[aria-checked=true]')).focus({preventScroll:true});
 }
 trigger.onclick=()=>menu.hidden?open():close(true);
 trigger.onkeydown=ev=>{
   if(['ArrowDown','ArrowUp'].includes(ev.key)){
     ev.preventDefault();
     open(ev.key==='ArrowDown'?items[0]:items.at(-1));
   }
 };
 for(const item of items)item.onclick=()=>{themeMode.set(item.value);close(true)};
 menu.onkeydown=ev=>{
   const pos=items.indexOf(ev.target);
   const next={ArrowDown:(pos+1)%items.length,ArrowUp:(pos+items.length-1)%items.length,Home:0,End:items.length-1};
   if(Object.hasOwn(next,ev.key)){ev.preventDefault();items[next[ev.key]].focus()}
   if(ev.key==='Escape'){ev.preventDefault();close(true)}
   if(ev.key==='Tab')close(true);
 };
}
function dismissAppearance(ev){
 const trigger=$('#appearance');
 if(trigger?.getAttribute('aria-expanded')==='true'&&!trigger.parentNode.contains(ev.target)){
   trigger.setAttribute('aria-expanded','false');
   $('#theme-menu').hidden=true;
 }
}
document.addEventListener('pointerdown',dismissAppearance);
document.addEventListener('focusin',dismissAppearance);
function topbar(){
 bar.innerHTML=`${btn('menu',i('Menu',22),'','mobile icon','导航')}<div class="crumb">${esc(nav[view]?.[1]||(view==='tag'?'# '+tag:'搜索结果'))}</div><span class="beta">${db.info.demo?'演示':'本机'}</span><div class="spacer"></div>
 <div class="search">${i('Search',17)}<input type="search" id="search" aria-label="搜索全部事项" placeholder="搜索事项、标签或来源" value="${esc(q)}">${btn('clear-search',i('X',15),'search','clear-search','清除搜索')}<kbd>Ctrl K</kbd></div>
 ${appearanceMenu()}
 ${btn('create',i('Plus',19)+'<span>新建事项</span>','','primary','新建事项')}`;
 setupAppearance();
 $('.search').onclick=()=>$('#search').focus();
 if(view==='articles'){
   $('#search').placeholder='搜索推文、公众号或日期';
   $('#search').setAttribute('aria-label','搜索推文');
 }
 $('#search').oninput=ev=>{q=ev.target.value.trim();if(view!=='articles'){view=q?'search':'home';filter=picked='';$('.crumb').textContent=q?'搜索结果':'今日概览';sidebar()}content();window.scrollTo(0,0)};
}
function hero(){
 const count=active.filter(e=>e.due===today).length;
 const next=active.filter(e=>e.due===tomorrow), assignments=next.filter(e=>e.tags.includes('作业'));
 return `<section class="hero">
 <div class="kicker">${i('CalendarDays',18)} ${today.slice(0,4)} 年 ${md(today)}<span>星期${week(today)}</span></div>
 <h1>${count?'今天有 '+count+' 项安排':'今天暂无安排'}</h1>
 <div>${assignments.length?'明天有 '+assignments.length+' 份作业到期，记得预留时间。':next.length?'明天有 '+next.length+' 项安排。':'看看接下来的安排吧。'}</div></section>`;
}
function calendar(big=false){
 const first=month+'-01',lead=(date(first).getDay()+6)%7,total=date(offset(iso(new Date(+month.slice(0,4),+month.slice(5),1)),-1)).getDate();
 const days=Array.from({length:Math.ceil((lead+total)/7)*7},(_,j)=>offset(first,j-lead));
 return `<section class="box cal ${big?'big':''}"><div class="line"><h3>${month.slice(0,4)} 年 ${+month.slice(5)} 月</h3><div class="spacer"></div>
 ${btn('month',i('ChevronLeft',17),-1,'icon','上个月')}${btn('month','今',0,'icon','回到今天')}${btn('month',i('ChevronRight',17),1,'icon','下个月')}</div>
 <div class="days">${[...'一二三四五六日'].map(w=>'<span>'+w+'</span>').join('')}
 ${days.map(d=>{
   const list=active.filter(e=>e.due===d);
   const marks=big?list.slice(0,3).map(e=>`<span class="tile ${tone(e.tags[0])}">${esc((e.time||'')+' '+pretty(e))}</span>`).join('')+(list.length>3?'+'+(list.length-3):''):[...new Set(list.map(e=>tone(e.tags[0])))].slice(0,3).map(c=>'<b class="dot '+c+'"></b>').join('');
   return btn('day','<em>'+ +d.slice(8)+'</em><div>'+marks+'</div>',d,[d===today?'today':'',!d.startsWith(month)?'off':'',d===picked?'picked':''].join(' '),d+' · '+list.length+' 项')
 }).join('')}</div></section>`;
}
function row(e){
 const closed=e.status!=='open', flag=!e.reviewed&&reason(e);
 return `<article class="row ${closed?'closed':''}">${e.upstreamArchived?i('Archive',18):btn('check',i('Check',14),e.id,'check',closed?'恢复待处理':'标记完成')}
 <button type="button" data-act="detail" data-value="${e.id}" class="item"><span class="title">${esc(pretty(e))}</span>
 <span class="meta">${src(e)} <b>·</b> <span class="label">${esc(e.label)}</span>${e.refs.length>1?'<span class="added">'+i('Layers3',13)+e.refs.length+'</span>':''}
 ${e.files?.length?'<span class="file-count" title="参考文件">'+i('Paperclip',14)+e.files.length+'</span>':''}
 ${e.articles?.length?'<span class="file-count" title="推文原文">'+i('ExternalLink',14)+e.articles.length+'</span>':''}
 ${e.reviewed?'<span class="ok">已核对</span>':flag?'<span class="warn">'+esc(flag)+'</span>':''}</span>
 ${cards?'<span class="excerpt">'+esc(e.desc.replace(/\*\*/g,''))+'</span>':''}</button>
 <div class="extras">${e.tags.slice(0,cards?3:1).map(t=>btn('tag',pill(t),t)).join('')}
 ${closed?'<span>'+stat[e.status]+'</span>':e.time?'<time>'+i('Clock3',14)+esc(e.time)+'</time>':''}</div></article>`;
}
function list(arr,limit=false){
 if(!arr.length)return `<div class="empty">${i('CalendarCheck2',30)}这里暂时没有事项</div>`;
 const groups=new Map();
 arr.forEach(e=>{const key=e.due||'';if(!groups.has(key))groups.set(key,[]);groups.get(key).push(e)});
 return [...groups].map(([day,items])=>{
   const label=!day?'未定日期':day===today?'今天':day===tomorrow?'明天':day===offset(today,2)?'后天':(day.slice(0,4)!==today.slice(0,4)?day.slice(0,4)+' 年 ':'')+md(day);
   return `<section class="group"><h4 class="${day===today?'accent':''}">${label} <span>${day?((day===today||day===tomorrow||day===offset(today,2))?md(day)+'  ':'')+'周'+week(day):''}</span></h4>
   <div class="${cards?'cards':'rows'}">${items.map(row).join('')}</div></section>`;
 }).join('');
}
function reviewBox(){
 return `<section class="box reviews"><div class="line">${i('CircleHelp',19)}<h3>待核实</h3><small>${checks.length}</small><div class="spacer"></div>${btn('nav','查看全部'+i('ChevronRight',15),'review','text')}</div>
 ${checks.slice(0,3).map(e=>btn('detail',`<span>${esc(pretty(e).split('（')[0])}</span><small>${esc(reason(e))} · ${esc(e.label)}</small>`,e.id,'review')).join('')||'<p>暂时没有需要核实的事项</p>'}</section>`;
}
function feeds(){
 const f=db.info,x=db.external;
 const pair=(k,v)=>`<div class="pair"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`;
 return `<section class="box info"><div class="line"><h2>数据来源</h2><div class="spacer"></div>${btn('refresh',i('RefreshCw')+'刷新','','primary')}</div>
 <p>${f.demo?'这是独立的演示库，所有课程与活动都是虚构示例。启动个人模式即可使用自己的空白看板。':'数据保存在本机。导入按来源和编号更新，保留手工修改、历史状态和已有附件。'}</p>
 ${pair('当前事项',active.length+' 条待处理 · '+historyItems.length+' 条历史')}
 ${pair('上次导入',stamp(f.stamp))}${pair('上批记录',f.count+' 条 · 合并 '+(f.merged||0)+' 条')}
 ${x?'<h3>外部消息同步</h3>'+(x.waiting?'<p>等待首次同步或名单更新。</p>':
 pair('最近接收检查',stamp(x.at)+' · '+x.count+' 个来源')+
 pair('接收队列',x.ready+' 条待分块 · '+x.pending+' 条待补 · '+x.warnings+' 条待核对')+
 '<p>'+(x.partial?'有缺口或积压，请查看同步报告。':'')+'接收后还需整理、复审和导入。点刷新查看最新进度。</p>'):''}
 <h3>各来源最近导入</h3>${Object.entries(f.feeds).map(([k,t])=>pair(k,stamp(t))).join('')||'<p>还没有导入记录。</p>'}
 <h3>${f.demo?'使用自己的日程':'导入事项'}</h3>
 ${f.demo?'<p>在项目目录运行 <code>python app.py --open</code>。个人模式与这里的示例数据分开保存。</p>':
 '<p>选择本地 JSON 数组，先核对记录数再导入。带附件的清单请在项目目录运行 <code>python app.py --import 清单路径</code>。</p>'+
 '<input id="pick-feed" type="file" accept=".json,application/json" hidden>'+btn('pick-feed',i('Plus')+'选择清单','','primary')}
 <h3>导出日历</h3><p>下载有明确日期的待处理事项，使用本地时间。日历文件包含标题和说明，请妥善保管。</p>
 ${btn('export-ics',i('CalendarDays')+'下载 .ics','','secondary')}</section>`;
}
let feedRecords;
async function previewFeed(){
 const input=$('#pick-feed');
 input.onchange=async()=>{
   const file=input.files[0];if(!file)return;
   try{
     if(file.size>3000000)throw Error('大清单请使用命令行导入');
     const rows=JSON.parse(await file.text());
     if(!Array.isArray(rows)||!rows.length)throw Error('请选择非空的 JSON 数组');
     if(rows.some(r=>r.files?.length))throw Error('含附件的清单须用命令行导入');
     feedRecords=rows;
     show('确认导入','<p>本地清单包含 '+rows.length+' 条记录。相同来源和编号的内容将更新。请只导入可信文件。</p>'+
       rows.slice(0,5).map(r=>'<div class="pair"><span>'+esc(r.label||r.source)+'</span><strong>'+esc(r.title)+'</strong></div>').join('')+
       '<div class="actions">'+btn('import-now','确认导入','','primary')+'</div>');
   }catch(e){notice(e instanceof SyntaxError?'无法解析 JSON 文件':e.message)}
 };
 input.click();
}
function content(){
 if(view==='articles'){page.innerHTML=articlePage();return}
 if(view==='feeds'){page.innerHTML=feeds();return}
 const home=view==='home',cal=view==='cal',archive=view==='history';
 let arr=active;
 if(home&&db.events.length===0){
   page.innerHTML=hero()+'<section class="box info welcome"><h2>从第一条日程开始</h2><p>记录课程、报名或活动，也可以从本地文件导入。日程仅保存在自己的设备上。</p><div class="line wrap">'+btn('create',i('Plus')+'新建事项','','primary')+btn('nav','导入与数据来源','feeds','secondary')+'</div></section>';return
 }
 if(home)arr=active.filter(e=>e.due>=today&&e.due<offset(today,7));
 if(view==='tag')arr=active.filter(e=>e.tags.includes(tag));
 if(view==='course')arr=active.filter(work);
 if(view==='activity')arr=active.filter(activity);
 if(view==='review')arr=checks;
 if(archive)arr=historyItems;
 if(view==='search')arr=active.concat(historyItems).filter(e=>[e.title,e.desc,...e.tags,...(e.files||[]).map(f=>f.name),...(e.articles||[]).flatMap(a=>[a.title,a.account]),...e.refs.flatMap(r=>[r.title,r.label,r.desc])].join(' ').toLowerCase().includes(q.toLowerCase()));
 if(cal||picked)arr=active.filter(e=>e.due===(picked||today));
 const options=archive?{done:'已完成',submitted:'已提交',archived:'已归档'}:view==='search'?{open:'待处理',past:'历史'}:view==='course'?{hw:'作业',exam:'考试',none:'未定日期'}:{up:'今天起',over:'已过日期',none:'未定日期'};
 if(filter)arr=arr.filter(e=>({past:e.status!=='open',up:e.due>=today,over:e.due&&e.due<today,none:!e.due,hw:e.tags.includes('作业'),exam:e.tags.includes('考试')||/期末考试/.test(e.title)})[filter]??(e.status===filter));
 const headline=picked||cal?'当日安排':home?'未来 7 天':view==='tag'?'# '+tag:view==='search'?'搜索结果':nav[view][1];
 const controls=`<div class="line heading"><h2>${esc(headline)}</h2><small>${arr.length}</small>${picked&&!cal?btn('clear','返回一周','','text'):''}<div class="spacer"></div>
 <div class="switch">${btn('mode',i('List',17),'list',!cards?'chosen':'','列表视图')}${btn('mode',i('LayoutGrid',16),'cards',cards?'chosen':'','卡片视图')}</div></div>`;
 const tabs=home||cal||view==='review'?'':`<div class="filters">${Object.entries({'':'全部',...options}).map(([v,t])=>btn('filter',t,v,filter===v?'chosen':'')).join('')}</div>`;
 const note=view==='review'?'<p>日期未核实、时间有分歧或疑似重复的事项。打开后可以修正、合并或标记已核对。</p>':'';
 page.innerHTML=(home?hero():'')+(cal?calendar(true):'')+`<div class="${home?'columns':''}"><section class="box agenda">${controls}${tabs}${note}${list(arr)}
 ${home?btn('nav','查看全部事项 '+i('ArrowRight',16),'all','text more'):''}</section>${home?'<div class="rail">'+calendar()+reviewBox()+'</div>':''}</div>`;
}
function render(){sidebar();topbar();content()}
function show(title,body){
 panel.querySelector('form')?.dispose?.();
 panel.setAttribute('aria-label',title);
 panel.innerHTML=`<div class="line panelhead"><h3>${title}</h3><span class="beta">未名日程</span><div class="spacer"></div>${btn('close',i('X',20),'','icon','关闭')}</div><div class="inner">${body}</div><div id="message" role="status" hidden></div>`;
 if(!panel.open)panel.showModal();
 panel.scrollTop=0;
}
function evidence(e){
 const seen=new Set([e.id]);
 return e.refs.map(r=>{
   const split=!seen.has(r.owner);seen.add(r.owner);
   const link=/^https:\/\//.test(r.link)?`<a class="text" href="${esc(r.link)}" rel="noreferrer" target="_blank">查看来源 ${i('ExternalLink',14)}</a>`:'';
   return `<div class="evidence"><div class="line">${src(r)} · ${esc(r.label)}${r.archived?'（已归档）':''}</div>
   <strong>${esc(r.title)}</strong><p>${esc(r.due||'未设日期')} ${esc(r.time)} ${r.submission==='submitted'?'源显示已提交':''}</p>
   <details ${r.id.startsWith('audit:')?'open':''}><summary>${r.id.startsWith('audit:')?'核对摘要':'来源正文'}</summary><div class="body">${esc(r.desc||'无正文')}</div>${r.memo?'<small>'+esc(r.memo)+' · '+esc(stamp(r.updated))+'</small>':''}</details>
   ${link}${split?btn('split',i('Unlink',15)+'拆分此事项',r.owner,'text'):''}</div>`;
 }).join('');
}
function detail(id){
 selected=id;
 const e=byId(id),frozen=e.upstreamArchived,open=e.status==='open',related=open?similar(e):[],edited=Object.keys(e.edits).length;
 show('事项详情',`<div class="line wrap">${e.tags.map(pill).join('')}<small>${stat[e.status]} · ${esc(e.priority.toUpperCase())} ${edited?'· 已修正':''}</small></div>
 <h2>${esc(e.title)}</h2><div class="line when">${i('CalendarClock')}${esc(e.due?e.due+' 周'+week(e.due)+' '+e.time:'未定日期')} ${e.reviewed?'<span class="ok">已核对</span>':open?'<span class="warn">'+esc(reason(e))+'</span>':''}</div>
 ${e.dedupNote?'<p class="suggest">'+esc(e.dedupNote)+'</p>':''}
 <div class="body">${esc(e.desc.replace(/\*\*/g,''))}</div>
 ${postSection(e)}
 ${e.files?.length?fileSection(e.files):''}
 ${frozen?'<p>来源已归档，保留只读记录。</p>':`<div class="line wrap actions">
 ${open?btn('state',i('Check',16)+'完成','done','primary')+btn('state','已提交','submitted','secondary'):btn('state',i('RotateCcw',16)+'恢复待处理','reopened','primary')}
 ${btn('edit',i('Pencil',15)+'编辑','','secondary')}${e.status!=='archived'?btn('state',i('Archive',15)+'归档','archived','secondary'):''}
 ${open?btn('review',e.reviewed?'取消核对':'标记已核对','','secondary'):''}${edited?btn('reset','恢复原字段','','text'):''}</div>`}
 <div class="line"><h3>来源与证据 · ${e.refs.length}</h3><div class="spacer"></div>${open?btn('choose',i('GitMerge',16)+'合并事项','','text'):''}</div>
 ${related.length?btn('choose','可能重复 · '+esc(related[0].title),'','suggest'):''}${evidence(e)}
 <h3>变更记录</h3>${e.history.map(([t,n])=>`<p class="change">${esc(stamp(t))}<br>${esc(n)}</p>`).join('')}`);
}
const priorities={p0:'紧急',p1:'高',p2:'普通',p3:'低'};
function priorityLabel(code){
 return `<span class="level ${code}" aria-hidden="true"><b></b><b></b><b></b><b></b></span>${priorities[code]}<small>${code.toUpperCase()}</small>`;
}
function entryField(name,title,icon,value,placeholder){
 return `<div class="entry-field" data-field="${name}">
 <label for="entry-${name}">${title}</label>
 <div class="entry-control"><input id="entry-${name}" name="${name}" placeholder="${placeholder}" value="${esc(value)}" inputmode="numeric">
 <button type="button" class="entry-trigger" aria-label="选择${title}" aria-haspopup="dialog" aria-expanded="false" aria-controls="pick-${name}">${i(icon,18)}</button></div>
 <div class="picker popup" id="pick-${name}" role="dialog" aria-label="选择${title}" hidden></div>
 </div>`;
}
function cleanDate(value){
 const m=/^(\d{4})[-/.]?(\d{1,2})[-/.]?(\d{1,2})$/.exec(value.trim());
 if(!m||+m[1]<1)return '';
 const s=m[1]+'-'+pad(m[2])+'-'+pad(m[3]);
 return iso(date(s)).padStart(10,'0')===s?s:'';
}
function cleanTime(value){
 const m=/^(\d{1,2})[:：]?(\d{2})$/.exec(value.trim());
 return m&&+m[1]<24&&+m[2]<60?pad(m[1])+':'+m[2]:'';
}
function form(e){
 const priority=Object.hasOwn(priorities,e?.priority)?e.priority:'p2';
 show(e?'编辑事项':'新建事项',`<form class="entry" novalidate autocomplete="off">
 <label>标题<input name="title" placeholder="事项名称" maxlength="500" required value="${esc(e?.title)}"></label>
 <div class="date-line">
 ${entryField('due','日期','CalendarDays',e?e.due:picked,'未定日期')}
 ${entryField('time','时间','Clock3',e?.time,'未定时间')}
 </div>
 <label>标签 <small>用逗号分隔</small><input name="tags" placeholder="例如 作业，考试" value="${esc(e?.tags.join('，'))}"></label>
 <div class="entry-field" data-field="priority">
 <label for="entry-priority">优先级</label><input type="hidden" name="priority" value="${priority}">
 <button class="priority-trigger entry-trigger" id="entry-priority" type="button" aria-haspopup="menu" aria-expanded="false" aria-controls="pick-priority">${priorityLabel(priority)}${i('ChevronDown',17)}</button>
 <div class="popup option-menu" id="pick-priority" role="menu" aria-label="优先级" hidden>
 ${Object.keys(priorities).map(code=>`<button type="button" role="menuitemradio" value="${code}" tabindex="-1" aria-checked="${priority===code}">${priorityLabel(code)}${i('Check',16)}</button>`).join('')}
 </div></div>
 <label>内容<textarea name="desc" placeholder="添加说明或来源链接" rows="6" maxlength="49999">${esc(e?.desc)}</textarea></label>
 <div class="form-error" role="alert" hidden></div>
 <div class="save-note">${i('Info',15)}手动修改的字段会在刷新后保留。</div>
 <div class="line save-line">${btn(e?'back-detail':'close','取消','','secondary')}<button type="submit" class="primary">${i('Check',16)}保存事项</button></div></form>`);
 const f=$('form.entry'),fields=f.elements;
 setupPickers(f);
 function invalid(name,message){
   const el=fields.namedItem(name),error=f.querySelector('.form-error');
   error.textContent=message;error.hidden=false;
   el.setAttribute('aria-invalid','true');el.focus();
 }
 f.oninput=()=>{
   f.querySelectorAll('[aria-invalid]').forEach(el=>el.removeAttribute('aria-invalid'));
   f.querySelector('.form-error').hidden=true;
 };
 f.onsubmit=ev=>{
   ev.preventDefault();
   const data=Object.fromEntries(new FormData(f));
   if(!data.title.trim())return invalid('title','请填写事项标题。');
   if(data.due.trim()&&!cleanDate(data.due))return invalid('due','请填写有效日期，例如 2027-01-05。');
   if(data.time.trim()&&!cleanTime(data.time))return invalid('time','时间应在 00:00 到 23:59 之间。');
   data.due=cleanDate(data.due);data.time=cleanTime(data.time);
   if(data.time&&!data.due)return invalid('due','已填写时间，请同时选择日期。');
   data.tags=[...new Set(data.tags.split(/[,，]/).map(s=>s.trim()).filter(Boolean))];
   if(data.tags.length>25||data.tags.some(t=>t.length>60))return invalid('tags','最多 25 个标签，每个标签最多 60 个字符。');
   post({op:e?'edit':'create',id:e?.id,...data});
 };
 if(!matchMedia('(pointer: coarse)').matches)fields.namedItem('title').focus({preventScroll:true});
}

function setupPickers(f){
 let opened=null;
 const close=(restore=false)=>{
   if(!opened)return;
   const previous=opened;opened=null;
   previous.box.hidden=true;
   previous.trigger.setAttribute('aria-expanded','false');
   if(restore)previous.trigger.focus({preventScroll:true});
 };
 function place(){
   if(!opened)return;
   const {box,trigger}=opened;
   const rect=trigger.getBoundingClientRect();
   const below=panel.clientHeight-rect.bottom-18,above=rect.top-$('.panelhead').offsetHeight-16;
   box.classList.toggle('above',below<box.scrollHeight+2&&above>below);
   box.style.maxHeight=Math.max(155,above,below)+'px';
 }
 for(const field of f.querySelectorAll('.entry-field')){
   const name=field.dataset.field,trigger=field.querySelector('.entry-trigger'),box=field.querySelector('.popup');
   const input=f.elements.namedItem(name);
   const commit=value=>{
     input.value=value;
     input.dispatchEvent(new Event('input',{bubbles:true}));
     if(name==='priority'){
       trigger.innerHTML=priorityLabel(value)+i('ChevronDown',17);
       for(const b of box.children)b.setAttribute('aria-checked',String(b.value===value));
     }
     close(true);
   };
   function open(direction){
     close();
     opened={box,trigger,field};box.hidden=false;trigger.setAttribute('aria-expanded','true');
     if(name==='due')dateMenu(box,input,commit,direction!=='input');
     if(name==='time')timeMenu(box,input,commit,direction!=='input');
     if(name==='priority'){
       const items=[...box.children];
       const active=direction==='ArrowUp'?items.at(-1):direction==='ArrowDown'?items[0]:box.querySelector('[aria-checked=true]');
       active.focus({preventScroll:true});
     }
     place();
   }
   trigger.onclick=()=>box.hidden?open():close(true);
   trigger.onkeydown=ev=>{
     if(['ArrowDown','ArrowUp'].includes(ev.key)){ev.preventDefault();open(ev.key)}
   };
   if(name==='priority'){
     for(const b of box.children)b.onclick=()=>commit(b.value);
     box.onkeydown=ev=>{
       const buttons=[...box.children],pos=buttons.indexOf(ev.target);
       const idx={ArrowDown:(pos+1)%4,ArrowUp:(pos+3)%4,Home:0,End:3};
       if(Object.hasOwn(idx,ev.key)){ev.preventDefault();buttons[idx[ev.key]].focus()}
       if(ev.key==='Tab')close(true);
     };
   }else{
     input.onblur=()=>{const value=(name==='time'?cleanTime:cleanDate)(input.value);if(value)input.value=value};
     input.onkeydown=ev=>{
       if(ev.key==='ArrowDown'){ev.preventDefault();open()}
     };
     input.oninput=ev=>{if(ev.isTrusted)close()};
     input.onclick=()=>{if(box.hidden)open('input')};
   }
 }
 const dismiss=ev=>{if(opened&&!opened.field.contains(ev.target))close()};
 panel.onpointerdown=dismiss;
 panel.addEventListener("focusin",dismiss);
 panel.onkeydown=ev=>{
   if(ev.key==='Escape'&&opened){ev.preventDefault();ev.stopPropagation();close(true)}
 };
 panel.oncancel=ev=>{if(opened){ev.preventDefault();close(true)}};
 const observer=new ResizeObserver(place);
 observer.observe(panel);
 f.dispose=()=>{
   observer.disconnect();
   panel.removeEventListener('focusin',dismiss);
   panel.onpointerdown=panel.onkeydown=panel.oncancel=panel.onclose=null;
 };
 panel.onclose=f.dispose;
}
function dateMenu(box,input,commit,focus){
 const value=cleanDate(input.value);
 let cursor=value||today;
 const moveMonth=delta=>{
   const d=date(cursor);
   const day=d.getDate();d.setDate(1);d.setMonth(d.getMonth()+delta);
   if(d.getFullYear()<1||d.getFullYear()>9999)return;
   const last=new Date(d);last.setMonth(last.getMonth()+1);last.setDate(0);
   d.setDate(Math.min(day,last.getDate()));cursor=iso(d).padStart(10,'0');
 };
 function draw(focusDay=true){
   const start=cursor.slice(0,8)+'01',lead=(date(start).getDay()+6)%7;
   const cells=Array.from({length:42},(_,idx)=>{
     const d=offset(start,idx-lead).padStart(10,'0');
     if(!cleanDate(d))return '<span></span>';
     return `<button type="button" tabindex="${d===cursor?0:-1}" data-date="${d}" class="${d.slice(0,7)!==start.slice(0,7)?'outside ':''}${d===today?'now':''}" aria-label="${d} 周${week(d)}" aria-pressed="${d===value}">${+d.slice(-2)}</button>`;
   }).join('');
   box.innerHTML=`<div class="line mini-head"><b aria-live="polite">${start.slice(0,4)} 年 ${+start.slice(5,7)} 月</b><div class="spacer"></div>
    <button type="button" class="icon" data-step="-1" aria-label="上个月">${i('ChevronLeft',17)}</button>
    <button type="button" class="icon" data-step="1" aria-label="下个月">${i('ChevronRight',17)}</button></div>
    <div class="mini-grid">${[...'一二三四五六日'].map(x=>'<span>'+x+'</span>').join('')}${cells}</div>
    <div class="picker-foot"><button type="button" value="">清除</button><div class="spacer"></div><button type="button" value="${today}">今天</button><button type="button" value="${tomorrow}">明天</button></div>`;
   if(focusDay)box.querySelector('[tabindex="0"]').focus({preventScroll:true});
 }
 box.onclick=ev=>{
   const b=ev.target.closest('button');if(!b)return;
   if(b.dataset.step){
     const step=b.dataset.step;moveMonth(+step);draw(false);
     box.querySelector('[data-step="'+step+'"]').focus({preventScroll:true});
   }else commit(b.dataset.date||b.value);
 };
 box.onkeydown=ev=>{
   if(!ev.target.dataset.date)return;
   const shifts={ArrowRight:1,ArrowLeft:-1,ArrowUp:-7,ArrowDown:7};
   if(Object.hasOwn(shifts,ev.key)){
     const next=offset(cursor,shifts[ev.key]).padStart(10,'0');
     if(cleanDate(next))cursor=next;
   }else if(ev.key==='PageDown'||ev.key==='PageUp')moveMonth(ev.key==='PageDown'?1:-1);
   else return;
   ev.preventDefault();draw();
 };
 draw(focus);
}
function timeMenu(box,input,commit,focus){
 const time=cleanTime(input.value)||'09:00';
 const parts=time.split(':');
 const column=(n,k,unit)=>`<div class="time-col"><small>${unit}</small><div role="listbox" aria-label="${unit}">${Array.from({length:n},(_,j)=>`<button type="button" role="option" data-unit="${k}" aria-selected="${parts[k]===pad(j)}" tabindex="${parts[k]===pad(j)?0:-1}" value="${pad(j)}">${pad(j)}</button>`).join('')}</div></div>`;
 box.innerHTML=`<div class="time-columns">${column(24,0,'小时')}${column(60,1,'分钟')}</div>
 <div class="quick-times">${['08:00','12:00','18:00','23:59'].map(t=>`<button type="button" data-time="${t}">${t}</button>`).join('')}</div>
 <div class="picker-foot"><button type="button" data-time="">清除</button><div class="spacer"></div><button type="button" class="primary">确定</button></div>`;
 function center(b){
   const area=b.parentElement;
   area.scrollTop=b.offsetTop-(area.clientHeight-b.offsetHeight)/2;
 }
 function pick(b){
   const current=b.parentElement.querySelector('[aria-selected=true]');
   current.setAttribute('aria-selected','false');current.tabIndex=-1;
   parts[+b.dataset.unit]=b.value;
   b.setAttribute('aria-selected','true');b.tabIndex=0;b.focus({preventScroll:true});
   center(b);
 }
 box.onclick=ev=>{
   const b=ev.target.closest('button');if(!b)return;
   if(b.dataset.unit!==undefined)pick(b);
   else commit(b.dataset.time??parts.join(':'));
 };
 box.onkeydown=ev=>{
   const b=ev.target;if(b.dataset.unit===undefined)return;
   const list=b.parentElement;
   const next={ArrowUp:b.previousElementSibling,ArrowDown:b.nextElementSibling,Home:list.firstElementChild,End:list.lastElementChild};
   if(Object.hasOwn(next,ev.key)){ev.preventDefault();if(next[ev.key])pick(next[ev.key])}
   if(ev.key==='ArrowLeft'||ev.key==='ArrowRight'){
     ev.preventDefault();box.querySelectorAll('[aria-selected=true]')[ev.key==='ArrowRight'?1:0].focus({preventScroll:true});
   }
   if(ev.key==='Enter'){ev.preventDefault();commit(parts.join(':'))}
 };
 const selected=box.querySelectorAll('[aria-selected=true]');
 selected.forEach(center);if(focus)selected[0].focus({preventScroll:true});
}

function confirmReset(){
 const dialog=document.createElement('dialog');
 dialog.className='reset-confirm';dialog.setAttribute('aria-labelledby','reset-title');
 dialog.innerHTML=`<div class="line"><span class="reset-icon">${i('RotateCcw',20)}</span><h3 id="reset-title">恢复原字段？</h3></div>
 <p>将清除这条事项的手动修正，恢复来源中的内容。事项状态保持不变。</p>
 <div class="line save-line"><button type="button" class="secondary" autofocus>取消</button><button type="button" class="primary">确认恢复</button></div>`;
 document.body.append(dialog);
 dialog.querySelector('.secondary').onclick=()=>dialog.close();
 dialog.querySelector('.primary').onclick=()=>dialog.close('restore');
 dialog.onclose=()=>{
   dialog.remove();
   if(dialog.returnValue==='restore')post({op:'reset',id:selected});
 };
 dialog.showModal();
}
function choose(){
 const e=byId(selected),suggested=similar(e);
 show('合并事项',`<h2>${esc(e.title)}</h2><p>保留上方事项的标题、时间和状态，把另一条作为证据。合并后可从来源区拆分。</p>
 <div class="find-wrap"><input id="find" type="search" placeholder="查找另一条待处理事项" aria-label="查找另一条事项">${btn('clear-search',i('X',15),'find','clear-search','清除搜索')}</div><div id="choices"></div>`);
 const search=()=>{
 const key=$('#find').value.trim();
 $('#choices').innerHTML=[...new Set(suggested.concat(active))].filter(x=>x!==e&&x.refs.every(r=>r.owner===x.id)&&x.title.includes(key)).map(x=>`<div class="evidence"><strong>${suggested.includes(x)?'可能重复 · ':''}${esc(x.title)}</strong><p>${esc(x.due+' '+x.time+' · '+x.label)}</p>${btn('merge','合并这条',x.id,'text')}</div>`).join('')||'<p>未找到可合并项</p>';
 };
 $('#find').oninput=search;search();
}
async function post(action,quick=false){
 if(busy)return;
 busy=true;
 try{
 const res=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-Board':'1'},body:JSON.stringify({version:db.version,...action})});
 const data=await res.json();if(!res.ok)throw Error(data.error||'请求失败');
 if(action.op==='import'){panel.close();feedRecords=null}
 index(data);render();
 if(!quick&&data.id)detail(data.id);
 notice(action.op==='refresh'?'已载入最新数据':action.op==='import'?'已导入本地看板':quick?(action.state==='done'?'已完成，可在历史记录恢复':'已恢复待处理'):'已保存到本地');
 }catch(err){notice(err.message)}finally{busy=false}
}
function go(v,t=''){
 panel.close();document.body.classList.remove('menu');
 view=v;tag=t;filter=q=picked='';month=today.slice(0,7);render();window.scrollTo(0,0);
 if(v==='articles')loadArticles();
}
document.addEventListener('click',ev=>{
 const target=ev.target.closest('[data-act]');if(!target||busy)return;
 const {act:a,value:v}=target.dataset;
 switch(a){
 case 'pick-feed':previewFeed();break;
 case 'import-now':post({op:'import',records:feedRecords});break;
 case 'export-ics':exportCalendar();break;
 case 'menu':document.body.classList.toggle('menu');break;
 case 'nav':go(v);break;
 case 'reload-posts':loadArticles();break;
 case 'tag':go('tag',v);break;
 case 'tags':show('全部标签','<div class="line wrap">'+[...new Set(active.flatMap(e=>e.tags))].map(t=>btn('tag',pill(t),t)).join('')+'</div>');break;
 case 'mode':cards=v==='cards';content();break;
 case 'filter':filter=v;content();break;
 case 'day':picked=v;month=v.slice(0,7);content();if(view==='cal'||innerWidth<1000)$('.agenda').scrollIntoView({block:'start'});break;
 case 'clear':picked='';content();break;
 case 'month':month=Number(v)?iso(new Date(+month.slice(0,4),+month.slice(5)-1+Number(v),1)).slice(0,7):today.slice(0,7);picked=Number(v)?(view==='cal'?month+'-01':''):today;content();break;
 case 'check':post({op:'state',state:byId(v).status==='open'?'done':'reopened',id:v},true);break;
 case 'detail':detail(v);break;
 case 'view-file':openFile(byId(selected).files,Number(v));break;
 case 'create':form();break;
 case 'edit':form(byId(selected));break;
 case 'choose':choose();break;
 case 'close':panel.close();break;
 case 'state':post({op:a,state:v,id:selected});break;
 case 'merge':case 'split':post({op:a,other:v,id:selected});break;
 case 'reset':confirmReset();break;
 case 'back-detail':detail(selected);break;
 case 'clear-search':{
   const input=document.getElementById(v);
   input.value='';input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();break;
 }
 case 'review':post({op:a,id:selected});break;
 case 'refresh':post({op:a});break;
 }
});
document.addEventListener('keydown',ev=>{
 if(ev.key==='Escape')document.body.classList.remove('menu');
 if((ev.ctrlKey||ev.metaKey)&&ev.key.toLowerCase()==='k'&&!panel.open){ev.preventDefault();$('#search').select()}
});
panel.addEventListener('click',ev=>{if(ev.target===panel&&ev.clientX<panel.getBoundingClientRect().left&&!$('form'))panel.close()});
setInterval(()=>{if(today!==iso(new Date())&&!panel.open){today=iso(new Date());tomorrow=offset(today,1);month=today.slice(0,7);picked='';content()}},30000);
fetch('/api/data').then(r=>r.json()).then(data=>{index(data);render()}).catch(()=>page.textContent='无法读取未名日程，请检查服务并刷新页面。');


async function reloadPublished(){
 if(!db||document.hidden||panel.open||busy||document.activeElement===$('#search'))return;
 try {
   const version=(await (await fetch('/api/version')).json()).version;
   if(version===db.version)return;
   const next=await (await fetch('/api/data')).json();
   if(!busy&&!panel.open&&next.version>db.version){index(next);render();notice('日程已更新')}
 }catch{}
}
setInterval(reloadPublished,30000);
document.addEventListener('visibilitychange',reloadPublished);
function exportCalendar(){
 const dated=active.filter(e=>e.due);
 if(!dated.length)return notice('暂无有日期的待处理事项');
 const clean=s=>s.replace(/\\/g,'\\\\').replace(/\r\n?|\n/g,'\\n').replace(/[,;]/g,c=>'\\'+c);
 const now=new Date().toISOString().replace(/[-:]/g,'').replace(/\.\d+Z$/,'Z');
 const lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Weiming Schedule//Local//ZH'];
 for(const e of dated){
   const dt=e.due.replaceAll('-','');
   lines.push('BEGIN:VEVENT','UID:'+e.id+'@weiming.local','DTSTAMP:'+now,
     e.time?'DTSTART:'+dt+'T'+e.time.replace(':','')+'00':'DTSTART;VALUE=DATE:'+dt,
     'SUMMARY:'+clean(e.title),'DESCRIPTION:'+clean(e.desc),'END:VEVENT');
 }
 lines.push('END:VCALENDAR','');
 const encoder=new TextEncoder();
 const folded=lines.map(line=>{
   let out='',n=0;
   for(const ch of line){
     const size=encoder.encode(ch).length;
     if(n+size>75){out+='\r\n ';n=1}
     out+=ch;n+=size;
   }
   return out;
 }).join('\r\n');
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([folded],{type:'text/calendar;charset=utf-8'}));
 a.download='weiming.ics';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
}
