// Optional browser test. Run from the repository root with existing Playwright and Chrome.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {createHash} = require('node:crypto');
const server = spawn(process.env.PYTHON || 'python', ['tests/workbench_server.py'], {
  stdio:['ignore','pipe','inherit'], windowsHide:true
});
let browser;
async function run() {
  const port = await Promise.race([once(server.stdout,'data').then(([b]) => Number(b.toString())),
    once(server,'exit').then(() => {throw Error('fixture stopped');})]);
  const origin = 'http://127.0.0.1:' + port;
  browser = await chromium.launch({channel:'chrome',headless:true});
  const page = await browser.newPage({viewport:{width:1360,height:850},hasTouch:true});
  page.setDefaultTimeout(15000);
  const errors = [], posts = [], analyses=[];
  page.on('pageerror', e => { console.error(e); errors.push(e.message); });
  page.on('request', r => {
    if (r.url().endsWith('/analyze')) {
      const body=r.postDataJSON();
      assert(['analyze','follow_up'].includes(body.task));
      assert.equal(body.labels.length,1);
      analyses.push(body);
      return;
    }
    if (r.method() === 'POST') posts.push(new Request(r.url(),{method:'POST',
      headers:r.headers(),body:r.postDataBuffer()}).formData());
  });
  await page.route('**/*', route => route.request().url().startsWith(origin + '/') ?
    route.continue() : route.abort());
  page.on('response',r=>{ if(r.url().endsWith('/analyze') && !r.ok()) console.log('Agent status',r.status()); });
  await page.goto(origin);
  async function settled() {
    await page.waitForFunction(()=>document.querySelector('#result').dataset.busy==='false');
    const error=await page.locator('#status.error').textContent({timeout:100}).catch(()=>'');
    if(error) throw Error(error);
  }
  async function send() { await click('#confirm'); await settled(); }
  const loc = s => page.locator(s);
  const click = s => loc(s).click();
  const btn = name => page.getByRole('button',{name,exact:true}).first().click();
  const wait = text => page.getByText(text,{exact:false}).first().waitFor();
  const status = () => loc('#status').textContent();
  const layout = async () => assert(await page.evaluate(() =>
    document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('dialog[open]')]
      .every(d => d.scrollWidth <= d.clientWidth && d.getBoundingClientRect().bottom <= innerHeight)));
  const file = async color => ({
    name:'fixture.png',mimeType:'image/png',
    buffer:Buffer.from(await page.evaluate(([color,natural]) => {
      const c = document.createElement('canvas');
      c.width = 1200; c.height = 600;
      const ctx = c.getContext('2d');
      ctx.fillStyle = color; ctx.fillRect(0,0,1200,600);
      if (color==='#e4f1e9') {
        ctx.fillStyle='#fff'; ctx.fillRect(240,80,720,440);
        ctx.fillStyle='#185e42'; ctx.font='bold 46px sans-serif'; ctx.fillText('LabelGuard',360,235);
        ctx.font='32px sans-serif'; ctx.fillText(natural?'离线合成样品':'离线裁剪测试图',360,303);
        for(let i=0;i<72;i++) ctx.fillRect(360+i*6,345,i%4+1,66);
      }
      return c.toDataURL().split(',')[1];
    },[color,!!process.env.NATURAL_CAPTURE]),'base64')
  });
  const [a,b,c] = await Promise.all(['green','#e4f1e9','red'].map(file));
  const shot = async name => {
    if (process.env.WORKBENCH_PREVIEW) await page.screenshot({animations:'disabled',path:process.env.WORKBENCH_PREVIEW+'/'+name+'.png'});
  };
  const route = () => page.evaluate(async () => (await import('/static/state.js')).state.task.route);
  async function singleProduct() {
    assert.equal(await loc('.comparison').count(),0);
    await click('#add');
    assert.doesNotMatch(await loc('body').innerText(),/商品\s*B|添加对比商品|同类商品比较|双品比较/);
    for (const name of ['上传图片','拍照'])
      assert.equal(await page.getByRole('button',{name,exact:true}).count(),1);
    await click('#add');
  }
  const choose = async (files,confirm=true) => {
    await click('#add');
    const picker=page.waitForEvent('filechooser');
    await page.getByRole('button',{name:'上传图片',exact:true}).click();
    await picker;
    await loc('#files').setInputFiles(files);
    await page.waitForFunction(() => !document.querySelector('#status').textContent.includes('正在检查'));
    if (confirm && await loc('.picker').count()) await btn('确认选图');
  };
  await wait('使用此示例');
  const cards=loc('#examples .sample');
  const prompts=['我正在减肥，这款食品热量高吗？可以吃多少？','我对乳制品过敏，这款食品能吃吗？请结合配料表和致敏声明判断。'];
  for (const width of [1360,390]) {
    await page.setViewportSize({width,height:width===1360?768:850});
    assert.equal(await cards.count(),2);
    const boxes=[];
    for (const [i,title] of ['减脂热量分析','过敏原风险筛查'].entries()) {
      const entry=cards.nth(i);
      assert.equal(await entry.locator('h3').innerText(),title);
      assert.equal(await entry.locator('img').evaluate(async img=>{
        await img.decode();
        return img.naturalWidth;
      }),[1080,2048][i]);
      boxes.push(await entry.boundingBox());
    }
    assert(width===390 ? boxes[1].y>=boxes[0].y+boxes[0].height : boxes[0].y===boxes[1].y);
    await layout();
    if (width===1360) assert(boxes.every(box=>box.y+box.height<=768));
    await shot('examples-'+width);
    for (const [i,prompt] of prompts.entries()) {
      await cards.nth(i).getByRole('button',{name:'使用此示例'}).click();
      await loc('#pending img').waitFor();
      assert.equal(await loc('#pending img').evaluate(async img=>{
        await img.decode();
        return img.naturalWidth;
      }),[1080,2048][i]);
      assert.equal(await loc('#question').inputValue(),prompt);
      await loc('#question').fill(prompt+'请简述。');
      assert.equal(await loc('#question').inputValue(),prompt+'请简述。');
      assert.equal(posts.length+analyses.length,0);
      await btn('移除');
      await loc('#question').fill('');
    }
  }
  await page.setViewportSize({width:1360,height:850});
  console.log('PASS two real examples, layout, editable drafts and no auto-send');
  if (process.env.EXAMPLE_SCENARIOS) {
    for (const [i,prompt] of prompts.entries()) {
      await cards.nth(i).locator('button').click();
      await loc('#pending img').waitFor();
      await send();
      const image=(await posts[i]).get('images');
      const hash=createHash('sha256').update(Buffer.from(await image.arrayBuffer())).digest('hex');
      assert.equal(analyses[i].labels[0].sources[0].sha256,hash);
      assert.equal(analyses[i].question,prompt);
      assert.equal(analyses[i].task,'follow_up');
      await page.reload();
      await wait('使用此示例');
    }
    assert.deepEqual(errors,[]);
    console.log('PASS offline parse and follow_up for both examples');
    return;
  }
  if (process.env.PASTE_SCENARIOS) {
    const input=loc('#question');
    await wait('支持复制图片后按Ctrl+V粘贴上传');
    await input.fill('保留问题');
    const paste=async (types,filesOnly=false)=>{
      const cancelled=await input.evaluate(async (target,{types,filesOnly})=>{
        const data=new DataTransfer();
        data.setData('text/plain','普通文本');
        const canvas=document.createElement('canvas');
        canvas.width=420; canvas.height=300;
        for (const type of types) {
          const blob=type==='large' ? new Blob([new Uint8Array(25*1024*1024+1)]) :
            await new Promise(resolve=>canvas.toBlob(resolve,type));
          data.items.add(new File([blob],'paste',{type:type==='large'?'image/png':type}));
        }
        const event=new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true});
        if (filesOnly) Object.defineProperty(event,'clipboardData',{value:{files:data.files}});
        return !target.dispatchEvent(event);
      },{types,filesOnly});
      await page.waitForFunction(()=>!document.querySelector('#question').readOnly);
      return cancelled;
    };
    assert.equal(await paste([]),false);
    assert.equal(await paste(['application/pdf']),false);
    assert.equal(await status(),'');
    for (const [types,reason] of [[['image/gif'],/JPEG/],[['large'],/25 MiB/],
                                  [Array(4).fill('image/png'),/3 张/]]) {
      assert(await paste(types));
      assert.match(await status(),reason);
      assert.equal(await loc('#pending img').count(),0);
    }
    assert(await paste(['image/png']));
    assert(await paste(['image/png']));
    assert.match(await status(),/跳过重复/);
    assert.equal(await loc('#pending img').count(),1);
    assert(await paste(['image/jpeg'],true));
    assert.equal(await loc('#pending img').count(),2);
    assert.equal(await input.inputValue(),'保留问题');
    const hashes=()=>page.evaluate(async()=> (await import('/static/state.js')).current().pending.map(i=>i.hash));
    const originals=await hashes();
    await btn('裁剪');
    await btn('选择整图');
    await loc('.handle.e').press('Shift+ArrowLeft');
    await btn('确认选区');
    await btn('应用裁剪');
    await wait('恢复原图');
    assert.notDeepEqual(await hashes(),originals);
    await btn('恢复原图');
    assert.deepEqual(await hashes(),originals);
    assert.equal(posts.length,0);
    const endpoint='**/api/v1/labels/parse';
    for (const message of ['短时间内请求次数已达上限，请稍后重试。','当前同时处理的请求已达上限，请稍后重试。',
        '本服务的模型请求额度已用完，请联系服务管理员。','模型供应商暂时限制了请求，请稍后重试。',
        '服务的访问来源记录已满，请稍后重试。','PRIVATE_BODY']) {
      await page.route(endpoint,r=>r.fulfill({status:429,json:{code:'rate_limited',message},
        headers:{'x-private':'PRIVATE_HEADER'}}),{times:1});
      await click('#confirm');
      await wait('请求失败');
      const safe=message==='PRIVATE_BODY'?'无法确认具体原因':message;
      assert((await status()).includes(safe));
      const run=await page.evaluate(async()=> (await import('/static/state.js')).state.task.traces.at(-1));
      assert.equal(run.task,'parse');
      assert.deepEqual(run.trace,[]);
      assert(run.failure.includes('HTTP 429') && run.failure.includes(safe));
      assert.doesNotMatch(JSON.stringify(run),/PRIVATE/);
    }
    await send();
    const images=(await posts.at(-1)).getAll('images');
    assert.deepEqual(images.map(i=>i.type),['image/png','image/jpeg']);
    assert.deepEqual(await Promise.all(images.map(async i=>createHash('sha256').update(Buffer.from(await i.arrayBuffer())).digest('hex'))),originals);
    assert.deepEqual(analyses.at(-1).labels[0].sources.map(s=>s.sha256),originals);
    await page.reload();
    await wait('使用此示例');
    await page.setViewportSize({width:390,height:844});
    await choose(a);
    assert.equal(await loc('#pending img').count(),1);
    await layout();
    await btn('移除');
    assert.equal(await loc('#pending img').count(),0);
    assert.deepEqual(errors,[]);
    console.log('PASS clipboard validation, dedup, crop/restore, upload hashes, mobile picker and parse 429 trace');
    return;
  }
  if (process.env.PARTIAL_LABEL) {
    const q=loc('#question'),question='我想减肥，这个热量高吗，能吃吗？';
    await choose(b);
    await q.fill(question);
    await send();
    const task=()=>page.evaluate(async()=>{
      const {state}=await import('/static/state.js');
      return state.task.traces.map(r=>[r.task,...r.trace.map(e=>e.name)]);
    });
    assert.equal(analyses[0].task,'follow_up');
    assert.equal(analyses[0].labels[0].name,null);
    assert.equal(analyses[0].question,question);
    assert.match(await loc('.lead').last().innerText(),/1680/);
    assert((await task())[0].includes('incomplete_label'));
    assert((await task())[1].includes('verify'));
    assert.equal(await loc('.answer .warning').count(),0);
    assert.match(await loc('.lead').last().innerText(),/这款食品/);
    assert.doesNotMatch(await loc('#result').innerText(),/部分结果|Product name/);
    await page.reload();
    await wait('使用此示例');
    await choose(b);
    await q.fill(question);
    await page.route('**/api/v1/analyze',r=>r.fulfill({status:429,body:'hidden-provider-data'}),{times:1});
    await click('#confirm');
    await wait('重试分析');
    const failure=loc('.analysisFailure');
    assert.match(await failure.innerText(),/HTTP 429.*无法确认具体原因/);
    assert.doesNotMatch(await failure.innerText(),/过于频繁|额度已用完|模型供应商/);
    assert.doesNotMatch(await loc('#result').innerText(),/Product name|hidden-provider-data/);
    assert.deepEqual((await task())[1],['follow_up']);
    await q.fill('继续');
    assert.match(await failure.innerText(),/HTTP 429/);
    await q.fill('');
    await btn('查看与纠正标签');
    assert.doesNotMatch(await loc('dialog[open]').innerText(),/Product name/);
    assert.match(await loc('dialog[open]').innerText(),/商品名称.*缺失/);
    await click('#close');
    await page.setViewportSize({width:390,height:844});
    const url='**/api/v1/analyze';
    for (const [fault,reason] of [
      [429,/额度已用完/],[422,/HTTP 422/],[503,/HTTP 503/],[504,/HTTP 504.*超时/],
      ['json',/响应解析/],['network',/网络连接/],['binding',/响应校验/]
    ]) {
      await page.route(url,async route=>{
        if (fault==='network') return route.abort();
        if (fault==='json') return route.fulfill({status:200,body:'not-json'});
        if (fault==='binding') {
          const response=await route.fetch(),json=await response.json();
          json.label_versions[0].revision++;
          return route.fulfill({response,json});
        }
        return route.fulfill({status:fault,json:{code:'rate_limited',message:fault===429?
          '本服务的模型请求额度已用完，请联系服务管理员。':'hidden-provider-data'}});
      },{times:1});
      await btn('重试分析');
      await wait('重试分析');
      assert.match(await failure.innerText(),reason);
      assert.doesNotMatch(await failure.innerText(),/hidden-provider-data/);
      await layout();
    }
    await btn('重试分析');
    await settled();
    assert.equal(await failure.count(),0);
    assert.equal(posts.length,2);
    assert.equal(analyses.length,10);
    assert.equal(new Set(analyses.map(a=>a.request_id)).size,analyses.length);
    for (const req of analyses.slice(1)) {
      assert.deepEqual(req.labels,analyses[1].labels);
      assert.equal(req.question,question);
    }
    assert.equal(await loc('.userMessage').count(),1);
    assert.match(await loc('.lead').last().innerText(),/1680/);
    const invalid=await page.evaluate(async()=>{
      const {analyze}=await import('/static/api.js');
      try {await analyze({},new AbortController());} catch(e) {return [e.stage,e.message];}
    });
    assert.equal(invalid[0],'请求校验');
    assert.match(invalid[1],/请求未发送/);
    assert.equal(analyses.length,10);
    await click('#drawer');
    await click('#settings');
    await btn('调试与评测');
    assert.match(await loc('.log').textContent(),/客户端记录 · HTTP 429/);
    assert.doesNotMatch(await loc('.log').textContent(),/hidden-provider-data/);
    assert.deepEqual(errors,[]);
    console.log('PASS partial handoff, name fallback, localized issues, HTTP/network/response errors, reuse, trace');
    return;
  }
  assert.equal(await cards.count(),2);
  if (!process.env.NATURAL_CAPTURE && !process.env.AGENT_SCENARIOS) {
  await shot('desktop');
  await click('#fold');
  assert.equal((await loc('#sidebar').boundingBox()).width,64);
  await shot('collapsed');
  await click('#fold');
  await click('#add');
  await shot('attachments');
  await page.keyboard.press('Escape');
  await page.setViewportSize({width:390,height:844});
  await page.mouse.click(3,100);
  await shot('phone');
  await click('#drawer');
  await click('#settings');
  await wait('隐私说明');
  await click('#close');
  await page.setViewportSize({width:1360,height:850});
  await layout();
  }
  const q=loc('#question');
  if (process.env.NATURAL_CAPTURE) {
    const capture=async name=>{
      for (const [width,height,suffix] of [[1280,890,''],[390,930,'-mobile']]) {
        await page.setViewportSize({width,height});
        await layout();
        await page.evaluate(()=>document.querySelector('#result').scrollTop=1e6);
        await page.mouse.move(1,1);
        await page.waitForTimeout(150);
        assert(await loc('#result').evaluate(r=>r.scrollWidth<=r.clientWidth));
        await shot('natural-'+name+suffix);
      }
    };
    await choose(b);
    await send();
    assert(await loc('.foodCard .nutrition').first().isVisible());
    await q.fill('我想减肥，这个热量高吗，能吃吗？');
    await send();
    const answer=loc('.answer').last(),lead=answer.locator('.lead');
    assert.match(await lead.innerText(),/82%/);
    assert.match(await lead.innerText(),/全天/);
    assert.equal(await lead.locator('strong').count(),4);
    assert.equal(await answer.locator('.foodCard').count(),0);
    assert.equal(await loc('.notice:visible').count(),1);
    await capture('weight');
    await q.fill('这个热量多少？');
    await send();
    assert.match(await lead.innerText(),/415/);
    assert.doesNotMatch(await lead.innerText(),/NRV|供能|参考值/);
    await capture('simple');
    await q.fill('请详细分析');
    await send();
    assert(await answer.locator('.foodCard .nutrition').isVisible());
    assert.equal(posts.length,1);
    await page.reload();
    await wait('使用此示例');
    await choose(b);
    await q.fill('谷氨酸钠有什么作用？');
    await send();
    assert.match(await lead.innerText(),/提鲜/);
    assert.equal(await answer.locator('.foodCard:visible,.evidence:visible').count(),0);
    assert(await answer.getByText('查看与纠正标签',{exact:true}).last().isVisible());
    await capture('ingredient');
    await answer.getByText('判断依据',{exact:true}).click();
    assert(await answer.locator('.evidence').first().isVisible());
    await answer.getByText('查看完整分析',{exact:true}).click();
    assert(await answer.locator('.foodCard').isVisible());
    await page.evaluate(async()=>{
      const {conversation}=await import('/static/reports.js');
      const {state}=await import('/static/state.js');
      const t=structuredClone(state.task);
      const c=t.messages.at(-1).result.claims[0];
      c.text='**测试**\\n<img src=x onerror=alert(1)>';
      const lead=conversation(t,{}).at(-1).querySelector('.lead');
      if (lead.querySelector('img') || !lead.textContent.includes('<img') ||
          !lead.querySelector('strong')) throw Error('unsafe formatting');
    });
    await answer.getByText('复用标签发起完整分析',{exact:true}).click();
    await settled();
    assert.equal(posts.length,2);
    assert.equal(analyses.at(-1).task,'analyze');
    assert(await answer.locator('.metric').count()>0);
    await singleProduct();
    await page.evaluate(async()=>{
      const {state}=await import('/static/state.js');
      state.task.traces.at(-1).trace.push({kind:'verify',name:'verify',duration_ms:0,
        origin:'program',status:'error',detail:'unsupported_statement,DO_NOT_DISPLAY;2=unsupported_statement'});
      const {diagnostics}=await import('/static/trace.js');
      await diagnostics();
    });
    const log=await loc('.log').textContent();
    assert.match(log,/第 2 条 · unsupported_statement/);
    assert(!log.includes('DO_NOT_DISPLAY') && log.includes('来源 · 程序'));
    assert.deepEqual(errors,[]);
    console.log('PASS natural desktop/mobile, standalone, explicit detail, collapsed Q&A, reuse, safe text, trace');
    return;
  }
  if (process.env.DAY4_CAPTURE) {
    await page.setViewportSize({width:1360,height:1280});
    await choose(b);
    await page.route('**/api/v1/labels/parse',async route=>{
      await new Promise(resolve=>setTimeout(resolve,1400));
      await route.continue();
    },{times:1});
    await page.route('**/api/v1/analyze',async route=>{
      await new Promise(resolve=>setTimeout(resolve,1400));
      await route.continue();
    },{times:1});
    await click('#confirm');
    await wait('正在识别食品标签');
    await wait('正在分析配料与营养信息');
    await settled();
    await loc('.ingredients summary').filter({hasText:'谷氨酸钠'}).first().click();
    await shot('analysis');
    await page.setViewportSize({width:1280,height:820});
    await q.fill('我想减肥，这个热量高吗，能吃吗？');
    await page.route('**/api/v1/analyze',async route=>{
      await new Promise(resolve=>setTimeout(resolve,2600));
      await route.continue();
    },{times:1});
    await click('#confirm');
    await wait('正在结合标签信息思考');
    await page.waitForFunction(()=>document.querySelector('.waitRow span+span')?.textContent==='1 秒');
    await shot('waiting');
    await page.emulateMedia({reducedMotion:'reduce'});
    assert.equal(await loc('.waiting .brand__mark').evaluate(e=>getComputedStyle(e).animationName),'none');
    await page.emulateMedia({reducedMotion:'no-preference'});
    await settled();
    assert.match(await loc('.lead').last().innerText(),/判断热量高低需要同类食品作参照/);
    await loc('.answer').last().getByText('判断依据',{exact:true}).click();
    assert.match(await loc('.lead').last().innerText(),/约2009/);
    await shot('energy');
    await page.setViewportSize({width:390,height:844});
    await layout();
    await shot('mobile');
    await page.setViewportSize({width:1360,height:1120});
    await click('#audience');
    await btn('家庭分析');
    await loc('[name=member]').first().check();
    await loc('[name=member]').nth(1).check();
    await btn('确认成员');
    await settled();
    await loc('.screening summary').first().click();
    await shot('family');
    await click('#quick');
    await settled();
    await singleProduct();
    await page.reload();
    await wait('使用此示例');
    await choose(b);
    await q.fill('谷氨酸钠是什么，有什么作用？');
    await send();
    assert.match(await loc('.lead').last().innerText(),/增味/);
    await shot('attached');
    await page.setViewportSize({width:390,height:844});
    await layout();
    await shot('attached-mobile');
    await page.evaluate(async()=>{
      const {state}=await import('/static/state.js');
      state.task.traces.at(-1).trace.push({kind:'verify',name:'verify',duration_ms:0,
        origin:'program',status:'error',detail:'unsupported_statement,DO_NOT_DISPLAY'});
      const {diagnostics}=await import('/static/trace.js');
      await diagnostics();
    });
    const log=await loc('.log').textContent();
    assert.match(log,/unsupported_statement/);
    assert(!log.includes('DO_NOT_DISPLAY') && log.includes('来源 · 程序'));
    assert.deepEqual(errors,[]);
    console.log('PASS isolated capture, parse/analysis/follow-up timers, explanations, family and single product');
    return;
  }
  if (process.env.AGENT_SCENARIOS==='1')
    return require('./agent_browser.cjs')({page,btn,loc,wait,click,layout,choose,shot,send,settled,
      posts,analyses,q,b,errors});
  if (!process.env.JPEG_SCENARIOS) {
  await q.fill('测试');
  await q.dispatchEvent('compositionstart');
  await q.press('Enter');
  assert.equal(await status(),'');
  await q.dispatchEvent('compositionend');
  await q.press('Shift+Enter');
  assert((await q.inputValue()).includes('\n'));
  await q.fill('测'.repeat(801));
  assert.equal((await q.inputValue()).length,800);
  await q.press('Enter');
  await wait('请先点＋');
  await q.fill('');
  await choose({...a,buffer:Buffer.alloc(25*1024*1024+1)});
  assert.match(await status(), /25 MiB/);
  await choose([a,b,c,a]);
  assert.match(await status(), /3 张/);
  await choose([a,b]);
  await btn('移除');
  await btn('裁剪');
  await btn('取消裁剪');
  async function drag() {
    await btn('裁剪');
    const box = await loc('.stage img').boundingBox();
    await page.mouse.move(box.x+box.width*.25,box.y+box.height*.25);
    await page.mouse.down();
    await page.mouse.move(box.x+box.width*.75,box.y+box.height*.75);
    await page.mouse.up();
    await btn('确认选区');
    const east=loc('.handle.e');
    await page.mouse.click(box.x+5,box.y+5);
    assert(await page.getByText('应用裁剪').isEnabled());
    for (const target of [east,loc('.handle.move')]) {
      const before=await loc('.handle.move').boundingBox();
      const r=await target.boundingBox();
      const x=r.x+r.width/2,y=r.y+r.height/2;
      await page.mouse.move(x,y);
      await page.mouse.down();
      await page.mouse.move(x+16,y,{steps:3});
      const after=await loc('.handle.move').boundingBox();
      assert(target===east?after.width>before.width:after.x>before.x);
      await page.mouse.move(x,y,{steps:3});
      await page.mouse.up();
      assert(await page.getByText('应用裁剪').isDisabled());
      await btn('确认选区');
    }
    await east.press('Shift+ArrowLeft');
    assert(await page.getByText('应用裁剪').isDisabled());
    await east.press('Shift+ArrowRight');
    await loc('.handle.move').press('ArrowRight');
    await loc('.handle.move').press('ArrowLeft');
    await btn('确认选区');
    await shot('crop');
    await btn('应用裁剪');
    await wait('恢复原图');
  }
  await drag();
  await btn('恢复原图');
  await drag();
  assert.equal(posts.length,0);
  await send();
  await loc('.answer').last().waitFor();
  assert.equal((await route()).task,'analyze');
  assert.equal((await route()).question,null);
  assert.equal(analyses.length,1);
  assert.equal(analyses[0].task,'analyze');
  assert.equal(await loc('.track').count(),4);
  await page.setViewportSize({width:1410,height:1200});
  await page.mouse.move(2,2);
  await shot('g-desktop');
  await page.route('**/api/v1/analyze',async r=>{
    await new Promise(resolve=>setTimeout(resolve,2300));
    await r.continue().catch(()=>{});
  },{times:1});
  await loc('#question').fill('我想减肥，这个热量高吗，能吃吗？');
  await click('#confirm');
  await wait('正在结合标签信息思考');
  await page.waitForFunction(()=>document.querySelector('.waitRow span+span')?.textContent==='1 秒');
  await shot('waiting');
  await btn('停止等待');
  assert.match(await status(),/仍可能处理和计费/);
  assert.equal(await loc('.waiting').count(),0);
  await btn('重试分析');
  await settled();
  await wait('热量高低');
  await shot('energy');
  assert.match(await loc('.answer').last().textContent(),/执行摘要/);
  await page.setViewportSize({width:390,height:844});
  await layout();
  await shot('g-phone');
  await page.setViewportSize({width:1360,height:850});
  const initial = await posts[0];
  assert.equal(initial.get('previous_label'),'');
  assert.equal(initial.getAll('images').length,1);
  const bytes = Buffer.from(await initial.get('images').arrayBuffer());
  assert(Math.abs(bytes.readUInt32BE(16)-600)<=2 && Math.abs(bytes.readUInt32BE(20)-300)<=2);
  const sha = createHash('sha256').update(bytes).digest('hex');
  assert.equal(await loc('#sessions img').count(),0);
  assert((await loc('#result img').boundingBox()).height <= 240);
  await click('#result img');
  await btn('原始尺寸');
  await layout();
  await btn('适应窗口');
  await click('#close');
  await btn('查看与纠正标签');
  await layout();
  await btn('纠正');
  await loc('[name=name]').fill('核对字段');
  await btn('保存纠正');
  await settled();
  assert.match(await loc('#heading').textContent(),/修订 2/);
  await btn('补充营养成分');
  await loc('[name=name]').fill('补充项');
  await loc('[name=text]').fill('手工录入');
  await loc('[name=nutrient]').selectOption('other');
  await btn('保存纠正');
  await settled();
  assert.match(await loc('#heading').textContent(),/修订 3/);
  await click('#close');
  await singleProduct();
  assert.equal(posts.length,1);
  await click('#audience');
  await btn('家庭分析');
  await loc('[name=member]').first().check();
  await loc('[name=member]').nth(1).check();
  await btn('确认成员');
  await settled();
  assert.equal(analyses.at(-1).mode,'family');
  assert.equal(analyses.at(-1).task,'analyze');
  assert.equal(analyses.at(-1).profiles.length,2);
  await singleProduct();
  assert.equal(posts.length,1);
  assert(!JSON.stringify(analyses.at(-1)).includes('nickname'));
  await click('#quick');
  await settled();
  assert.equal((await route()).question,null);
  assert.equal(analyses.at(-1).labels[0].revision,3);
  await choose([a,b,b]);
  await send();
  await loc('.foodCard .warning').filter({hasText:'存在冲突'}).first().waitFor();
  const supplement = await posts[1];
  assert.equal(supplement.get('product_id'),initial.get('product_id'));
  assert.equal(supplement.getAll('images').length,2);
  assert.deepEqual(Buffer.from(await supplement.get('images').arrayBuffer()),a.buffer);
  const prior = JSON.parse(supplement.get('previous_label'));
  assert.equal(prior.sources[0].sha256,sha);
  assert.equal(prior.revision,3);
  assert.equal(prior.fields[0].origin,'user_edit');
  assert.equal(prior.fields[0].original_text,'合成配料甲');
  assert.equal(prior.fields[0].observation.source_ids[0],prior.sources[0].source_id);
  assert.equal(prior.fields.at(-1).observation.amount,null);
  assert.deepEqual(prior.fields.at(-1).observation.source_ids,[]);
  await choose(a);
  await click('#confirm');
  await wait('已跳过重复图片');
  assert.equal(posts.length,2);
  await singleProduct();
  await choose(await Promise.all(['black','orange','pink'].map(file)));
  await send();
  await choose(c);
  await wait('每款商品最多');
  await btn('取消');
  await page.setViewportSize({width:375,height:740});
  await layout();
  await singleProduct();
  await btn('查看与纠正标签');
  await layout();
  await loc('#content article').last().scrollIntoViewIfNeeded();
  await click('#close');
  assert.equal(await page.evaluate(() => window.unsafe),undefined);
  console.log('PASS desktop/mobile, crop, upload, edits, single product, duplicate, conflict, XSS');
  await click('#drawer');
  await click('#reset');
  await page.setViewportSize({width:1360,height:850});
  await q.fill('首次问题');
  await choose(a);
  const endpoint = '**/api/v1/labels/parse';
  for (const code of [400,413,422,429,500,502,503,504,0]) {
    await page.route(endpoint, route => code ? route.fulfill({status:code,body:'hidden-error'}) : route.abort(),{times:1});
    await click('#confirm');
    await wait('请求失败');
    assert(!(await status()).includes('hidden-error'));
    if (code === 504) assert.match(await status(),/超时/);
    assert.equal(await loc('#pending img').count(),1);
  }
  for (const mismatch of ['id','owner','revision','hash']) {
    await page.route(endpoint, async route => {
      const response = await route.fetch();
      const payload = await response.json();
      if (mismatch === 'id') payload.request_id = 'foreign';
      if (mismatch === 'owner') payload.label.product_id = 'foreign';
      if (mismatch === 'revision') payload.label.revision++;
      if (mismatch === 'hash') payload.label.sources[0].sha256 = '0'.repeat(64);
      await route.fulfill({response,json:payload});
    },{times:1});
    await click('#confirm');
    await wait('已忽略结果');
    assert.equal(await loc('#result').isVisible(),false);
  }
  await send();
  assert.equal((await route()).task,'follow_up');
  assert.equal((await route()).question,'首次问题');
  assert.equal(analyses.at(-1).task,'follow_up');
  assert.equal(await loc('.userMessage img + p').count(),0);
  assert.equal(await loc('.userMessage .sent + p').textContent(),'首次问题');
  const before=posts.length;
  await q.fill('再次提问');
  await q.press('Enter');
  await settled();
  assert.equal((await route()).task,'follow_up');
  assert.equal((await route()).question,'再次提问');
  assert.equal(posts.length,before);
  assert.equal(analyses.at(-1).messages[0].content,'首次问题');
  assert.equal(await loc('.answer').count(),2);
  await choose(b);
  await page.evaluate(() => {
    const original = window.fetch;
    window.fetch = async (url,opts) => {
      const response = await original(url,{...opts,signal:undefined});
      await new Promise(resolve => window.release = resolve);
      return response;
    };
  });
  await click('#confirm');
  await page.waitForFunction(() => !!window.release);
  await click('#reset');
  await page.evaluate(() => window.release());
  await page.waitForLoadState('networkidle');
  assert.equal(await loc('#result').isVisible(),false);
  assert.equal(await loc('#pending img').count(),0);
  await layout();
  assert.deepEqual(errors,[]);
  console.log('PASS all HTTP failures, network, manual retry and late response');
  await click('#reset');
  await wait('本页已有 3 个会话');
  await click('#close');
  await q.fill('会话三');
  await loc('.session .icon').last().click();
  await loc('input[name=title]').fill('<img src=x onerror=alert(1)>');
  await btn('保存名称');
  await loc('.session button:first-child').nth(1).click();
  assert.equal(await loc('#pending img').count(),1);
  await loc('.session button:first-child').last().click();
  assert.equal(await q.inputValue(),'会话三');
  assert.equal(await loc('#sessions img').count(),0);
  await click('#audience');
  await btn('家庭分析');
  await loc('[name=member]').first().check();
  await loc('[name=member]').nth(1).check();
  await btn('确认成员');
  await wait('家庭·2人');
  assert(await page.evaluate(async () => {
    const {state,syncProfiles}=await import('/static/state.js');
    state.task.result={};
    const next=structuredClone(state.profiles);
    next[0].nickname='edited';
    syncProfiles(next);
    if (!state.task.stale || state.task.result!==null) return false;
    syncProfiles(next.slice(1));
    return state.task.mode==='general' && state.task.selected.length===0;
  }));
  await loc('.session .icon').nth(1).click();
  await btn('删除会话');
  await btn('确认删除');
  assert.equal(await loc('.session').count(),2);
  await page.reload();
  await wait('使用此示例');
  assert.equal(await loc('.session').count(),1);
  console.log('PASS IME, 800 chars, session cap, switch, rename, delete, profile invalidation, input routes');
  await wait('使用此示例');
  }
  const {execFileSync} = require('node:child_process');
  function fixture(code) {
    return execFileSync(process.env.PYTHON || 'python',['-c',
      'from PIL import Image; import sys; ' + code],{maxBuffer:28*1024*1024});
  }
  await choose({name:'animated.webp',mimeType:'image/webp',buffer:fixture(
    "Image.new('RGB',(10,10)).save(sys.stdout.buffer,'WEBP',save_all=True,append_images=[Image.new('RGB',(10,10),'red')])")});
  assert.match(await status(), /动画/);
  const jpg = {name:'upright.jpg',mimeType:'image/jpeg',buffer:fixture(
    "im=Image.new('RGB',(400,200),'red'); im.paste('blue',(200,0,400,200)); e=Image.Exif(); e[274]=6; im.save(sys.stdout.buffer,'JPEG',exif=e)")};
  await page.setViewportSize({width:375,height:740});
  await choose(jpg);
  await btn('裁剪');
  const stage = loc('.stage img');
  await stage.evaluate(img => img.decode());
  const rect = await stage.boundingBox();
  assert(Math.abs(rect.height / rect.width - 2)<0.01);
  await layout();
  const client = await page.context().newCDPSession(page);
  const touch = (type,x,y) => client.send('Input.dispatchTouchEvent',{type,
    touchPoints:type==='touchEnd'?[]:[{x:rect.x+x*rect.width,y:rect.y+y*rect.height}]});
  await touch('touchStart',.1,.1);
  await touch('touchMove',.9,.4);
  await touch('touchEnd');
  await btn('确认选区');
  await btn('应用裁剪');
  await wait('恢复原图');
  const pixel = await loc('#pending img').evaluate(async img => {
    await img.decode();
    const ctx = document.createElement('canvas').getContext('2d');
    ctx.drawImage(img,0,0);
    return [img.naturalWidth,img.naturalHeight,...ctx.getImageData(5,5,1,1).data];
  });
  assert(Math.abs(pixel[0]-160)<3 && Math.abs(pixel[1]-120)<3 && pixel[2]>230 && pixel[4]<20);
  await btn('恢复原图');
  await send();
  assert.deepEqual(Buffer.from(await (await posts.at(-1)).get('images').arrayBuffer()),jpg.buffer);
  await page.setViewportSize({width:1360,height:850});
  await click('#reset');
