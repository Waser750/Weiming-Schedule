// Optional local regression. Only launches fresh loopback services and a disposable browser.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');
const work = fs.mkdtempSync(path.join(root, 'runtime-ui-'));
const processes = [];
for (const f of ['app.py', 'backend', 'frontend', 'examples']) {
  fs.cpSync(path.join(root, f), path.join(work, f), {recursive:true});
}
const start = demo => new Promise((ok, fail) => {
  const s = spawn(process.env.PYTHON || 'python', ['-B', '-X', 'utf8', 'app.py', '--port', '0', ...(demo?['--demo']:[])],
    {cwd:work, windowsHide:true, stdio:['ignore','pipe','inherit']});
  processes.push(s);
  s.on('error', fail);
  s.once('exit', n=>fail(Error('service exited '+n)));
  s.stdout.on('data', d=>{
    const url=d.toString().match(/http:\/\/127\.0\.0\.1:\d+\//);
    if(url)ok(url[0]);
  });
});
(async()=>{
  let browser;
  try {
    const errors=[];
    browser = await chromium.launch({headless:true,executablePath:process.env.CHROME_BIN||undefined});
    const page=await browser.newPage({viewport:{width:1440,height:960},colorScheme:'light'});
    page.on('pageerror',e=>errors.push(String(e)));
    page.on('response',r=>{if(r.status()>=400)errors.push(r.url()+' '+r.status())});
    page.setDefaultTimeout(5500);
    const click=s=>page.locator(s).first().click();
    const expect=async s=>page.locator(s).first().waitFor();
    const shot=async name=>{
      if (process.argv.includes('--screenshots')) {
        await page.screenshot({path:path.join(root,'docs',name+'.png'),animations:'disabled'});
      }
    };
    const cache=path.join(work,'runtime','wechat-sync');
    fs.mkdirSync(cache,{recursive:true});
    const config=path.join(work,'runtime','wechat-settings.json');
    const ext=path.join(work,'runtime','external');
    fs.mkdirSync(ext,{recursive:true});
    const ecfg=path.join(work,'runtime','external-settings.json');
    fs.writeFileSync(ecfg,JSON.stringify({enabled:true,sources:['studio']}));
    fs.writeFileSync(path.join(ext,'status.json'),JSON.stringify({
      at:'2032-03-15T12:00:00',sources:{studio:{ready:2,pending:1,warnings:0}},partial:true
    }));
    const url='https://mp.weixin.qq.com/s/sample_annual_notice';
    fs.writeFileSync(config,JSON.stringify({enabled:true}));
    fs.writeFileSync(path.join(cache,'library.json'),JSON.stringify({
      items:[{url,account:'模拟画室',title:'春季展览',published:'2032-03-15'}],
      accounts:[{name:'模拟画室',status:'待补篇目',gaps:1}],partial:true
    }));
    await page.goto(await start(true));
    await expect('.hero');
    assert.equal(await page.locator('.hero h1').innerText(),'今天有 3 项安排');
    await shot('overview');
    await click('.item');
    await click('[data-act="view-file"]');
    await expect('#viewer .office-text');
    assert.ok((await page.locator('.office-text').innerText()).includes('生态观察'));
    await click('#file-close');
    await click('[data-act="close"]');
    await click('#appearance');
    await click('button[value="dark"]');
    await expect('html[data-theme=dark]');
    await click('[data-value="cal"]');
    await expect('.cal.big');
    await shot('calendar');
    await click('[data-value="home"]');
    await page.setViewportSize({width:390,height:844});
    await expect('.hero');
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await shot('mobile');
    await page.setViewportSize({width:1280,height:820});
    await click('[data-value="articles"]');
    await expect('.mp-page');
    await page.waitForFunction(()=>!document.querySelector('.mp-info')?.textContent.includes('读取中'));
    assert.equal(await page.locator('.mp-page a[href="'+url+'"]').count(),0);
    await click('[data-value="feeds"]');
    assert.equal(await page.getByText('外部消息同步').count(),0);
    await page.goto(await start(false));
    await expect('.welcome');
    await click('.welcome [data-act="create"]');
    await page.fill('input[name=title]', '临时书单');
    await click('#panel button[type="submit"]');
    await expect('#panel h2');
    await click('[data-act=close]');
    await click('[data-value="feeds"]');
    await expect('text=2 条待分块 · 1 条待补');
    fs.writeFileSync(ecfg,JSON.stringify({enabled:false}));
    await click('[data-act=refresh]');
    await page.getByText('外部消息同步').waitFor({state:'detached'});
    console.log('PASS external sync summary, refresh and demo isolation');
    const file=page.waitForEvent('filechooser');
    await click('[data-act=pick-feed]');
    await (await file).setFiles({name:'demo.json',mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify([{id:"mock",source:"mail",title:"春日赏花",due:"2099-05-05"}]))});
    await click('[data-act=import-now]');
    await expect('text=2 条待处理 · 0 条历史');
    const download=page.waitForEvent('download');
    await click('[data-act=export-ics]');
    const content=fs.readFileSync(await (await download).path(),'utf8');
    assert.ok(content.includes('SUMMARY:春日赏花') && content.includes('DTSTART;VALUE=DATE:20990505'));
    await click('[data-value="articles"]');
    await expect('.mp-page a[href="'+url+'"]');
    await click('.mp-page [data-value="模拟画室"]');
    await expect('text=有 1 篇待补');
    fs.writeFileSync(config,JSON.stringify({enabled:false}));
    await click('[data-act="reload-posts"]');
    await expect('.mp-page .empty');
    assert.equal(await page.locator('.mp-page a').count(),0);
    console.log('PASS article links, gap report, demo isolation and disable');
    assert.deepEqual(errors,[]);
    console.log('PASS demo, attachments, theme, calendar, mobile, personal mode, JSON import, calendar export');
  } finally {
    if(browser)await browser.close();
    await Promise.all(processes.filter(s=>s.exitCode===null).map(s=>new Promise(resolve=>{
      s.once('exit',resolve);s.kill();
    })));
    if(path.dirname(work)===root && path.basename(work).startsWith('runtime-ui-')){
      fs.rmSync(work,{recursive:true,force:true,maxRetries:3});
    }
  }
})().catch(e=>{console.error(e);process.exitCode=1});
