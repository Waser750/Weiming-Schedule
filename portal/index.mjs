/** Explicit opt-in collector. No network requests when importing this module or using convert. */
import {readFileSync, existsSync, lstatSync} from 'node:fs'
import {resolve,join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {parseArgs} from 'node:util'
import {BASE,courseIdFromHref,courseNameFromText,pickCurrentTermCourses,parseAbsoluteDue,save,digest} from './common.mjs'
import {request,scanCourse} from './scan.mjs'

const root=fileURLToPath(new URL('../runtime/portal/',import.meta.url))
const json=p=>JSON.parse(readFileSync(p,'utf8').replace(/^\uFEFF/,''))
const text=s=>typeof s==='string'?s.trim():''
const names={assignment:'作业',announcement:'公告',task:'任务',resource:'资料',test:'测验入口',forum:'讨论目录',grade_item:'考核项目',tool:'工具入口'}
function checkOutput(dir){
  for(const path of [resolve(dir,'..'),dir,join(dir,'profile'),join(dir,'files')]){
    if(lstatSync(path,{throwIfNoEntry:false})?.isSymbolicLink())throw Error('运行目录请勿使用符号链接或联接')
  }
}

function publicLink(url){
  if(!url)return ''
  try{
    const u=new URL(url,BASE)
    if(u.origin!==BASE || !/^\/webapps\/[a-zA-Z0-9/_.-]+$/.test(u.pathname))return ''
    const target=new URL(u.pathname,BASE)
    for(const [k,v] of u.searchParams){
      if(['course_id','content_id','tabId'].includes(k)&&/^_\d+_\d+$/.test(v))target.searchParams.set(k,v)
      if((k==='method'&&v==='search')||(k==='mode'&&v==='view')||(k==='context'&&v==='course_entry')||(k==='handle'&&v==='announcements_entry'))target.searchParams.set(k,v)
    }
    if(!/^\/webapps\/(assignment\/uploadAssignment|blackboard\/(content\/listContent\.jsp|execute\/(courseMain|announcement|taskEditList)))$/.test(target.pathname))return ''
    return target.href
  }catch{return ''}
}

export function convert(bundle,{all=false,partial=false,live=false}={}){
  if(!Array.isArray(bundle?.items)||!bundle.items.length)throw Error('教学网数据为空或没有 items')
  if(bundle.status!=='ok'&&!(partial&&bundle.status==='partial'))throw Error('缺少完整扫描回执。请检查 status、errors 和 coverage。')
  const rows=[],seen=new Set()
  for(const it of bundle.items){
    if(!Object.hasOwn(names,it?.kind))throw Error('无法识别的教学网记录类型')
    const title=text(it.title), key=text(it.key), course=text(it.course)||'教学网'
    if(!key||!title||seen.has(key))throw Error('记录没有稳定的 key、标题或存在重复 key')
    seen.add(key)
    if(!all&&!(['task','assignment','announcement','test'].includes(it.kind)
      ||(it.kind==='resource'&&/作业|期末|截止|报名|考试|提交|报告|assignment|exam/i.test(title+' '+text(it.body)))))continue
    const docs=Array.isArray(it.documents)?it.documents:[]
    const parsed=parseAbsoluteDue(it.due_raw)
    const date=text(it.due)||parsed.due||''
    if(date&&(!/^20\d\d-\d\d-\d\d$/.test(date)||parseAbsoluteDue(date).due!==date))throw Error('无效的 due 日期')
    const time=date?(text(it.due_time)||(date===parsed.due&&parsed.time)||''):''
    if(time&&!/^([01]\d|2[0-3]):[0-5]\d$/.test(time))throw Error('无效的 due_time 时间')
    const lines=[text(it.folder),it.submission==='submitted'?'已提交的历史记录':'',
      text(it.published_raw),text(it.due_raw),text(it.body),
      ...docs.map(d=>'附件 · '+text(d.name)+(live&&d.status==='saved'?'':'（仅索引）'))].filter(Boolean)
    const full=lines.join('\n')
    const files=live?docs.filter(d=>d.status==='saved').map(d=>d.local):[]
    rows.push({id:'portal-'+digest(key).slice(0,32),source:'teaching',title:(course+' · '+title).slice(0,490),
      label:('教学网 · '+names[it.kind]+' · '+course).slice(0,120),
      desc:full.length>49000?full.slice(0,49000)+'\n[长文节选，请查看原始材料]':full,
      tags:[names[it.kind]],submission:it.submission==='submitted'?'submitted':'',
      due:date,time,link:publicLink(it.link),files:[...new Set(files)]})
  }
  return rows
}

export async function scan(page,{files=false,all=false,previous=null}={},dir=root){
  const bundle={generated_at:new Date().toISOString(),items:[],coverage:[],courses:[],warnings:[],errors:[]}
  const links=await page.evaluate(()=>[...document.querySelectorAll('a[href*="type=Course"]')].map(a=>({
    href:a.href,text:a.innerText.trim(),section:a.closest('.portlet,.module')?.querySelector('.portletHeader,h2,h3,.moduleTitle')?.innerText||''
  })))
  const map=new Map()
  for(const row of links){
    const courseId=courseIdFromHref(row.href)
    if(!courseId){bundle.errors.push('unknown_course_link');continue}
    map.set(courseId,{courseId,name:courseNameFromText(row.text),section:row.section})
  }
  const list=[...map.values()]
  const picked=all?{courses:list,scope:'all'}:pickCurrentTermCourses(list)
  if(!picked.courses.length)throw Error('没有找到可读课程，请核实登录状态和个人主页布局')
  for(const old of previous?.courses||[]){
    if(!picked.courses.some(c=>c.courseId===old.courseId))bundle.warnings.push('course_no_longer_listed:'+old.courseId)
  }
  bundle.course_scope=picked.scope
  if(picked.note)bundle.warnings.push(picked.note)
  bundle.courses_total=list.length
  bundle.courses=picked.courses
  const taskPath='/webapps/blackboard/execute/taskEditList?tabId=_1_1'
  const tasks=await request(page,'tasks',taskPath)
  if(tasks.error)bundle.errors.push('tasks:'+tasks.error)
  else for(const t of tasks.rows)bundle.items.push({kind:'task',key:'task:'+(t.id||digest(t.body)),title:t.title||t.body.split('\n')[0],body:t.body,link:BASE+taskPath})
  const budget=files?{count:0,bytes:0}:null
  for(const course of picked.courses){
    const {items,audit}=await scanCourse(page,course,dir,request,budget)
    bundle.coverage.push(audit)
    bundle.items.push(...items)
    bundle.errors.push(...audit.gaps.map(x=>course.courseId+':'+x))
    bundle.warnings.push(...audit.warnings.map(x=>course.courseId+':'+x))
    if(audit.status==='login_required')throw Error('登录已失效，请重新登录')
  }
  bundle.status=bundle.errors.length?'partial':'ok'
  bundle.courses_scanned=bundle.coverage.filter(x=>x.status==='ok').length
  const old=new Map((previous?.items||[]).map(x=>[x.key,x.version]))
  for(const x of bundle.items){
    x.version=digest(JSON.stringify([x.title,x.body,x.due_raw,x.submission,x.documents]))
    x.change=!old.has(x.key)?'new':old.get(x.key)===x.version?'same':'updated'
    old.delete(x.key)
  }
  if(bundle.status==='ok')bundle.removed=[...old.keys()]
  return bundle
}

async function runBrowser(options,dir){
  const {chromium}=await import('playwright').catch(()=>{throw Error('未安装 playwright，请查看 portal/README.md')})
  const context=await chromium.launchPersistentContext(join(dir,'profile'),{headless:options.headless||false,acceptDownloads:false})
  try{
    const page=context.pages()[0]||await context.newPage()
    const home=BASE+'/webapps/portal/execute/tabs/tabAction?tab_tab_group_id=_1_1'
    console.log('请在独立浏览器中完成登录，停在包含课程列表的教学网主页。')
    await page.goto(home,{waitUntil:'domcontentloaded'})
    await page.waitForFunction(origin=>location.origin===origin&&!document.querySelector('input[type=password]')&&
      !!document.querySelector('a[href*="type=Course"]'),BASE,{timeout:options.headless?20000:300000})
    await page.waitForLoadState('load',{timeout:30000})
    const prev=join(dir,options.all?'previous-all.json':'previous.json')
    const bundle=await scan(page,{...options,previous:existsSync(prev)?json(prev):null},dir)
    save(join(dir,'bundle.json'),bundle)
    console.log('完整扫描课程',bundle.courses_scanned,'范围内课程',bundle.courses.length,'缺口',bundle.errors.length,'提示',bundle.warnings.length)
    if(bundle.status==='ok')save(prev,bundle)
    return bundle
  }finally{await context.close()}
}

export async function main(args,dir=root){
  const {values,positionals}=parseArgs({args,allowPositionals:true,options:{
    files:{type:'boolean'},all:{type:'boolean'},headless:{type:'boolean'},'allow-partial':{type:'boolean'}
  }})
  const [command,input]=positionals,live=command==='scan'
  if(live?positionals.length!==1:command!=='convert'||positionals.length!==2||values.files||values.headless){
    throw Error('用法 node portal/index.mjs scan [--files] [--headless] [--all] [--allow-partial] 或 convert <bundle.json> [--all] [--allow-partial]')
  }
  checkOutput(dir)
  const bundle=live?await runBrowser(values,dir):json(input)
  const rows=convert(bundle,{all:values.all,partial:values['allow-partial'],live})
  if(bundle.status==='partial')console.warn('本次仅导出部分课程内容，须人工核对覆盖缺口')
  if(!rows.length)throw Error('没有可导入的记录，请检查筛选范围或使用 --all')
  if(Buffer.byteLength(JSON.stringify(rows,null,2))+1>32*1024*1024)throw Error('结果超过看板单次导入上限 32 MiB，请分批转换')
  const file=join(dir,'teaching.json')
  save(file,rows)
  console.log('输出',rows.length,'项',file)
}

if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  main(process.argv.slice(2)).catch(err=>{
    console.error('导出未完成，请勿使用旧结果。',err.name==='TimeoutError'?'登录或加载超时':String(err.message).split('\n')[0])
    process.exitCode=1
  })
}
