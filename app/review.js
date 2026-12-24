// Work in fen throughout. Keep original project text separate from editable short names.
let schoolName='江苏大学'
let schoolBuyerAliases=[]
const DEFAULT_SCHOOL_RULES={
  thresholdFen:100000,invoiceDeadlineMonths:12,eventDeadlineMonths:3,travelHardDeadlineMonths:6,
  directApprovalFen:200000,contractFen:2000000,researchContractFen:5000000,
  researchMandatoryContractFen:20000000,instrumentContractFen:50000000,
  researchApprovalFen:10000000,horizontalLaborApprovalFen:3000000,
  rentalContractFen:500000,businessReceptionApprovalFen:500000,
  softwareAssetFen:1000000,furnitureAssetFen:2000000,
  overtimeMealFen:4000,officialMealFen:12000,localOfficialMealFen:8000,
  businessMealFen:15000,localBusinessMealFen:10000,simpleMealFen:10000,
  meetingDayFen:55000,meetingLodgingDeductionFen:34000,meetingMealDeductionFen:13000,
  chemicalWarning:true,builtinRules:true,requiredDocs:{}
}
globalThis.schoolRules={...DEFAULT_SCHOOL_RULES,...(globalThis.schoolRules||{})}
const tax=s=>String(s||'').trim().toUpperCase()
const taxOK=s=>/^[A-Z0-9]{15,20}$/.test(tax(s))
const validDate=s=>/^\d{4}-\d{2}-\d{2}$/.test(s||'')&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s
const sellerDayKey=(day,seller)=>day+'|'+tax(seller)
const exceedsDailyLimit=group=>group?.count>1&&schoolRules.thresholdFen>0&&group.sum>=schoolRules.thresholdFen
function buyerNameOK(actual){
  const allowed=[schoolName,...(schoolBuyerAliases||[])].map(s=>String(s||'').replace(/\s/g,'')).filter(Boolean)
  if(!allowed.length)return true
  const norm=String(actual||'').replace(/\s/g,'')
  return !!norm&&allowed.includes(norm)
}

// The caller supplies one record per invoice number, before any display filtering.
function sellerDayTotals(uniqueRecords){
  const groups=new Map()
  for(const {issueDate,sellerId,fen} of uniqueRecords){
    if(!validDate(issueDate)||!taxOK(sellerId)||!fen)continue
    const key=sellerDayKey(issueDate,sellerId)
    if(!groups.has(key))groups.set(key,{sum:0,count:0})
    const group=groups.get(key)
    group.sum+=fen
    group.count++
  }
  return groups
}

