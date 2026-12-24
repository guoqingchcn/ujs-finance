const {test}=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const vm=require('node:vm')
const src=file=>readFileSync(join(__dirname,file),'utf8')
const ctx={}
ctx.schoolRules={thresholdFen:100000,invoiceDeadlineMonths:12,eventDeadlineMonths:3,
  travelHardDeadlineMonths:6,directApprovalFen:200000,contractFen:2000000,
  researchContractFen:5000000,researchMandatoryContractFen:20000000,instrumentContractFen:50000000,researchApprovalFen:10000000,
  horizontalLaborApprovalFen:3000000,rentalContractFen:500000,businessReceptionApprovalFen:500000,
  softwareAssetFen:1000000,furnitureAssetFen:2000000,overtimeMealFen:4000,officialMealFen:12000,
  localOfficialMealFen:8000,businessMealFen:15000,localBusinessMealFen:10000,simpleMealFen:10000,
  meetingDayFen:55000,meetingLodgingDeductionFen:34000,meetingMealDeductionFen:13000,
  chemicalWarning:true,builtinRules:true,requiredDocs:{}}
vm.runInNewContext(src('review.js')+'\n'+src('guide.js')+'\n'+src('index.html').split('const cents=')[1].split('const feeTotal=')[0].replace(/^/,'const cents='),ctx)
function check(kind,work={},amount='319.00',item={},date='2026-01-01',today='2026-12-23'){
  return ctx.guideCheck({total:amount,issueDate:date,ticket:'电子发票',
    rows:[{name:kind,qty:'1',amount,suggested:kind,slot:'0',...item}]},work,today)
}
const red=(g,s)=>g.red.some(r=>r.includes(s))
const has=(g,s)=>g.docs.some(r=>r.includes(s))
test('票据时效按自然月和提交时间判断，包括月末与闰日',()=>{
  assert.equal(ctx.datePlusMonths('2024-02-29',12),'2025-02-28')
  assert.equal(ctx.datePlusMonths('2026-01-31',3),'2026-04-30')
  assert(!check('普通材料',{},'500',{},'2025-12-23').overdue)
  assert(check('普通材料',{},'500',{},'2025-12-22').overdue)
  assert(check('普通材料',{},'500',{},'2026-01-20').dueSoon)
  assert(!check('普通材料',{submitted:'2026-05-01',state:'已报销'},'500',{},'2025-06-01').overdue)
  assert(!check('餐饮',{},'500',{},'2024-06-01').overdue)
  assert(!check('住宿',{},'500',{},'2024-06-01').deadline)
  assert(check('会议',{eventEnd:'2026-07-31'}).overdue)
  const trip=check('住宿',{eventEnd:'2026-06-23',nights:'未列明'})
  assert(has(trip,'住宿清单')&&has(trip,'差旅逾期')&&!trip.overdue)
  assert(check('差旅交通',{eventEnd:'2026-06-22'}).overdue)
})
test('单笔支付与票额分离，非对公、现金和公务卡',()=>{
  const w={payment:'其他非现金',singlePay:'1000'}
  assert(red(check('维修服务',w),'未走学校对公转账'))
  assert(!red(check('维修服务',{...w,docs:{支付凭证:true}}),'未走学校对公转账'))
  assert(!red(check('维修服务',{...w,singlePay:'999.99'},'6000'),'未走学校对公转账'))
  assert(has(check('维修服务',{payment:'公务卡'}),'POS'))
  assert(red(check('普通材料',{payment:'现金'}),'无现金'))
  assert(has(check('普通材料'),'电子发票认证'))
  assert(has(check('普通材料',{ticket:'纸质增值税专票'}),'抵扣联'))
})
test('科研和非科研采购边界，网上商城及进口设备',()=>{
  const sci={fund:'161009',purchase:'网上商城'},other={channel:'非科研经费',purchase:'直接采购'}
  for(const kind of ['普通材料','化学试剂','测试加工','委托业务']){
    assert(has(check(kind,sci,'199999.99'),'网上商城采购订单'))
    assert(has(check(kind,sci,'200000'),'采购合同'))
    assert(!has(check(kind,other,'1999.99'),'直接采购审批表'))
    assert(has(check(kind,other,'2000'),'直接采购审批表'))
    assert(has(check(kind,other,'20000'),'采购合同'))
    assert(has(check(kind,{...sci,purchase:'直接采购'},'50000'),'采购合同'))
    assert(!has(check(kind,{...sci,purchase:'直接采购'},'49999.99'),'采购合同'))
    assert(!has(check(kind,{},'60000'),'采购合同'))
  }
  assert(has(check('仪器设备',sci,'499999.99'),'网上商城'))
  assert(has(check('仪器设备',sci,'500000'),'采购合同'))
  assert(!has(check('仪器设备',{...sci,equipment:'进口设备'},'500000'),'采购合同'))
  assert(has(check('家具',sci,'20000'),'固定资产入库单'))
  assert(has(check('印刷',sci,'50000'),'采购合同'))
  assert(!has(check('出版',other,'19999.99'),'直接采购审批表'))
  assert(!has(check('维修服务',sci,'500000'),'采购合同'))
})
test('批量购货清单与预约单',()=>{
  const g=check('普通材料',{},'99',{unit:'批'})
  assert(has(g,'加盖专用章')&&has(g,'普通业务预约单'))
  assert(has(check('普通材料',{},'300',{source:'实验动物'}),'实验动物中心'))
})
test('业务接待、横向预算上限和加班餐人均标准',()=>{
  const w={meal:'业务接待',channel:'横向科研',guests:'10',companions:'4',budget:'10000',used:'4000'}
  assert(red(check('餐饮',w,'5000'),'陪同人数'))
  assert(has(check('餐饮',w,'5000'),'二级单位'))
  assert(!has(check('餐饮',w,'4999.99'),'二级单位'))
  assert(!red(check('餐饮',w),'40%'))
  assert(red(check('餐饮',{...w,used:'4000.01'}),'40%'))
  assert(!red(check('餐饮',{...w,guests:'12'}),'陪同人数'))
  assert(red(check('餐饮',{meal:'加班工作餐',diners:'7'}),'280.00 元'))
  assert(!red(check('餐饮',{meal:'加班工作餐',diners:'8'}),'上限'))
  assert(red(check('餐饮',{meal:'同城公务接待',diners:'2'},'160.01'),'160.00 元'))
  assert(red(check('餐饮',{meal:'外宾接待',eventEnd:'2025-10-31'},'160',{},'2025-10-20','2026-01-02'),'跨年度'))
})
test('培训超过30天分段计算，会议食宿扣减，劳务及论文审批',()=>{
  const w={participants:'1',days:'31',lodging:'是',catering:'是',quota:'16885',food:'3991'}
  assert(!red(check('培训',w),'超过定额'))
  assert(red(check('培训',{...w,quota:'16885.01'}),'定额内'))
  assert(red(check('培训',{...w,food:'3991.01'}),'伙食'))
  assert(red(check('会议',{...w,lodging:'否',catering:'否',days:'1',quota:'81'}),'80.00'))
  assert(has(check('劳务酬金',{channel:'横向科研'},'30000'),'二级单位'))
  assert(has(check('维修服务',{channel:'纵向科研'},'100000'),'纵向科研'))
  assert(has(check('论文发表',{language:'外文',firstAuthor:'是'}),'简译'))
  assert(red(check('论文发表',{social:'是'}),'国家社科'))
  assert(red(check('知识产权及论文服务',{fund:'8101'},'100',{name:'论文润色费'}),'受限'))
})
test('外宾接待、人均限额、差旅二选一和租车合同',()=>{
  assert(red(check('餐饮',{meal:'外宾接待',guestMeal:'茶会',diners:'5'}),'300.00 元'))
  assert(red(check('差旅交通',{traffic:'同时申领'}),'不可同时'))
  assert(has(check('差旅交通',{rental:'校外租车'},'5000',{name:'车辆租赁费'}),'租车合同'))
  assert(!has(check('差旅交通',{rental:'校外租车'},'5000',{name:'出租车费'}),'租车合同'))
  assert(has(check('软件',{},'10000'),'无形资产'))
  assert(has(check('普通材料',{},'200000'),'采购合同'))
})
test('逐票条件覆盖本批预检且不篡改已存进度，退回后重新计算时效',()=>{
  const b={total:'3000',issueDate:'2025-12-20',rows:[{name:'零件',amount:'3000',suggested:'普通材料',slot:'0'}],
    defaults:{channel:'非科研经费',purchase:'直接采购'}}
  const w={state:'已退回',submitted:'2026-01-01'}
  assert(has(ctx.guideCheck(b,w,'2026-12-23'),'直接采购审批表'))
  assert(ctx.guideCheck(b,w,'2026-12-23').overdue)
  assert(!has(ctx.guideCheck(b,{...w,channel:'横向科研'},'2026-12-23'),'直接采购审批表'))
  assert(!w.channel)
})

