// Additional G scenarios, using the same loopback-only browser fixture.
const assert=require('node:assert/strict');
module.exports=async function testAgent({page,btn,loc,wait,click,layout,choose,shot,send,settled,
    posts,analyses,q,b,errors}) {
  const stored=()=>page.evaluate(()=>JSON.parse(localStorage.getItem('labelguard.profiles')));
  const reload=async()=>{ await page.reload(); await wait('使用此示例'); };
  await click('#profiles');
  await btn('新建档案');
  await loc('[name=nickname]').fill('离线成员');
  await loc('[name=self]').check();
  await btn('蛋白质');
  await btn('钠');
  await btn('上移钠');
  await btn('保存档案');
  assert.deepEqual((await stored()).at(-1).nutrition_focus,['sodium','protein']);
  await btn('删除');
  await btn('确认删除');
  await reload();
  assert(!(await stored()).some(p=>p.profile_id==='demo_1'));
  await click('#profiles');
  await btn('恢复演示档案');
  assert.equal((await stored()).length,4);
  await click('#close');
  await click('#audience');
  await btn('本人');
  assert.equal(await loc('#audience span').textContent(),'离线成员');
  await click('#quick');
  await choose(b);
  await q.fill('这款食品每 100 克含多少钠？');
  await send();
  assert.equal(posts.length,1);
  assert.equal(analyses.length,1,await loc('#status').textContent()+' '+await loc('#result').textContent());
  assert.equal(analyses[0].task,'follow_up');
  assert.equal(await loc('.userMessage .sent + p').count(),1);
  assert.equal(await loc('.answer .evidence').first().isVisible(),false);
  await loc('.answer').getByText('判断依据',{exact:true}).first().click();
  assert.equal(await loc('.answer .evidence').first().isVisible(),true);
  await page.mouse.move(1,2);
  await page.setViewportSize({width:1360,height:960});
  await shot('question');
  for (const width of [320,390,768]) {
    await page.setViewportSize({width,height:844});
    await layout();
    assert(await loc('#result').evaluate(r=>r.scrollWidth<=r.clientWidth &&
      r.getBoundingClientRect().bottom<=document.querySelector('.composer').getBoundingClientRect().top));
    if (width===390) await shot('question-phone');
  }
  await page.setViewportSize({width:1360,height:960});
  for (let i=0;i<4;i++) {
    await q.fill('再核对一次钠含量 '+i);
    await send();
    assert.equal(analyses.at(-1).task,'follow_up');
    assert.equal(analyses.at(-1).messages.length,Math.min(6,2*(i+1)));
  }
  assert.equal(await loc('.answer').count(),5);
  assert.equal(await loc('.foodCard:visible').count(),0);
  await click('#audience');
  await btn('本人');
  await settled();
  assert.equal(analyses.at(-1).mode,'personal');
  assert.equal(analyses.at(-1).profiles[0].is_demo,undefined);
  assert.equal(analyses.at(-1).profiles[0].nickname,undefined);
  assert.equal(await loc('.screening').count(),0);
  await click('#profiles');
  await btn('编辑');
  await btn('乳及乳制品（含乳糖）');
  await loc('[name=ingredient]').fill('小麦粉');
  await btn('添加');
  await btn('保存档案');
  await click('#close');
  assert.equal(await loc('.answer').count(),0);
  await btn('更新分析');
  await settled();
  await wait('检出冲突');
  await shot('personal');
  await q.fill('谷氨酸钠是什么，有什么作用？');
  await send();
  assert.match(await loc('.answer .lead').last().innerText(),/突出鲜味/);
  await shot('ingredient');
  assert.equal(posts.length,1);
  await click('#settings');
  await btn('调试与评测');
  await wait('尚未评测');
  assert.equal(await loc('.log > details').count(),analyses.length+posts.length);
  await loc('.log summary').last().click();
  assert.match(await loc('.log details').last().textContent(),/核验/);
  await click('#close');
  const url='**/api/v1/analyze';
  for (const fault of ['timeout','revision','request','profile','field']) {
    await page.route(url,async route=>{
      if (fault==='timeout') return route.fulfill({status:504,body:'raw-private-error'});
      const response=await route.fetch(),json=await response.json();
      if (fault==='revision') json.label_versions[0].revision++;
      if (fault==='request') json.request_id='wrong';
      if (fault==='profile') json.profile_reports[0].profile_id='wrong';
      if (fault==='field') json.product_reports[0].nutrition_values[0].field_id='wrong';
      await route.fulfill({response,json});
    },{times:1});
    await q.fill('钠含量？');
    await click('#confirm');
    await wait('重试分析');
    assert.match(await loc('#status').textContent(),fault==='timeout'?/超时/:/不匹配/);
    await btn('重试分析');
    await settled();
    assert.equal(await loc('#status').textContent(),'');
  }
  assert.equal(posts.length,1);
  await page.evaluate(()=>{
    const original=window.fetch;
    window.fetch=async(url,opts)=>{
      const response=await original(url,{...opts,signal:undefined});
      if(url.endsWith('/analyze')) await new Promise(resolve=>window.release=resolve);
      return response;
    };
  });
  await q.fill('核对蛋白质');
  await click('#confirm');
  await page.waitForFunction(()=>!!window.release);
  await click('#reset');
  await page.evaluate(()=>window.release());
  await page.waitForLoadState('networkidle');
  assert.equal(await loc('.answer').count(),0);
  await loc('.session button:first-child').first().click();
  await wait('重试分析');
  assert.equal(posts.length,1);
  assert.deepEqual(errors,[]);
  console.log('PASS profile CRUD, restore, persistence, focus order, follow-up history, evidence, personal, trace, evaluation, analysis retry and session isolation');
};