const defaultKind='普通材料'
const states=['待整理','待补材料','待提交','已提交','已报销','已退回','已红冲']
const kindOf=(r,work)=>work?.kinds?.[r.slot]||r.rememberedKind||r.suggested||defaultKind
const billItems=b=>b.items||[...(b.rows||[]),...(b.fees||[])]
const kindsOf=(b,w=b.work)=>[...new Set(billItems(b).map(r=>kindOf(r,w)))]
const missingDocs=b=>(b.guide||guideCheck(b)).missing
const noOK=s=>/^\d{8,20}$/.test(s||'')
const signedFen=s=>String(s).startsWith('-')?-cents(s.slice(1)):cents(s)
const isCredit=b=>b.credit||signedFen(b.total)<0||b.work?.state==='已红冲'
const isMaterial=(b,r)=>kindOf(r,b.work)===defaultKind
const isDeliveryRow=r=>['配送服务费','配送费'].includes((r?.name||'').trim())
const materialRows=b=>b.rows.filter(r=>isMaterial(b,r))
const materialSum=b=>materialRows(b).reduce((s,r)=>s+cents(r.amount),0)
function exportableRows(b){return (b.rows||[]).filter(r=>!isDeliveryRow(r))}
function exportableSum(b){return exportableRows(b).reduce((s,r)=>s+cents(r.amount),0)}
function nonMaterialRows(b){return exportableRows(b).filter(r=>!isMaterial(b,r))}
const reconDiff=b=>signedFen(b.total)-cents(b.excluded||'0')-billItems(b).reduce((s,r)=>s+signedFen(r.amount),0)
function exclusions(bills){
  const seen=new Set(),files=new Set(),skip=new Map()
  for(const b of bills){
    if(!b.ready)continue
    let reason=''
    if(b.entryConflict){skip.set(b,'票号冲突，未入账');continue}
    if(seen.has(b.invoiceNo)||b.digest&&files.has(b.digest))reason='重复副本'
    else if(isCredit(b))reason='红字或已红冲'
    else if(b.work?.state==='已报销')reason='已报销'
    else if(!exportableRows(b).length)reason='无导出明细'
    if(reason)skip.set(b,reason)
    if(noOK(b.invoiceNo))seen.add(b.invoiceNo)
    if(b.digest)files.add(b.digest)
  }
  return skip
}
function reviewInvoices(bills, historyRows, expectedBuyer, period={}) {
  const prior=new Map(), byNumber=new Map(), byFile=new Map(), unique=new Map()
  const profiles=new Map(historyRows.map(r=>[r.invoiceNo,r.work||{}]))
  const now=new Date(), localDay=new Date(now-now.getTimezoneOffset()*60000).toISOString().slice(0,10)
  for(const r of historyRows){
    if(!r.prior)continue
    prior.set(r.invoiceNo,r)
    unique.set(r.invoiceNo,{issueDate:r.priorDay,sellerId:r.priorSeller,fen:r.priorFen,items:r.items})
  }
  for(const b of bills){
    const no=b.invoiceNo
    b.work=profiles.get(no)||{}
    if(noOK(no))byNumber.set(no,(byNumber.get(no)||0)+1)
    if(b.digest)byFile.set(b.digest,(byFile.get(b.digest)||0)+1)
    if(!b.entryConflict&&(byNumber.get(no)||0)<=1){
      unique.set(noOK(no)?no:b.digest||b,{issueDate:b.issueDate,sellerId:b.sellerId,fen:signedFen(b.total),items:billItems(b)})
    }
  }
  const groups=sellerDayTotals(unique.values())
  const matches=new Map(), purchaseDays=new Map()
  const dayIndex=s=>Date.parse(s)/86400000
  const goods=(seller,items)=>taxOK(seller)?(items||[]).filter(r=>r.name)
    .map(r=>tax(seller)+'|'+(r.productName||r.originalName||r.name).replace(/\s/g,'').toUpperCase()):[]
  function keys(seller,fen,items){
    return fen>0?goods(seller,items).map(key=>fen+'|'+key):[]
  }
  for(const [no,r] of unique){
    if(!noOK(no))continue
    if(validDate(r.issueDate)&&r.fen>0)for(const key of goods(r.sellerId,r.items)){
      if(!purchaseDays.has(key))purchaseDays.set(key,new Set())
      purchaseDays.get(key).add(dayIndex(r.issueDate))
    }
    for(const k of keys(r.sellerId,r.fen,r.items)){
      if(!matches.has(k))matches.set(k,new Set())
      matches.get(k).add(no)
    }
  }
  for(const b of bills){
    const flags=[], fields=new Set()
    const add=(field,reason)=>{fields.add(field);flags.push(reason)}
    if(b.entryConflict)add('invoiceNo',b.entryConflict)
    if(b.qrAmountConflict)add('total','二维码与票面合计不一致，请核对原件。')
    const no=b.invoiceNo, older=prior.get(no), group=groups.get(sellerDayKey(b.issueDate,b.sellerId))
    if(schoolRules.thresholdFen>0&&signedFen(b.total)>=schoolRules.thresholdFen)
      add('total','单张价税合计 '+yuan(cents(b.total))+' 元，达到或超过 '+yuan(schoolRules.thresholdFen)+' 元。〔课题组提醒〕')
    if(isCredit(b))add('total','红字、负数或已红冲发票，不进入材料单，请核对原票及退款。')
    if(!signedFen(b.total)||reconDiff(b)!==0||billItems(b).some(r=>!signedFen(r.amount)))
      add('total','金额不一致或缺失，请核对折扣、费用及明细。差额 '+yuan(reconDiff(b))+' 元。')
    if(!buyerNameOK(b.buyerName)){
      const label=schoolName||schoolBuyerAliases[0]||'本校抬头'
      const cite=schoolRules.builtinRules&&!globalThis.schoolInfo?.guide?'〔指南第4页〕':''
      add('buyerName','购买方名称'+(b.buyerName?'与'+label+'不符。':'缺失，请核对抬头。')+cite)
    }
    if(!validDate(b.issueDate))add('issueDate','开票日期缺失或无效，无法核对同日合计。')
    else{
      if(b.issueDate>localDay)add('issueDate','开票日期晚于今天。')
      if(period.start&&b.issueDate<period.start||period.end&&b.issueDate>period.end)
        add('issueDate','开票日期超出课题执行期 '+(period.start||'不限')+' 至 '+(period.end||'不限')+'。')
    }
    if(!taxOK(b.sellerId))add('sellerId','销售方税号缺失或格式异常，无法核对同日合计。')
    if(exceedsDailyLimit(group)){
      fields.add('sellerId')
      add('issueDate','同一销售方同日超额。'+b.issueDate+'，销售方税号 '+tax(b.sellerId)+'，按票号去重后共 '+group.count+' 张，含税合计 '+yuan(group.sum)+' 元。〔课题组提醒，单笔支付另核〕')
    }
    if(!tax(b.buyerId))add('buyerId','未识别到购买方税号，请对照原票补录。')
    else if(expectedBuyer&&tax(b.buyerId)!==tax(expectedBuyer)){
      add('buyerId','购买方税号 '+tax(b.buyerId)+' 与标准税号 '+tax(expectedBuyer)+' 不一致。')
    }
    const chemical=[...(b.chemicalNames||[]),...b.rows.flatMap(r=>[r.source,r.originalName,r.name])].find(s=>s&&/化学|化工/.test(s.replace(/\s/g,'')))
    if(chemical&&schoolRules.chemicalWarning)add('chemical','发票项目含化学或化工（'+chemical+'），请核对学校平台出入库单。〔课题组提醒〕')
    const risky=materialRows(b).filter(r=>r.suggested&&r.suggested!==defaultKind||/维修|餐饮|住宿|配送费|服务费|运费|加工费|测试费|检测费|化学|化工/.test(r.name))
    if(risky.length)add('kind','疑似非普通材料被列入材料单，请核实分类。'+risky.map(r=>r.name).join('、'))
    const similar=new Set(keys(b.sellerId,signedFen(b.total),billItems(b)).flatMap(k=>[...(matches.get(k)||[])]))
    const day=dayIndex(b.issueDate)
    b.nearby=noOK(no)&&signedFen(b.total)>0&&goods(b.sellerId,billItems(b)).some(key=>{
      const days=purchaseDays.get(key)
      return days?.has(day-1)||days?.has(day+1)
    })?'同一销售方在相邻日期开具了同名项目，请核实是否属于同一笔采购。':''
    similar.delete(no)
    if(similar.size&&noOK(no))add('invoiceNo','疑似重复报销，同销售方、同金额且商品相同，另有票号 '+[...similar].join('、')+'。')
    if(b.work.state==='已报销')add('invoiceNo','历史已报销'+(b.work.claim?'（报销单号 '+b.work.claim+'）':'')+'，不重复导出。')
    if(!noOK(no))add('invoiceNo','发票号码缺失或无效，未登记票号，无法按号码查重。')
    if(older)add('invoiceNo','重复票号 '+no+'，历史已录入 '+older.prior+' 次，上次录入于 '+older.priorTime.replace('T',' ')+'。')
    if(byNumber.get(no)>1)add('invoiceNo','本批重复票号 '+no+'，共出现 '+byNumber.get(no)+' 次。仅首份参与导出，请核对原件。')
    else if(byFile.get(b.digest)>1)add('invoiceNo','本批出现相同的发票文件，请核对是否重复录入。')
    b.defaults=period.defaults||{}
    b.guide=guideCheck(b,b.work,period.today||localDay)
    for(const msg of b.guide.red)add('guide',msg)
    if(b.work.state==='待提交'&&b.guide.missing.length)
      add('docs','已标为待提交，仍有 '+b.guide.missing.length+' 项手续或附件未核对。〔课题组提醒〕')
    const signature=JSON.stringify(flags)
    if(flags.length&&signature!==b.flagSignature){
      b.confirmed=false;b.checked=false
    }
    b.flagSignature=signature;b.red=flags;b.redFields=fields
  }
}
