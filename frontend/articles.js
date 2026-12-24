'use strict';
let library=null,libraryState='',libraryRequest=0;
function validPost(a){
 try{
   const u=new URL(a.url);
   return u.origin==='https://mp.weixin.qq.com'&&!u.username&&!u.password&&
      (/^\/s\/[\w-]+$/.test(u.pathname)||(u.pathname==='/s'&&u.searchParams.has('mid')&&u.searchParams.has('sn')));
 }catch{return false}
}
function postLink(a,compact=false){
 if(!validPost(a))return '';
 const sub=[a.account,a.date].filter(Boolean).map(esc).join('　·　');
 return '<a class="mp-link'+(compact?' compact':'')+'" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer" href="'+esc(a.url)+'">'+
   '<span class="mp-icon">'+i('NotebookTabs',19)+'</span><span class="mp-caption"><strong>'+esc(a.title||'微信推文')+'</strong>'+
   (sub?'<small>'+sub+'</small>':'')+'</span><span class="mp-open"><span>查看原文</span>'+i('ExternalLink',15)+'</span></a>';
}
function postSection(e){
 const links=(e.articles||[]).filter(validPost);
 return !links.length?'':'<section class="mp-section"><div class="file-heading">'+i('NotebookTabs',17)+'推文原文 <small>'+links.length+' 篇</small></div>'+links.map(a=>postLink(a,true)).join('')+'</section>';
}
async function loadArticles(){
 const id=++libraryRequest;
 libraryState='读取中…';
 if(view==='articles')content();
 try{
   const response=await fetch('/api/articles',{cache:'no-store'});
   if(!response.ok)throw Error();
   const next=await response.json();
   if(id!==libraryRequest)return;
   if(!Array.isArray(next.items)||!Array.isArray(next.accounts))throw Error();
   library=next;libraryState='';
 }catch{if(id===libraryRequest)libraryState='未能更新推文列表，请稍后刷新。'}
 if(view==='articles')content();
}
function articlePage(){
 const accounts=library?.accounts||[];
 const selectedAccount=accounts.find(x=>x.name===filter);
 const posts=(library?.items||[]).filter(a=>validPost(a)&&(!filter||a.account===filter)&&
   (!q||[a.account,a.title,a.date].join(' ').toLowerCase().includes(q.toLowerCase())));
 const buttons=['',...accounts.map(a=>a.name)].map(v=>btn('filter',esc(v||'全部'),v,v===filter?'chosen':'')).join('');
 const info=selectedAccount?[selectedAccount.at,selectedAccount.status,selectedAccount.gaps?'有 '+selectedAccount.gaps+' 篇待补':''].filter(Boolean).join(' · '):'按日期排列，点击推文在新标签页打开微信原文。';
 return '<section class="box agenda mp-page"><div class="line heading"><h2>公众号推文</h2><small>'+posts.length+'</small><div class="spacer"></div>'+
 btn('reload-posts',i('RefreshCw',16)+'刷新','','text')+'</div><div class="filters">'+buttons+'</div><p class="mp-info">'+esc(libraryState||((library?.partial?'本轮有缺口，请查看同步报告。 ':'')+info))+'</p>'+
 (posts.length?posts.map(a=>postLink(a)).join(''):libraryState?'':'<div class="empty">'+i('NotebookTabs',26)+(q?'未找到匹配的推文':'暂无已收录的推文')+'</div>')+'</section>';
}
