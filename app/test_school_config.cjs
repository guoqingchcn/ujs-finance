const {test}=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const vm=require('node:vm')

const src=file=>readFileSync(join(__dirname,file),'utf8')

function createRuleContext(overrides={}){
  const ctx={cents:x=>Math.round(Number(x)*100),yuan:x=>(x/100).toFixed(2)}
  ctx.schoolRules={
    thresholdFen:100000,invoiceDeadlineMonths:12,eventDeadlineMonths:3,
    travelHardDeadlineMonths:6,directApprovalFen:200000,contractFen:2000000,
    researchContractFen:5000000,instrumentContractFen:50000000,researchApprovalFen:10000000,
    horizontalLaborApprovalFen:3000000,rentalContractFen:500000,businessReceptionApprovalFen:500000,
    softwareAssetFen:1000000,furnitureAssetFen:2000000,overtimeMealFen:4000,officialMealFen:12000,
    localOfficialMealFen:8000,businessMealFen:15000,localBusinessMealFen:10000,simpleMealFen:10000,
    meetingDayFen:55000,meetingLodgingDeductionFen:34000,meetingMealDeductionFen:13000,
    chemicalWarning:true,builtinRules:true,researchFundPrefixes:[],centralFundPrefixes:[],
    requiredDocs:{},...overrides
  }
  vm.runInNewContext(src('review.js')+'\n'+src('guide.js')+'\nglobalThis.setSchool=(n,a=[])=>{schoolName=n;schoolBuyerAliases=a}',ctx)
  return ctx
}

test('外校配置经费号前缀与动态表单名，避免江苏大学前缀误判',()=>{
  const ctx=createRuleContext({
    researchFundPrefixes:['KY','224'],
    centralFundPrefixes:['ZY'],
    overtimeMealFen:5000,
    rentalContractFen:800000,
    eventDeadlineMonths:2,
    travelHardDeadlineMonths:4
  })
  ctx.setSchool('东南大学',['东南大学无锡校区'])

  // 江苏大学前缀 161009 不应误判为科研经费
  const ujsFund=ctx.guideCheck({
    total:'500.00',issueDate:'2026-03-01',ticket:'电子发票',
    rows:[{name:'普通材料',qty:'1',amount:'500.00',suggested:'普通材料',slot:'0'}]
  },{fund:'161009'},'2026-04-01')
  assert.equal(ujsFund.channel,'')

  // 本校前缀 KY202601 正确识别为科研经费
  const seuFund=ctx.guideCheck({
    total:'500.00',issueDate:'2026-03-01',ticket:'电子发票',
    rows:[{name:'普通材料',qty:'1',amount:'500.00',suggested:'普通材料',slot:'0'}]
  },{fund:'KY202601'},'2026-04-01')
  assert.equal(seuFund.channel,'科研经费')

  // 受限前缀仅匹配本校配置的 ZY，不误伤 8101
  const noWarn=ctx.guideCheck({
    total:'300.00',issueDate:'2026-03-01',ticket:'电子发票',
    rows:[{name:'论文润色费',qty:'1',amount:'300.00',suggested:'知识产权及论文服务',slot:'0'}]
  },{fund:'8101'},'2026-04-01')
  assert(!noWarn.red.some(r=>r.includes('受限')))
  const warn=ctx.guideCheck({
    total:'300.00',issueDate:'2026-03-01',ticket:'电子发票',
    rows:[{name:'论文润色费',qty:'1',amount:'300.00',suggested:'知识产权及论文服务',slot:'0'}]
  },{fund:'ZY001'},'2026-04-01')
  assert(warn.red.some(r=>r.includes('受限')))

  // 表单名称随校名动态生成，不再写死“江苏大学”
  const reception=ctx.guideCheck({
    total:'400.00',issueDate:'2026-03-01',ticket:'电子发票',
    rows:[{name:'餐费',qty:'1',amount:'400.00',suggested:'餐饮',slot:'0'}]
  },{meal:'业务接待',channel:'横向科研',eventEnd:'2026-03-01',diners:'3'},'2026-03-10')
  assert(reception.docs.includes('东南大学业务接待清单'))
  assert(!reception.docs.some(d=>d.includes('江苏大学')))

  const rental=ctx.guideCheck({
    total:'6000.00',issueDate:'2026-03-01',ticket:'电子发票',
    rows:[{name:'车辆租赁费',qty:'1',amount:'6000.00',suggested:'差旅交通',slot:'0'}]
  },{rental:'校内租车',eventEnd:'2026-03-01'},'2026-03-10')
  assert(rental.docs.includes('东南大学派车单'))
  assert(rental.tips.some(t=>t.includes('8000.00 元')))
  assert(rental.deadline.includes('归校后 2 个月'))
  assert(!rental.docs.some(d=>d.includes('江苏大学')))
})

