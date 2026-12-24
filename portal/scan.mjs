import {readPage,download} from './readPage.mjs'
import {join} from 'node:path'
import {BASE,parseAbsoluteDue,assignmentItemKey,announcementItemKey,LIMITS,digest,save} from './common.mjs'

const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms))
const count=(items,kind)=>items.filter(i=>i.kind===kind).length
const files=links=>(links||[]).filter(l=>l.path.startsWith('/bbcswebdav/'))
const contentID=u=>new URL(u,BASE).searchParams.get('content_id')
const clean=s=>s.replace(/\s/g,'').toLowerCase()
const sameCourse=(path,id)=>{
  const u=new URL(path,BASE)
  return u.origin===BASE && u.searchParams.get('course_id')===id
}
export function nextStep(path,kind,id){
  if(!sameCourse(path,id))return false
  const u=new URL(path,BASE)
  if(kind==='ann')return u.pathname==='/webapps/blackboard/execute/announcement'&&u.searchParams.get('method')==='search'
  return kind==='folder'&&u.pathname==='/webapps/blackboard/content/listContent.jsp'&&/^_\d+_\d+$/.test(contentID(path))
}
export async function request(page,kind,path){
  for(let round=0;round<2;round++){
    await sleep(140)
    const v=await page.evaluate(readPage,[path,kind])
    if(v?.error!=='network_or_sso'&&v?.error!=='http_503')return v
    if(round)return v
    await sleep(1100)
  }
}

function fileType(data, name){
  const head=data.subarray(0,12).toString('hex')
  if(head.startsWith('255044462d'))return 'pdf'
  if(head.startsWith('ffd8ff'))return 'jpg'
  if(head.startsWith('89504e470d0a1a0a'))return 'png'
  if(/^47494638(37|39)61/.test(head))return 'gif'
  if(head.startsWith('52494646')&&head.endsWith('57454250'))return 'webp'
  if(/\.txt$/i.test(name)&&!data.includes(0)){
    try{new TextDecoder('utf8',{fatal:true}).decode(data);return 'txt'}catch{return ''}
  }
  const office=name.match(/\.(doc|ppt|xls)(x?)$/i)
  if(office && head.startsWith(office[2]?'504b0304':'d0cf11e0a1b11ae1'))return office[0].slice(1).toLowerCase()
  return ''
}

async function extract(page,dataDir,file,budget){
  if(budget.count>=60 || budget.bytes>=256*1024*1024)return {status:'limit'}
  budget.count++
  try{
    await sleep(200)
    const result=await page.evaluate(download,[file.path,Math.min(48*1024*1024,256*1024*1024-budget.bytes)])
    if(!result?.data)return {status:result?.error||'empty_download'}
    const bytes=Buffer.from(result.data,'base64')
    budget.bytes+=bytes.length
    const ext=fileType(bytes,file.name)
    if(!ext)return {status:'unsupported_type'}
    const sha256=digest(bytes)
    const name=file.name.replace(/\.[a-z0-9]{1,5}$/i,'').normalize().replace(/[^\p{L}\p{N} _-]+/gu,'_').slice(0,52).trim()
    const local='files/'+sha256.slice(0,20)+'-'+(name||'document')+'.'+ext
    save(join(dataDir,local),bytes)
    return {status:'saved',sha256,local}
  }catch{return {status:'download_failed'}}
}

