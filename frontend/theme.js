'use strict';
const themeMode=(()=>{
 const storageKey='weiming.appearance';
 const media=matchMedia('(prefers-color-scheme: dark)');
 const modes={auto:'跟随系统',light:'浅色',dark:'深色'};
 let value='auto';
 function read(){
   try{const saved=localStorage.getItem(storageKey);value=Object.hasOwn(modes,saved)?saved:'auto'}catch{}
 }
 function apply(){
   const dark=value==='dark'||(value==='auto'&&media.matches);
   document.documentElement.dataset.theme=dark?'dark':'light';
   const control=document.querySelector('#appearance');
   if(control){
     control.value=value;
     control.title='外观 · '+modes[value];
     control.setAttribute('aria-label','外观模式，当前'+modes[value]);
     for(const item of document.querySelectorAll('#theme-menu button')){
       item.setAttribute('aria-checked',String(item.value===value));
     }
   }
 }
 read();apply();
 media.addEventListener('change',apply);
 addEventListener('storage',e=>{if(e.key===storageKey||e.key===null){read();apply()}});
 return {apply,modes,set(mode){
    if(!Object.hasOwn(modes,mode))return;
    value=mode;apply();
    try{localStorage.setItem(storageKey,mode)}catch{}
 }};
})();