test('关闭内置江苏大学细则后，用户自定义规则与附件清单依然生效且无江苏大学残留',()=>{
  const backup={...ctx.schoolRules}
  try{
    Object.assign(ctx.schoolRules,{
      builtinRules:false,
      thresholdFen:50000,
      invoiceDeadlineMonths:6,
      eventDeadlineMonths:2,
      travelHardDeadlineMonths:4,
      contractFen:1000000,
      researchContractFen:3000000,
      researchMandatoryContractFen:10000000,
      overtimeMealFen:5000,
      meetingDayFen:50000,
      meetingLodgingDeductionFen:30000,
      meetingMealDeductionFen:10000,
      researchFundPrefixes:[],
      centralFundPrefixes:[],
      requiredDocs:{'普通材料':['学院申购单','耗材验收单']}
    })
    // 1. 自定义期限生效且无〔指南第X页〕引用
    const expired=check('普通材料',{},'100',{},'2026-01-01','2026-08-01')
    assert(expired.overdue)
    assert(expired.red.every(m=>!m.includes('〔指南第')))
    assert(expired.tips.some(m=>m.includes('已关闭内置江苏大学细则')))
    assert(has(expired,'学院申购单')&&has(expired,'耗材验收单'))

    // 2. 自定义结算起点 500 元生效
    const payCheck=check('维修服务',{payment:'其他非现金',singlePay:'500'})
    assert(red(payCheck,'未走学校对公转账'))
    assert(payCheck.red.every(m=>!m.includes('〔指南第')))

    // 3. 江苏大学经费号前缀 161009 不再误判科研经费
    const ujsPrefix=check('普通材料',{fund:'161009'},'100')
    assert.equal(ujsPrefix.channel,'')

    // 4. 采购合同自定义阈值生效（科研直接采购 3 万，科研商城强制 10 万）
    assert(has(check('普通材料',{channel:'纵向科研',purchase:'直接采购'},'30000'),'采购合同'))
    assert(!has(check('普通材料',{channel:'纵向科研',purchase:'网上商城'},'99999.99'),'采购合同'))
    assert(has(check('普通材料',{channel:'纵向科研',purchase:'网上商城'},'100000'),'采购合同'))

    // 5. 餐费人均与会议定额自定义阈值生效，不出现“江苏大学”专属表单名
    const mealRes=check('餐饮',{meal:'加班工作餐',diners:'2',eventEnd:'2026-12-01'},'100.01')
    assert(red(mealRes,'100.00 元'))
    const carRes=check('差旅交通',{rental:'校内租车',eventEnd:'2026-12-01'},'100',{name:'车辆租赁费'})
    assert(carRes.docs.includes('派车单')&&!carRes.docs.some(d=>d.includes('江苏大学')))
    const meetRes=check('培训',{participants:'1',days:'31',lodging:'是',catering:'是',quota:'15350.01',food:'3070',eventEnd:'2026-12-01'})
    assert(red(meetRes,'15350.00'))
  }finally{
    Object.assign(ctx.schoolRules,backup)
  }
})

test('结算起点与期限设为 0 时关闭对应校验，不误报红警',()=>{
  const backup={...ctx.schoolRules}
  try{
    Object.assign(ctx.schoolRules,{
      thresholdFen:0,
      invoiceDeadlineMonths:0,
      eventDeadlineMonths:0,
      travelHardDeadlineMonths:0
    })
    const oldBill=check('普通材料',{payment:'其他非现金',singlePay:'5000'},'5000',{},'2020-01-01','2026-12-23')
    assert(!oldBill.overdue)
    assert.equal(oldBill.deadline,'')
    assert(!red(oldBill,'未走学校对公转账'))
    const oldTrip=check('差旅交通',{eventEnd:'2020-01-01'},'500',{},'2020-01-01','2026-12-23')
    assert(!oldTrip.overdue)
    assert.equal(oldTrip.deadline,'')
  }finally{
    Object.assign(ctx.schoolRules,backup)
  }
})
