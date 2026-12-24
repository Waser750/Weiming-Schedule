import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {parseAbsoluteDue,courseIdFromHref,courseNameFromText,BASE,pickCurrentTermCourses} from './common.mjs'
import {nextStep,scanCourse} from './scan.mjs'
import {convert,scan,main} from './index.mjs'

const temp=()=>mkdtempSync(fileURLToPath(new URL('./.test-',import.meta.url)))
const code=n=>'_'+n+'_1'
const mockCourse={courseId:code(7),name:'示例课程'}
const folder=n=>'/webapps/blackboard/content/listContent.jsp?course_id='+code(7)+'&content_id='+code(n)
const detail='/webapps/assignment/uploadAssignment?course_id='+code(7)+'&content_id='+code(2)
const launcher='/webapps/portal/frameset/launcher?type=Course&id=PkId%7Bkey='+code(7)+'%7D'
const assignment={key:'example-task',title:'周练',kind:'assignment',course:mockCourse.name,link:BASE+detail+'&other=hidden',due_raw:'到期日期 2031年4月8日 下午 3:05'}
const bundle={status:'ok',items:[assignment]}
test('explicit dates and course selection',()=>{
  assert.deepEqual(parseAbsoluteDue(assignment.due_raw),{due:'2031-04-08',time:'15:05'})
  assert.deepEqual(parseAbsoluteDue('2032-02-29 12:15'),{due:'2032-02-29',time:'12:15'})
  assert.equal(parseAbsoluteDue('2031-02-29').due,null)
  assert.equal(parseAbsoluteDue('下周截止').due,null)
  assert.equal(parseAbsoluteDue('2031-03-15 上课时间 10:00').time,null)
  assert.equal(courseIdFromHref(launcher),code(7))
  assert.equal(courseIdFromHref('https://example.org'+launcher),'')
  assert.equal(courseNameFromText('示例课'),'示例课')
  assert.equal(pickCurrentTermCourses([{section:'本学期'},{}]).courses.length,1)
  assert(!nextStep(folder(2),'folder',code(8)))
  assert(!nextStep('https://example.org'+folder(2),'folder',code(7)))
})
test('offline records cannot inject file paths or external links',()=>{
  const items=[{...assignment,documents:[{name:'说明',status:'saved',local:'../hidden'}]},
    {...assignment,key:'submitted',submission:'submitted'},
    {...assignment,key:'material',kind:'resource',title:'笔记',link:'https://example.org/'}]
  const rows=convert({status:'ok',items})
  assert.equal(rows.length,2)
  assert.equal(rows[1].submission,'submitted')
  assert.equal(rows[0].link,BASE+detail)
  assert.deepEqual(rows[0].files,[])
  assert.equal(rows[0].time,'15:05')
  assert.equal(rows[0].id,convert(bundle)[0].id)
  assert.equal(convert({status:'ok',items},{all:true})[2].link,'')
  assert.throws(()=>convert({status:'ok',items:[assignment,assignment]}))
  assert.throws(()=>convert({status:'partial',items}))
  assert.equal(convert({status:'partial',items},{partial:true}).length,2)
})
test('CLI conversion writes local JSON and leaves previous output alone on invalid input',async()=>{
  const dir=temp()
  try{
    const input=join(dir,'input.json'),out=join(dir,'teaching.json')
    writeFileSync(input,JSON.stringify(bundle))
    await main(['convert',input],dir)
    assert.deepEqual(JSON.parse(readFileSync(out)),convert(bundle))
    writeFileSync(input,'{}')
    await assert.rejects(main(['convert',input],dir))
    assert.deepEqual(JSON.parse(readFileSync(out)),convert(bundle))
  }finally{rmSync(dir,{recursive:true})}
})
test('offline walk of menus, assignment detail, file and pagination, no test launches',async()=>{
  const dir=temp(),calls=[]
  let revision='说明'
  const page={
    evaluate:async (fn,args)=>{
      if(!args)return [{href:launcher,text:mockCourse.name,section:'本学期'}]
      if(fn.name==='download')return {data:Buffer.from('%PDF-1.4\n%%EOF').toString('base64')}
      const [path,kind]=args
      calls.push(kind)
      if(kind==='tasks')return {rows:[]}
      if(kind==='ann')return {menu:[{name:'课程资料',path:folder(1)}],rows:[{title:'课程通知',body:revision}]}
      if(kind==='folder'&&path===folder(1))return {rows:[{title:'第二周',body:'第二周',links:[{name:'第二周',path:folder(2)}]}]}
      if(kind==='folder'&&path===folder(2))return {rows:[{title:'周练',body:'说明',links:[{name:'周练',path:detail}]}],next:[{path:folder(2)+'&page=2'}]}
      if(kind==='folder'&&path.endsWith('&page=2'))return {rows:[{title:'练习测验',body:'',links:[{name:'测验',path:'/webapps/assessment/takeTest'}]}]}
      if(kind==='detail')return {state:'submission_form',body:'练习内容',raw:assignment.due_raw,
        links:[{name:'练习.pdf',path:'/bbcswebdav/pid-1-dt-content-rid-1'}]}
      throw Error('unexpected request')
    }
  }
  try{
    const b=await scan(page,{files:true},dir)
    assert.equal(b.status,'ok')
    assert.deepEqual(calls,['tasks','ann','folder','folder','folder','detail'])
    const rows=convert(b,{live:true})
    assert.equal(rows.length,3)
    const row=rows.find(x=>x.title.includes('周练'))
    assert.equal(row.due,'2031-04-08')
    assert.equal(readFileSync(join(dir,row.files[0]),'utf8'),'%PDF-1.4\n%%EOF')
    revision='更新内容'
    const updated=await scan(page,{previous:b},dir)
    assert.equal(updated.items.find(x=>x.kind==='announcement').change,'updated')
    assert.equal(updated.items.find(x=>x.kind==='test').change,'same')
  }finally{rmSync(dir,{recursive:true})}
})
test('lost session and cycling pagination do not count as complete coverage',async()=>{
  const failed=await scanCourse(null,mockCourse,null,async()=>({error:'login_required'}))
  assert.equal(failed.audit.status,'login_required')
  const bad=await scanCourse(null,mockCourse,null,async(_page,kind,path)=>({rows:[],menu:[{name:'资料',path:folder(1)}],next:[{path}]}))
  assert.equal(bad.audit.status,'partial')
  assert(bad.audit.gaps.some(x=>x.includes('cycle')))
})
