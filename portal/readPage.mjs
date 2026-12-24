// 在教学网同源页面运行。只读课程列表、任务、讨论目录与作业说明，不开启考试或读取分数。
export async function readPage([path, kind]) {
  if (location.origin !== 'https://course.pku.edu.cn') return {error:'login_required'}
  let r
  try {
    r = await fetch(path, {mode:'same-origin',cache:'no-store',signal:AbortSignal.timeout(16000)})
  } catch { return {error:'network_or_sso'} }
  if (/\/login\b|bb-sso/i.test(r.url) || r.status===401) return {error:'login_required'}
  if (!r.ok) return {error:'http_'+r.status}
  const d = new DOMParser().parseFromString(await r.text(),'text/html')
  const all = (s,n=d) => [...n.querySelectorAll(s)]
  const one = (s,n=d) => n.querySelector(s)
  if (one('input[type=password]') || /登录|Login/i.test(d.title)) return {error:'login_required'}
  if (!one('#contentPanel') || /访问被拒|权限不足|发生错误|Access Denied|错误/.test(d.title)) return {error:'unexpected_page'}
  for (const x of all('style,script,noscript,.contextMenuContainer')) x.remove()
  for (const x of all('br,p,div,li,tr,h3')) x.append('\n')
  const text = n => (n?.textContent||'').replace(/[^\S\n]+/g,' ').replace(/ *\n[\n ]*/g,'\n').trim()
  const flat = n => text(n).replace(/\s+/g,' ')
  const links = n => all('a[href]',n).map(a=>{
    try {
      const u=new URL(a.getAttribute('href'),r.url)
      if(u.origin!==location.origin || !/^\/(bbcswebdav\/|webapps\/)/.test(u.pathname))return null
      if(u.username||u.password||/token|ticket|session|nonce|password|;jsessionid|signature/i.test(decodeURIComponent(u.pathname+u.search)))return null
      return {name:flat(a),path:u.pathname+u.search}
    }catch{return null}
  }).filter(Boolean)
  const next = links(one('#contentPanel')).filter(x=>/^(下一页|下页|next|›|»|>)$/i.test(x.name))
  const menu = one('#courseMenuPalette_contents')
  const empty = !!one('#contentPanel .noItems')
  const page = {title:flat(one('#pageTitleText'))||d.title.split(' – ')[0],next,rows:[]}
  if(kind==='menu' || kind==='ann'){
    if(!menu)return {error:'no_course_menu'}
    page.menu=links(menu)
    if(kind==='menu')return page
    if(!one('#announcementList,#announcementForm'))return {error:'announcement_structure'}
    page.rows=all('#announcementList > li').map(n=>({
      id:n.id.replace(/^_/,''),title:flat(one('h3',n)),body:text(one('.vtbegenerated,.announcementBody',n)||n),
      published:flat(one('.details p,.details span',n)).replace(/^.*?发布时间\s*[:：]?\s*/,''),links:links(n)
    }))
  }else if(kind==='folder'){
    if(!one('#content_listContainer')&&!empty)return {error:'folder_structure'}
    page.rows=all('#content_listContainer > li').map(n=>({
      id:n.id.split(':').pop(),title:flat(one('h3',n))||text(n).split('\n')[0],
      body:text(n),links:links(n)
    }))
    if(!page.rows.length&&!empty&&one('#content_listContainer')?.children.length)return {error:'unknown_folder_items'}
  }else if(kind==='detail'){
    const history=one('#assignmentInfo'), form=one('#uploadAssignmentFormId #step1')
    const section=history||form
    if(!section||!text(section))return {error:'detail_structure'}
    page.state=history?'submitted':'submission_form'
    page.body=text(section)
    page.raw=flat(section).match(/(?:到期日期|截止日期|截止时间|Due Date)\s*[:：]?\s*.{1,65}?(?=\s*(?:满分|作业文件|作业说明|Points Possible|$))/i)?.[0]
      || flat(one('#assignMeta2',section)?.closest('.metaSection')) || ''
    page.links=links(section)
  }else if(kind==='grades'){
    if(!one('#grades_wrapper')&&!empty)return {error:'grade_index_structure'}
    page.rows=all('.sortable_item_row .gradable').map(n=>({id:n.closest('.sortable_item_row').id,body:flat(n)}))
      .filter(x=>x.body&&!/^(加权总计|总计|Total|Weighted Total)$/i.test(x.body))
  }else if(kind==='forums'||kind==='tasks'){
    const nodes=all('.inventoryListContainerDiv tbody tr,table.inventoryTable tbody tr,#listContainer_databody > tr')
    if(!nodes.length&&!empty)return {error:kind+'_structure'}
    page.rows=[...new Set(nodes)].map(n=>({id:n.id,title:flat(one('th,a',n)),body:text(n)}))
  }
  return page
}

// 文件通过当前页面的登录态流式读取，只允许教学网内容文件。限制大小，不访问外站。
export async function download([path,limit]){
  if(location.origin!=='https://course.pku.edu.cn'||!/^\/bbcswebdav\/pid-\d+-dt-(?:content|announcement)-rid-/.test(path))return {error:'external_or_unsupported'}
  const r=await fetch(path,{mode:'same-origin',signal:AbortSignal.timeout(24000)})
  if(!r.ok||/text\/html/i.test(r.headers.get('content-type')||''))return {error:'attachment_http_'+r.status}
  const reader=r.body.getReader()
  let bytes=0,parts=[]
  for(;;){
    const {value,done}=await reader.read()
    if(done)break
    bytes+=value.length
    if(bytes>limit){await reader.cancel();return {error:'too_large'}}
    parts.push(value)
  }
  const data=await new Promise((resolve,reject)=>{
    const f=new FileReader()
    f.onload=()=>resolve(f.result.split(',')[1])
    f.onerror=reject
    f.readAsDataURL(new Blob(parts))
  })
  return {data}
}
