const {test}=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const vm=require('node:vm')
const context={cents:x=>Math.round(Number(x)*100),yuan:x=>(x/100).toFixed(2)}
vm.runInNewContext(readFileSync(join(__dirname,'review.js'),'utf8'),context)
vm.runInNewContext(readFileSync(join(__dirname,'guide.js'),'utf8'),context)
const buyer='000000000000000001'
const item=(invoiceNo,total,sellerId='00TEST000000000001')=>({
  buyerName:'江苏大学',buyerId:buyer,issueDate:'2026-03-28',invoiceNo,total,sellerId,rows:[{name:'耗材',amount:total}],confirmed:true
})
const review=(bills,history=[])=>context.reviewInvoices(bills,history,buyer,{today:'2026-12-23'})
test('学校规则可配置，阈值和化学提示可关闭',()=>{
  const b=item('12345677','1200.00')
  b.chemicalNames=['*化学合成材料*导热硅脂']
  review([b])
  assert(b.redFields.has('total')&&b.redFields.has('chemical'))
  context.schoolRules.thresholdFen=150000
  context.schoolRules.chemicalWarning=false
  review([b])
  assert(!b.redFields.has('total')&&!b.redFields.has('chemical'))
  context.schoolRules.thresholdFen=100000
  context.schoolRules.chemicalWarning=true
})
test('单张达到 1000 元，确认保留原因，修改税号重新触发',()=>{
  const b=item('12345678','999.99')
  review([b])
  assert.equal(b.red.length,0)
  b.total=b.rows[0].amount='1000.00'
  review([b])
  assert.equal(b.red.length,1)
  assert(!b.confirmed)
  b.confirmed=true
  review([b])
  assert(b.confirmed&&b.red.length===1)
  b.buyerId='123456789012345679'
  b.chemicalNames=['*化学合成材料*导热硅脂']
  review([b])
  assert(!b.confirmed&&b.red.length===3)
  assert(b.redFields.has('chemical')&&b.redFields.has('buyerId'))
})
test('同税号同日独立累计，按票号去重，达到 1000 即提示',()=>{
  const a=item('12345678','800.00'),b=item('12345679','200.00')
  const c=item('12345680','900.00','00TEST000000000002')
  const d=item('12345681','700.00')
  d.issueDate='2026-03-29'
  const copy=item(a.invoiceNo,a.total)
  b.sellerId=b.sellerId.toLowerCase()
  review([a,copy,b,c,d])
  assert.equal(a.red.length,2)
  assert.match(b.red.join(''),/1000\.00/)
  assert(a.redFields.has('invoiceNo')&&copy.redFields.has('invoiceNo'))
  assert([c,d].every(x=>!x.red.length))
  b.total=b.rows[0].amount='200.01'
  review([a,copy,b,c,d])
  for(const r of [a,copy,b]){
    assert.match(r.red.join(''),/同一销售方同日超额.*共 2 张.*1000\.01/)
    assert(r.redFields.has('sellerId')&&r.redFields.has('issueDate'))
  }
  assert([c,d].every(x=>!x.red.length))
  b.issueDate='2026-03-30'
  review([a,b,c,d])
  assert([a,b,c,d].every(x=>!x.red.length))
})
test('9月8日三张票均同时提示单票和同一销售方同日超额',()=>{
  const rows=['2000','1500','2500'].map((v,i)=>({
    ...item(String(12345678+i),v,'00TEST000000000003'),issueDate:'2026-09-08'
  }))
  review(rows)
  for(const b of rows){
    assert.equal(b.red.length,2)
    assert.match(b.red.join(''),/单张价税合计/)
    assert.match(b.red.join(''),/2026-09-08.*00TEST000000000003.*3 张.*6000\.00/)
  }
})
test('跨批合计不重复计算历史票',()=>{
  const a=item('12345678','800.00')
  const previous={invoiceNo:a.invoiceNo,priorDay:a.issueDate,priorSeller:a.sellerId,priorFen:80000,prior:2,priorTime:'2026-04-01T09:00:00'}
  const b=item('12345679','300.00','00TEST000000000002')
  review([b],[previous])
  assert.equal(b.red.length,0)
  b.sellerId=a.sellerId
  review([b],[previous])
  assert.match(b.red.join(''),/1100\.00/)
  review([a,b],[previous])
  assert.match(a.red.join(''),/历史已录入 2 次/)
  assert.match(b.red.join(''),/1100\.00/)
})
test('抬头、化工、已报销、项目期、负数和金额不符独立报警',()=>{
  const b=item('12345678','-10')
  b.buyerName='错误抬头'
  b.rows[0]={name:'化工试剂',amount:'20'}
  context.reviewInvoices([b],[{invoiceNo:b.invoiceNo,work:{state:'已报销'}}],buyer,{end:'2025-01-01'})
  for(const key of ['购买方名称','化工','历史已报销','执行期','红字','金额不一致','非普通材料'])assert(b.red.some(r=>r.includes(key)),key)
  b.issueDate='2099-01-01'
  b.sellerId=b.buyerId=b.invoiceNo=''
  review([b])
  for(const key of ['晚于今天','销售方税号','购买方税号','发票号码'])assert(b.red.some(r=>r.includes(key)),key)
})
test('异号同商品匹配本批与历史，配送和折后明细相符',()=>{
  const a=item('12345678','100'), b=item('12345679','100')
  a.rows[0].amount='91.50'
  a.fees=[{name:'配送服务费',amount:'8.50',suggested:'运费配送'}]
  review([a,b])
  assert([a,b].every(r=>r.red.length===1&&r.red[0].includes('疑似重复')))
  review([a],[{invoiceNo:b.invoiceNo,prior:1,priorFen:10000,priorSeller:b.sellerId,items:b.rows}])
  assert.match(a.red.join(''),/疑似重复/)
})
test('同一销售方相邻日期同名项目黄灯提醒，不合并为单日金额',()=>{
  const a=item('12345678','600'),b=item('12345679','700')
  b.issueDate='2026-03-29'
  review([a,b])
  assert([a,b].every(r=>r.nearby&&!r.red.length))
  b.issueDate='2026-03-30'
  review([a,b])
  assert([a,b].every(r=>!r.nearby&&!r.red.length))
})

