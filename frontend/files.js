'use strict';
Object.assign(icons,{
 Paperclip:'<path d="m20 11-9.5 9.5a6 6 0 0 1-8.4-8.4l9.5-9.5a4 4 0 0 1 5.6 5.6l-9.1 9.1a2 2 0 0 1-2.8-2.8l8.4-8.4"/>',
 Download:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
 Minus:'<path d="M5 12h14"/>'
});
const viewer=$('#viewer');
const picture=f=>['jpg','jpeg','webp','gif','png'].includes(f.ext);
const readable=f=>picture(f)||['pdf','docx','pptx','txt'].includes(f.ext);
const fileURL=(f,op)=>'/api/file/'+f.id+'/'+op;
const fileSize=n=>n>=1048576?(n/1048576).toFixed(1)+' MB':Math.max(1,Math.round(n/1024))+' KB';
const downloadLink=f=>`<a class="icon" href="${fileURL(f,'download')}" download title="下载原件" aria-label="下载 ${esc(f.name)}">${i('Download')}</a>`;
function fileSection(files){
 if(!files?.length)return '';
 const images=files.filter(picture),docs=files.filter(f=>!picture(f));
 return `<section class="file-section"><div class="file-heading">${i('Paperclip',16)}参考文件 <small>${files.length}</small></div>
 ${docs.map(f=>`<div class="file-row">
 <button type="button" data-act="view-file" data-value="${files.indexOf(f)}" title="${esc(f.name)}">
 <span class="file-type ${f.ext}">${f.ext.toUpperCase().replace(/X$/,'')}</span>
 <span class="file-desc"><strong>${esc(f.name)}</strong><small>${esc(f.source)} · ${fileSize(f.size)} · ${readable(f)?'预览':'查看文件'}</small></span></button>${downloadLink(f)}</div>`).join('')}
 ${images.length?`<div class="file-gallery ${images.length===1?'solo':''}">${images.map((f,k)=>`<button type="button" data-act="view-file" data-value="${files.indexOf(f)}" aria-label="预览图片 ${k+1} ${esc(f.name)}"><img loading="lazy" src="${fileURL(f,'open')}" alt="${esc(f.name)}">${f.partial?'<span>可能不完整</span>':''}</button>`).join('')}</div>`:''}
 </section>`;
}
let request;
viewer.addEventListener('close',()=>{request?.abort();viewer.replaceChildren()});
function openFile(files,index){
 request?.abort();
 request=new AbortController();
 const {signal}=request;
 const f=files[index],img=picture(f),pdf=f.ext==='pdf';
 const control=(id,icon,label)=>`<button type="button" class="icon" id="${id}" title="${label}" aria-label="${label}">${i(icon)}</button>`;
 viewer.innerHTML=`<div class="viewer-head">
 <div class="file-desc"><strong>${esc(f.name)}</strong><small>${esc(f.source)} · ${fileSize(f.size)}${f.partial?' · 图片可能不完整':''}${['docx','pptx'].includes(f.ext)?' · 文字预览，版式与插图请看原件':''}</small></div>
 ${img||pdf?`<a class="icon" href="${fileURL(f,'open')}" target="_blank" rel="noopener noreferrer" aria-label="在新标签页打开" title="在新标签页打开">${i('ExternalLink')}</a>`:''}
 ${downloadLink(f)}${control('file-close','X','关闭预览')}</div>
 <div class="file-stage" tabindex="0"><div class="file-status" role="status">正在加载…</div></div>
 <div class="viewer-foot">
 ${files.length>1?`<div>${control('prev-file','ChevronLeft','上一个文件')}<small>文件 ${index+1} / ${files.length}</small>${control('next-file','ChevronRight','下一个文件')}</div>`:''}

 <div ${pdf?'hidden style="display:none"':''}>${control('zoom-out','Minus','缩小')}<button class="icon" id="file-scale" title="恢复默认大小">100%</button>${control('zoom-in','Plus','放大')}</div></div>`;
 if(!viewer.open)viewer.showModal();
 $('#file-close').onclick=()=>viewer.close();
 $('#file-close').focus({preventScroll:true});
 const stage=viewer.querySelector('.file-stage');
 let scale=100;
 function zoom(n){
   scale=Math.max(50,Math.min(300,n));
   $('#file-scale').textContent=scale+'%';
   stage.style.setProperty('--zoom',scale/100);
   $('#zoom-out').disabled=scale===50;$('#zoom-in').disabled=scale===300;
 }
 $('#zoom-out').onclick=()=>zoom(scale-25);$('#zoom-in').onclick=()=>zoom(scale+25);
 $('#file-scale').onclick=()=>zoom(100);
 function status(message){
   stage.innerHTML='<div class="file-status" role="status"></div>';
   stage.firstChild.textContent=message;
 }
 const fail=()=>status('无法预览此文件，请尝试下载原件。');
 function showImage(){
   const image=new Image();
   image.alt=f.name;image.className='photo';
   image.onerror=()=>{if(!signal.aborted&&stage.contains(image))fail()};
   image.src=fileURL(f,'open');
   stage.replaceChildren(image);
 }
 if(files.length>1){
   $('#prev-file').onclick=()=>openFile(files,(index+files.length-1)%files.length);
   $('#next-file').onclick=()=>openFile(files,(index+1)%files.length);
 }
 viewer.onkeydown=ev=>{
   if(!['ArrowLeft','ArrowRight'].includes(ev.key))return;
   ev.preventDefault();
   const direction=ev.key==='ArrowRight'?1:-1;
   if(files.length>1)openFile(files,(index+direction+files.length)%files.length);
 };
 if(img){showImage();return}
 if(!readable(f)){status('请下载原件，使用本机应用打开。');return}
 if(pdf){
   const frame=document.createElement('iframe');
   frame.title=f.name;frame.className='pdf-frame';frame.src=fileURL(f,'open');
   stage.replaceChildren(frame);return;
 }
 fetch(fileURL(f,'preview'),{signal}).then(res=>{if(!res.ok)throw Error();return res.json()}).then(data=>{
   if(signal.aborted)return;
   {
     const body=document.createElement('div');
     body.className='office-text';body.textContent=data.text;
     stage.replaceChildren(body);
   }
 }).catch(()=>{if(!signal.aborted)fail()});
}