test('购买方抬头别名列表支持全称与二级单位，关闭内置细则仍生效自定义附件清单',()=>{
  const ctx=createRuleContext({
    builtinRules:false,
    requiredDocs:{'普通材料':['学院申购单','耗材验收表']}
  })
  ctx.setSchool('东南大学',['东南大学无锡校区','东南大学苏州校区'])
  const bill={
    buyerName:'东南大学无锡校区',buyerId:'000000000000000002',
    issueDate:'2026-03-10',invoiceNo:'12345678',total:'500.00',
    sellerId:'00TEST000000000001',rows:[{name:'耗材',amount:'500.00',suggested:'普通材料',slot:'0'}],confirmed:true
  }
  ctx.reviewInvoices([bill],[],'000000000000000002',{today:'2026-04-01'})
  assert(!bill.redFields.has('buyerName'))
  assert.deepEqual([...bill.guide.docs],['学院申购单','耗材验收表'])
  assert.deepEqual([...bill.guide.missing],['学院申购单','耗材验收表'])

  // 校名与别名均为空（中性版未初始化）时不误报抬头异常
  ctx.setSchool('',[])
  const bill2={...bill,buyerName:'任意高校',rows:[{name:'耗材',amount:'500.00',suggested:'普通材料',slot:'0'}]}
  ctx.reviewInvoices([bill2],[],'',{today:'2026-04-01'})
  assert(!bill2.redFields.has('buyerName'))
})

test('指南阅读器支持自定义 toc.json 偏移与中性版无默认指南降级',()=>{
  const makeEl=id=>({
    id,textContent:'',value:'',hidden:false,disabled:false,open:false,children:[],style:{},
    classList:{toggle(){},contains(){return false}},
    setAttribute(){},replaceChildren(...n){this.children=n},append(...n){this.children.push(...n)},
    showModal(){this.open=true},close(){this.open=false}
  })
  const ids=['guideReader','guideCanvas','guideSheets','guideSearch','resetSearch','toggleIndex',
    'guidePage','guidePrev','guideNext','guideFit','guideZoom','guidePosition','guidePdf',
    'guideResults','guideLoading','indexLabel','closeGuide']
  const map=new Map(ids.map(id=>[id,makeEl(id)]))
  const ctx={
    $:id=>map.get(id),
    schoolInfo:{name:'东南大学',guide:true,hasDefaultGuide:false,guideToc:{pageOffset:-1,chapters:[[1,'总则']]}},
    document:{
      querySelectorAll(){return []},
      createElement(t){return makeEl(t)},
      createDocumentFragment(){return {children:[],append(...n){this.children.push(...n)}}}
    },
    ResizeObserver:class{observe(){}},
    getComputedStyle(){return {paddingLeft:'0'}},
    requestAnimationFrame(fn){fn();return 1},
    AbortController:globalThis.AbortController,
    URL:{createObjectURL:()=>'blob:1',revokeObjectURL(){}}
  }
  vm.runInNewContext(src('guide_reader.js')+'\nglobalThis.__offset=activeGuideOffset;globalThis.__openGuide=openGuide;',ctx)
  assert.equal(ctx.__offset(),-1)

  // 中性版无默认指南也未上传指南时，打开阅读器应给出友好提示而非报错
  ctx.schoolInfo={name:'',guide:false,hasDefaultGuide:false,guideToc:null}
  ctx.__openGuide()
  assert.equal(map.get('guideReader').open,true)
  assert.equal(map.get('guidePdf').hidden,true)
  assert.match(map.get('guideLoading').textContent,/学校配置/)
})