export async function scanCourse(page,course,dataDir,read=request,budget=null){
  const id=course.courseId, name=course.name
  const audit={course_id:id,course:name,menu:[],folders:[],pages:0,gaps:[],warnings:[],checks:{},grade_index:[]}
  const items=new Map(),seen=new Set(),queue=[],details=[]
  const gap=why=>audit.gaps.push(why)
  let login=false,remaining=LIMITS.MAX_ITEMS_PER_COURSE,folderCount=0
  async function load(kind,path){
    if(login)return null
    audit.pages++
    let r
    try{r=await read(page,kind,path)}catch{r={error:'read_exception'}}
    if(!r||r.error){
      if(r?.error==='login_required')login=true
      gap(kind+':'+(contentID(path)||id)+':'+(r?.error||'empty_response'))
      return null
    }
    return r
  }
  function add(kind,row,link,folder=''){
    const title=row.title||row.body?.split('\n')[0]||''
    if(!title){gap('empty_title:'+row.id);return}
    const cid=row.id||digest(title+'|'+folder).slice(0,16)
    const key=kind==='assignment'?assignmentItemKey(id,cid):kind==='announcement'?
      announcementItemKey(id,row.id,name,title,row.published,row.body):'teaching:'+id+':'+kind+':'+cid
    if(items.has(key)){
      const item=items.get(key)
      if(!item.body&&row.body)item.body=row.body.slice(0,LIMITS.MAX_BODY_CHARS)
      item.documents.push(...files(row.links))
      return
    }
    if(row.body?.length>LIMITS.MAX_BODY_CHARS)gap('body_limit:'+cid)
    const it={key,source:'teaching',course_id:id,course:name,kind,item_id:cid,title,folder,
      published_raw:row.published||'',body:(row.body||'').slice(0,LIMITS.MAX_BODY_CHARS),
      due_raw:'',due:null,due_time:null,detail_status:'ok',link:BASE+link,documents:files(row.links)}
    items.set(key,it)
    if(kind==='assignment')details.push(it)
    return it
  }
  function visit(link,depth,trail){
    if(!sameCourse(link.path,id))return false
    const cid=contentID(link.path)
    if(nextStep(link.path,'folder',id)){
      if(depth>LIMITS.MAX_FOLDER_DEPTH)gap('depth_limit:'+cid)
      else if(!queue.some(x=>x.cid===cid)){
        if(++folderCount>LIMITS.MAX_FOLDERS_PER_COURSE)gap('folder_limit:'+cid)
        else queue.push({cid,depth,trail:[...trail,link.name],path:link.path})
      }
      return true
    }
    if(link.path.startsWith('/webapps/assignment/uploadAssignment?')&&/^_\d+_\d+$/.test(cid)){
      add('assignment',{id:cid,title:link.name},link.path,trail.join(' / '))
      return true
    }
    return false
  }
  async function pages(kind,start,consume){
    let path=start
    for(let i=0;path;i++){
      if(i>=LIMITS.MAX_PAGES_PER_FOLDER||seen.has(path)){gap(kind+':pagination_limit_or_cycle');break}
      seen.add(path)
      const r=await load(kind,path)
      if(!r)break
      consume(r,path)
      const next=r.next?.[0]?.path
      if(next&&(!nextStep(next,kind,id)||(kind==='folder'&&contentID(next)!==contentID(start)))){gap(kind+':unrecognized_pagination');break}
      path=next
    }
  }
  let menu
  await pages('ann','/webapps/blackboard/execute/announcement?method=search&context=course_entry&course_id='+id+'&handle=announcements_entry&mode=view',(r,path)=>{
    menu=r.menu
    for(const row of r.rows)add('announcement',row,path)
    audit.checks.announcements=(audit.checks.announcements||0)+r.rows.length
  })
  if(!menu?.length&&!login)menu=(await load('menu','/webapps/blackboard/execute/courseMain?course_id='+id))?.menu
  if(!menu?.length)gap('no_confirmed_menu')
  for(const l of menu||[]){
    audit.menu.push(l.name)
    if(visit(l,1,[]))continue
    const type=/^(个人成绩|我的成绩|My Grades)$/i.test(l.name)?'grades':/答疑讨论|讨论区|Discussion/i.test(l.name)?'forums':null
    if(type&&sameCourse(l.path,id)&&l.path.startsWith('/webapps/blackboard/content/launchLink.jsp?')){
      const r=await load(type,l.path)
      if(!r)continue
      audit.checks[type]=r.rows.length
      if(type==='grades')audit.grade_index=r.rows.map(x=>x.body)
      else for(const row of r.rows)add('forum',row,l.path)
    }else if(/作业|测验|考试|测试|学习模块|教学内容|课程资料|课程大纲|任务|在线练习|assignment|test/i.test(l.name)){
      add('tool',{id:digest(l.path).slice(0,16),title:l.name,body:'课程工具入口，未启动或提交测试'},sameCourse(l.path,id)?l.path:'/webapps/blackboard/execute/courseMain?course_id='+id)
      gap('unparsed_tool:'+l.name)
    }
  }
  for(const f of queue){
    if(login||remaining<0)break
    const folder=f.trail.join(' / ')
    await pages('folder',f.path,(r,path)=>{
      audit.folders.push({folder,path,count:r.rows.length})
      for(const row of r.rows){
        if(--remaining<0){gap('item_limit');break}
        let child=false,assignment=false
        for(const l of row.links){
          if(l.path.startsWith('/webapps/assignment/uploadAssignment?')&&sameCourse(l.path,id)){
            const cid=contentID(l.path)
            if(!/^_\d+_\d+$/.test(cid)){gap('invalid_assignment');continue}
            assignment=true
            add('assignment',{...row,id:cid},l.path,folder)
          }else if(visit(l,f.depth+1,f.trail))child=true
        }
        if(assignment)continue
        if(child&&!files(row.links).length&&clean(row.title)===clean(row.body))continue
        const test=row.links.some(l=>/assessment|launchTest|testLauncher|takeTest/i.test(l.path))
        add(test?'test':'resource',row,path,folder)
      }
    })
  }
  for(const it of details){
    const r=await load('detail',it.link.slice(BASE.length))
    if(!r){it.detail_status='failed';it.submission='unknown';continue}
    it.due_raw=r.raw
    it.submission=r.state
    it.body=[it.body,r.body].filter(Boolean).join('\n')
    it.documents.push(...files(r.links))
    const parsed=parseAbsoluteDue(r.raw)
    it.due=parsed.due;it.due_time=parsed.time
    if(r.raw&&!parsed.due)gap('unparsed_due:'+it.item_id)
  }
  for(const raw of audit.grade_index){
    const title=raw.split(/到期日期|Due Date/i)[0].trim()
    const it=details.find(x=>clean(x.title)===clean(title))
    const date=raw.match(/(?:到期日期|Due Date)[:： ]+(20\d\d)-(\d+)-(\d+)/i)
    const due=date&&parseAbsoluteDue(date[1]+'年'+date[2]+'月'+date[3]+'日').due
    if(it){
      if(due&&it.due&&due!==it.due)gap('conflicting_due:'+it.item_id)
      if(due&&!it.due){it.due=due;it.due_raw='成绩项目 '+raw}
    }else{
      const grade=menu.find(l=>/成绩|Grades/.test(l.name))
      const x=add('grade_item',{title,body:raw},grade.path)
      if(x&&due){x.due=due;x.due_raw=raw}
    }
  }

  for(const it of items.values()){
    it.documents=[...new Map(it.documents.map(x=>[x.path,x])).values()]
    it.attachments=it.documents.map(x=>x.name)
    for(const doc of it.documents){
      doc.status='indexed'
      if(login||!budget||it.submission==='submitted')continue
      const useful=['announcement','assignment'].includes(it.kind)
        || (it.kind==='resource'&&/作业|考试|截止|安排|通知|提交|课表|报名|要求|实验|报告|assignment|exam/i.test(it.title+' '+doc.name))
      if(!useful||/\.(mp[34]|mov|avi|zip|rar)$/i.test(doc.name))continue
      Object.assign(doc,await extract(page,dataDir,doc,budget))
      if(doc.status!=='saved')audit.warnings.push(it.title+':'+doc.status)
    }
  }
  const list=[...items.values()]
  audit.counts=Object.fromEntries([...new Set(list.map(i=>i.kind))].map(k=>[k,count(list,k)]))
  audit.status=login?'login_required':audit.gaps.length?'partial':'ok'
  return {audit,items:list}
}