test('review.js 补全完整默认规则且关闭内置细则时不附带江苏大学页码引用',()=>{
  assert.equal(context.schoolRules.invoiceDeadlineMonths,12)
  assert.equal(context.schoolRules.researchMandatoryContractFen,20000000)
  assert.equal(context.schoolRules.meetingDayFen,55000)

  const b=item('12345689','500.00')
  b.buyerName='其他单位'
  const prevBuiltin=context.schoolRules.builtinRules
  try{
    context.schoolRules.builtinRules=false
    review([b])
    const buyerMsg=b.red.find(m=>m.includes('购买方名称'))
    assert(buyerMsg&&!buyerMsg.includes('〔指南第'))
  }finally{
    context.schoolRules.builtinRules=prevBuiltin
  }
})

test('exclusions 不再跳过化学试剂等非普通材料，仍跳过重复、红字、已报销和纯配送费',()=>{
  const chem={...item('12345690','345.00'),ready:true,rows:[{name:'制冷剂R22',amount:'345.00',suggested:'化学试剂'}]}
  const feeOnly={...item('12345691','12.00'),ready:true,rows:[],fees:[{name:'配送服务费',amount:'12.00',suggested:'运费配送'}]}
  const paid={...item('12345692','100.00'),ready:true,work:{state:'已报销'}}
  const skip=context.exclusions([chem,feeOnly,paid])
  assert.equal(skip.has(chem),false)
  assert.equal(context.exportableSum(chem),34500)
  assert.equal(context.nonMaterialRows(chem).length,1)
  assert.equal(skip.get(feeOnly),'无导出明细')
  assert.equal(skip.get(paid),'已报销')
})