const baseline=posts.length;
  const large=fixture("import random; im=Image.frombytes('RGB',(3200,2400),random.Random(5).randbytes(23040000)); im.save(sys.stdout.buffer,'PNG')");
  await choose({name:'test.png',mimeType:'image/png',buffer:large},false);
  await wait('请先裁剪超限图片');
  await btn('裁剪');
  await btn('选择整图');
  await btn('确认选区');
  await btn('应用裁剪');
  await btn('预览高清 JPEG');
  await wait('请缩小区域或分图');
  await btn('选择整图');
  await loc('.handle.se').evaluate(handle=>{
    const b=handle.closest('.stage').getBoundingClientRect();
    for(const [type,x,y] of [['pointerdown',1,1],['pointermove',.625,2/3],['pointerup',.625,2/3]]) {
      handle.setPointerCapture=()=>{};
      handle.dispatchEvent(new PointerEvent(type,{bubbles:true,isPrimary:true,pointerId:1,
        clientX:b.x+x*b.width,clientY:b.y+y*b.height}));
    }
  });
  await btn('确认选区');
  await btn('应用裁剪');
  await wait('轻微有损');
  const pngBytes=Number(await loc('.cropInfo').getAttribute('data-bytes'));
  assert(pngBytes>6*1024*1024);
  await btn('预览高清 JPEG');
  await wait('确认采用 JPEG');
  await loc('.jpegPreview').evaluate(img => img.decode());
  const hash=await loc('.jpegPreview').evaluate(async img => {
    const file=await (await fetch(img.src)).arrayBuffer();
    return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',file)),n=>n.toString(16).padStart(2,'0')).join('');
  });
  await btn('确认采用 JPEG');
  await btn('确认选图');
  assert.equal(posts.length,baseline);
  await btn('恢复原图');
  await click('#confirm');
  await wait('请先裁剪超限图片');
  assert.equal(posts.length,baseline);
  await btn('裁剪');
  await btn('选择整图');
  await loc('.handle.se').evaluate(handle=>{
    const b=handle.closest('.stage').getBoundingClientRect();
    for(const [type,x,y] of [['pointerdown',1,1],['pointermove',.625,2/3],['pointerup',.625,2/3]]) {
      handle.setPointerCapture=()=>{};
      handle.dispatchEvent(new PointerEvent(type,{bubbles:true,isPrimary:true,pointerId:1,
        clientX:b.x+x*b.width,clientY:b.y+y*b.height}));
    }
  });
  await btn('确认选区');
  await btn('应用裁剪');
  await btn('预览高清 JPEG');
  await btn('确认采用 JPEG');
  await send();
  await loc('.answer').last().waitFor();
  const jpeg=Buffer.from(await (await posts.at(-1)).get('images').arrayBuffer());
  assert.equal(createHash('sha256').update(jpeg).digest('hex'),hash);
  assert.equal(await page.evaluate(async () => (await import('/static/state.js')).current().label.sources[0].sha256),hash);
  const processed=execFileSync(process.env.PYTHON || 'python',['-c',
    "from app.images import prepare_image; import sys,base64; img=prepare_image(sys.stdin.buffer.read(),'image/jpeg'); print(len(base64.b64decode(img.data_url.split(',')[1])))"
  ],{input:jpeg});
  console.log('Measured bytes', {original:large.length,png:pngBytes,jpeg:jpeg.length,modelPNG:Number(processed)});
  const boundary = await page.evaluate(async () => {
    const {inspect}=await import('/static/images.js');
    const c=document.createElement('canvas');
    c.width=c.height=5000;
    const blob=await new Promise(r=>c.toBlob(r));
    c.width=c.height=0;
    const file=new File([blob,new Uint8Array(25*1024*1024-blob.size)],'limit.png',{type:'image/png'});
    const result=await inspect(file);
    const excess=await blob.slice(0,32).arrayBuffer();
    new DataView(excess).setUint32(16,5001);
    try { await inspect(new File([excess],'excess.png',{type:'image/png'})); }
    catch (e) {return [result.width*result.height,result.file.size,e.message];}
  });
  assert.deepEqual(boundary.slice(0,2),[25000000,26214400]);
  assert.match(boundary[2],/2500 万像素/);
  console.log('PASS local 25 MiB / 25 MP decode, rejection over limit, PNG/JPEG oversize, preview, restore, upload SHA-256');
  const failures = await page.evaluate(async () => {
    const {rectangle} = await import('/static/images.js');
    const r = {left:0,top:0,width:100,height:100};
    return [0,110].map(x => {
      try { rectangle({x:0,y:0},{x,y:80},r,r); return false; }
      catch { return true; }
    });
  });
  assert.deepEqual(failures,[true,true]);
  assert.deepEqual(errors,[]);
  console.log('PASS touch, EXIF, restored bytes, animated WebP, empty/outside crop and actual PNG >6 MiB');
}
run().catch(e => {console.error(e); process.exitCode=1;}).finally(async () => {
  server.kill();
  await browser?.close();
});