test('顶部导航栏在报销指南和引导说明之间提供独立学校配置入口，本批设置不再包含学校配置',()=>{
  const html=src('index.html')
  const scriptMatch=html.match(/<script>([\s\S]*?)<\/script>/)
  assert(scriptMatch)
  new vm.Script(scriptMatch[1])
  const idxGuide=html.indexOf('id="guideBtn"')
  const idxSchool=html.indexOf('id="schoolBtn"')
  const idxOb=html.indexOf('id="onboardingBtn"')
  assert(idxGuide>0&&idxGuide<idxSchool&&idxSchool<idxOb)
  const schoolDlg=html.split('<dialog id="schoolDialog">')[1].split('</dialog>')[0]
  const settingsDlg=html.split('<dialog id="settingsDialog">')[1].split('</dialog>')[0]
  assert(schoolDlg.includes('id="schoolNameInput"')&&schoolDlg.includes('id="expected"')&&schoolDlg.includes('id="requiredDocsBox"'))
  assert(!settingsDlg.includes('id="schoolNameInput"')&&!settingsDlg.includes('id="expected"')&&!settingsDlg.includes('id="requiredDocsBox"'))
})

test('前端规则单位换算保证月数字段不按分乘除 100，金额字段精确按分换算',()=>{
  const html=src('index.html')
  const matchFactor=html.match(/const ruleFactor=[^\n]+/)
  assert(matchFactor)
  const ctx={}
  vm.runInNewContext(matchFactor[0]+'\nglobalThis.rf=ruleFactor;',ctx)
  for(const k of ['invoiceDeadlineMonths','eventDeadlineMonths','travelHardDeadlineMonths']){
    assert.equal(ctx.rf(k),1)
  }
  for(const k of ['thresholdFen','directApprovalFen','contractFen','researchContractFen','researchMandatoryContractFen','instrumentContractFen','meetingDayFen']){
    assert.equal(ctx.rf(k),100)
  }
  assert(html.includes('id="researchMandatoryContractFen"'))
  assert(html.includes('researchMandatoryContractFen:\'researchMandatoryContractFen\''))
})

test('学校配置提供 AI Agent 生成配置包提示词及复制入口',()=>{
  const html=src('index.html')
  assert(html.includes('id="agentPromptBox"'))
  assert(html.includes('id="agentPromptText"'))
  assert(html.includes('id="copyAgentPrompt"'))
  assert(html.includes('id="copyAgentPromptQuick"'))
  assert(html.includes('researchMandatoryContractFen'))
  assert(html.includes('输出后还差哪些信息'))
  assert(html.includes('不会导致程序报错或无法运行'))
  const idxKind=html.indexOf('id="kindFilter"')
  const idxState=html.indexOf('id="stateFilter"')
  assert(idxKind>0&&idxKind<idxState)
  // 校验发票管理表头列顺序与批量导出/删除控件
  const historyHead=html.split('<dialog id="historyDialog">')[1].split('</thead>')[0]
  const expectedHeaders=['historyCheckAll','发票号码','项目名称','价税合计','该销售方当日合计','录入次数','状态与编辑','分类','课题','最近录入','操作']
  let pos=-1
  for(const h of expectedHeaders){
    const next=historyHead.indexOf(h,pos+1)
    assert(next>pos,'missing or out-of-order header: '+h)
    pos=next
  }
  assert(html.includes('id="historyBatchWord"')&&html.includes('id="historyBatchDelete"'))
})
