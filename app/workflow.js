// Persistent per-invoice workflow. The batch itself and PDF bytes remain transient.
if($('kindFilter')){
  for(const kind of expenseKinds)$('kindFilter').add(new Option(kind))
  $('kindFilter').add(new Option('待补原票'))
  $('kindFilter').onchange=drawHistory
}
for(const state of states)$('stateFilter').add(new Option(state))
$('stateFilter').onchange=$('monthFilter').onchange=drawHistory
for(const field of ['startDay','endDay','dateIn','dateOut'])$(field).onchange=queue
const workFields=[
  ['state','报销状态','select'],['project','课题名称'],['owner','项目负责人'],
  ['handler','经办人'],['payer','垫付人'],['paid','实际支付（元）'],['claim','报销单号'],
  ['submitted','提交日期','date'],['received','到账日期','date'],['reason','退回原因'],['note','处理意见']
]
// Editing a draft must not change the ledger or the batch until Save.
const sharedFields=[
  ['fund','经费编号'],['channel','经费类型',fundingOptions],
  ['purchase','采购方式',purchaseOptions],['payment','结算方式',paymentOptions],

]
function guideField(parent,prefix,[key,title,options],values,changed){
  const label=document.createElement('label'), menu=Array.isArray(options)
  const field=document.createElement(menu?'select':'input')
  field.id=prefix+'-'+key
  if(menu){
    field.add(new Option('待确认',''))
    for(const opt of options)field.add(new Option(opt))
  }else if(options==='date')field.type='date'
  else if(options==='money'||options==='count'){
    field.inputMode=options==='money'?'decimal':'numeric'
    field.dataset.format=options
    field.maxLength=13
  }else field.maxLength=100
  field.value=values[key]||''
  field.oninput=()=>{
    values[key]=field.value.trim()
    changed(key)
  }
  label.append(title,field)
  parent.append(label)
}
const batch={}
function batchDefaults(){
  return Object.fromEntries(Object.entries(batch).filter(([,value])=>value))
}
function batchChanged(){
  $('settingsBtn').title=Object.values(batchDefaults()).join(' · ')||'课题、日期、税号和报销条件'
  queue()
}
for(const spec of sharedFields)guideField($('batchFields'),'batch',spec,batch,batchChanged)
$('resetBatch').onclick=()=>{
  for(const [key] of sharedFields){$('batch-'+key).value='';delete batch[key]}
  batchChanged()
}
function renderGuide(parent,policy,showRed=true){
  parent.replaceChildren()
  function line(value,style=''){
    const div=document.createElement('div')
    div.className=style
    guideReference(div,value)
    parent.append(div)
  }
  const label=policy.channel||'经费待确认'
  line('指南核对 · '+label+(policy.deadline?'　'+policy.deadline:''),policy.overdue?'red':policy.dueSoon?'warn':'')
  if(showRed)for(const msg of policy.red)line(msg,'red')
  for(const msg of policy.tips)line(msg,'warn')
  for(const msg of policy.extra)line('组内提示 · '+msg)
}
function guideFields(b,w,changed){
  const parent=$('guideFields')
  parent.replaceChildren()
  const kinds=kindsOf(b,w), has=(...names)=>names.some(k=>kinds.includes(k))
  const fields=sharedFields.filter(([key])=>{
    if(key==='purchase')return has(...procurementKinds)

    return true
  })
  const yn=['是','否']
  fields.push(['ticket','票据类型',['电子发票','纸质普通发票','纸质增值税专票','纸票遗失','外文票据','交通客票']],
    ['cost','单笔业务金额（元）','money'],['singlePay','单笔支付金额（元）','money'])
  if(has('仪器设备'))fields.push(['equipment','设备类型',['国产设备','进口设备','退税设备']])
  if(has('图书'))fields.push(['books','图书用途',['一般购书','集中政治学习宣传']])
  if(has('论文发表','出版'))fields.push(['social','在研国家社科项目',yn])
  if(has('论文发表'))fields.push(['language','论文语种',['中文','外文']],['firstAuthor','项目负责人为第一作者',yn])
  if(has('住宿'))fields.push(['nights','住宿发票天数',['已列明','未列明']])
  if(has('差旅交通')){
    fields.push(['traffic','同一时段市内交通',['包干补助','凭票实报','同时申领']])
    if(billItems(b).some(r=>/租车|车辆租赁/.test(r.source||r.name)&&!/出租车/.test(r.source||r.name)))
      fields.push(['rental','租车类型',['校内租车','校外租车']])
  }
  if(has(...travelKinds,'餐饮','会议','培训'))fields.push(['eventEnd',has(...travelKinds)?'归校日期':'活动或用餐结束日','date'])
  if(has('餐饮')){
    fields.push(['meal','餐费用途',mealOptions],['diners','本次总用餐人数','count'],['mealCost','本次用餐总额（元）','money'])
    if(w.meal==='外宾接待')fields.push(['guestMeal','外宾宴请规格',Object.keys(guestLimits)])
    if(/公务接待|业务接待/.test(w.meal||''))fields.push(['guests','接待对象人数','count'],['companions','陪同人数','count'])
    if(w.channel==='横向科研'&&/业务接待|工作简餐/.test(w.meal||''))fields.push(['budget','直接费用预算（元）','money'],['used','含本次累计接待费（元）','money'])
  }
  if(has('会议','培训'))fields.push(['participants','代表或参训人数','count'],['staff','工作人员人数','count'],['days','天数','count'],
    ['lodging','是否安排住宿',yn],['catering','是否安排就餐',yn],['quota','定额内总支出（元）','money'],['food','其中伙食支出（元）','money'])
  for(const spec of fields)guideField(parent,'work',spec,w,changed)
}
function openWork(b){
  const no=b.invoiceNo
  const draft=structuredClone(guideWork(b,b.work||{}))
  draft.kinds??={}
  draft.docs??={}
  draft.project??=$('project').value
  $('workNo').textContent=no+'　'+(b.sellerName||b.sellerId||'')
  $('workError').textContent=''
  loadChanges(no)
  $('workFields').replaceChildren()
  $('workKinds').replaceChildren()
  const inputs={}
  for(const [key,title,type] of workFields){
    const label=document.createElement('label')
    const field=inputs[key]=document.createElement(type==='select'?'select':'input')
    if(type==='select')for(const s of states)field.add(new Option(s))
    else {field.type=type||'text';field.maxLength=500}
    field.id='work-'+key
    field.value=draft[key]||(key==='state'?states[0]:'')
    field.oninput=()=>{draft[key]=field.value.trim();previewGuide()}
    label.append(title,field)
    $('workFields').append(label)
  }
  function previewGuide(){
    const policy=guideCheck(b,draft)
    renderGuide($('draftGuide'),policy)
    return policy
  }
  function docs(key){
    if(!key||key==='meal'||key==='channel')guideFields(b,draft,docs)
    $('workDocs').replaceChildren()
    for(const key of previewGuide().docs){
      const line=document.createElement('div'), label=document.createElement('label'), check=document.createElement('input')
      line.className='docLine'
      const file=document.createElement('input'), name=document.createElement('small')
      check.type='checkbox'
      check.checked=!!draft.docs[key]
      check.setAttribute('aria-label',key)
      file.type='file'
      file.multiple=true
      file.setAttribute('aria-label','登记文件名 '+key)
      name.textContent=typeof draft.docs[key]==='string'?draft.docs[key]:''
      check.onchange=()=>{
        if(!check.checked){file.value='';name.textContent=''}
        draft.docs[key]=check.checked
        previewGuide()
      }
      file.onchange=()=>{
        if(!file.files.length)return
        draft.docs[key]=name.textContent=[...file.files].map(f=>f.name).join('、')
        check.checked=true
        previewGuide()
      }
      label.append(check,key)
      line.append(label,file,name)
      $('workDocs').append(line)
    }
  }
  for(const r of billItems(b)){
    const line=document.createElement('label'), select=document.createElement('select')
    for(const k of expenseKinds)select.add(new Option(k))
    select.value=kindOf(r,draft)
    select.disabled=r.suggested==='运费配送'&&['配送服务费','配送费'].includes(r.name)
    select.onchange=()=>{draft.kinds[r.slot]=select.value;docs()}
    line.append(r.name||'未识别项目',select)
    $('workKinds').append(line)
  }
  if(!billItems(b).length)$('workKinds').textContent='旧台账没有商品信息，请重新导入原票补齐分类。'
  docs()
  $('saveWork').onclick=async()=>{
    for(const k in inputs)draft[k]=inputs[k].value.trim()
    for(const field of $('guideFields').querySelectorAll('[data-format]')){
      const val=field.value.trim()
      const integer=field.dataset.format==='count'
      const zeroAllowed=['work-staff','work-companions','work-food','work-used','work-quota'].includes(field.id)
      if(val&&(!(integer?/^\d{1,7}$/:/^\d{1,10}(\.\d{1,2})?$/).test(val)||!zeroAllowed&&Number(val)===0)){
        field.focus()
        return $('workError').textContent='请核对'+field.parentElement.firstChild.textContent+'，'+(integer?'填写整数。':'最多两位小数。')
      }
    }
    if(draft.paid&&!/^\d{1,10}(\.\d{1,2})?$/.test(draft.paid))return $('workError').textContent='请核对实付金额，最多两位小数。'
    if(draft.state==='已退回'&&!draft.reason)return $('workError').textContent='请填写退回原因。'
    if(draft.received&&draft.submitted&&draft.received<draft.submitted)return $('workError').textContent='到账日期早于提交日期。'
    $('saveWork').disabled=true
    try{
      await api('/workflow',{invoiceNo:no,entry:b.entry,work:draft})
      const changed=JSON.stringify(b.work?.kinds||{})!==JSON.stringify(draft.kinds)||b.work?.state!==draft.state
      if(changed)for(const bill of bills)if(bill.invoiceNo===no)bill.checked=bill.confirmed=false
      await updateDB()
      if(!dbReady)throw Error('已写入，请重试同步台账。')
      $('workDialog').close()
      if(active)draw()
    }catch(e){$('workError').textContent=e.message}
    finally{$('saveWork').disabled=false}
  }
  $('workDialog').showModal()
  for(const pane of $('workDialog').querySelectorAll('.workPanes,.pane'))pane.scrollTop=0
}
$('cancelWork').onclick=()=>$('workDialog').close()
$('workBtn').onclick=()=>openWork(active)

function auditPlan(){
  const skip=exclusions(bills), included=bills.filter(b=>b.ready&&!skip.has(b))
  const pending=included.filter(b=>!b.confirmed)
  let block=''
  if(busyImport()||dbPending||!dbReady||exporting)block='正在处理，请稍候。'
  else if(!$('saveBuyer').hidden)block='请先保存标准税号。'
  else if($('endDay').value&&$('endDay').value<$('startDay').value)block='请核对课题起止日期。'
  else if(!$('dateIn').value||!$('dateOut').value||$('dateOut').value<$('dateIn').value)block='请核对出入库日期。'
  else if(!included.length)block='本批没有可导出的明细。'
  else if(included.some(b=>!noOK(b.invoiceNo)))block='请先补录拟导出发票的有效票号。'
  else if(pending.length)block='还有 '+pending.length+' 份发票待复核，请点击下方对应发票。'
  return {skip,included,block}
}
function drawAudit(){
  const {skip,included,block}=auditPlan()
  const copies=bills.filter(b=>skip.get(b)==='重复副本')
  const uniqueNos=new Set(bills.map(b=>b.invoiceNo).filter(noOK))
  const sum=rows=>yuan(rows.reduce((s,b)=>s+signedFen(b.total),0))
  const missing=new Set(bills.filter(b=>missingDocs(b).length&&skip.get(b)!=='重复副本'))
  const red=bills.filter(b=>b.red.length)
  const guideRed=new Set(bills.filter(b=>b.guide.red.length||b.redFields.has('buyerName')))
  const deadlines=new Set(bills.filter(b=>b.guide.overdue||b.guide.dueSoon))
  const exportTotal=included.reduce((s,b)=>s+exportableSum(b),0)
  const nonMatBills=included.filter(b=>nonMaterialRows(b).length)
  $('auditStats').textContent='共 '+bills.length+' 份 · '+uniqueNos.size+' 个有效票号 · 重复副本 '+copies.length+' 份（¥ '+sum(copies)+'） · 标红 '+red.length+' 份 · 附件待核对 '+missing.size+' 份（不含副本） · 拟导出 '+included.length+' 份（¥ '+yuan(exportTotal)+'）'
  $('auditStats').append(' · 指南标红 '+guideRed.size+' 份 · 临期或超期 '+deadlines.size+' 份')
  const warnBox=$('auditNonMatWarn')
  if(warnBox){
    warnBox.hidden=!nonMatBills.length
    if(nonMatBills.length){
      warnBox.replaceChildren()
      const head=document.createElement('strong')
      head.textContent='注意：以下 '+nonMatBills.length+' 份包含非普通材料，已纳入本次出入库单导出（不禁止），请按本校规定单独核对处理：'
      const ul=document.createElement('ul')
      for(const b of nonMatBills){
        const rows=nonMaterialRows(b)
        const kinds=[...new Set(rows.map(r=>kindOf(r,b.work)))].join('、')
        const names=rows.map(r=>r.name).filter(Boolean).join('、')
        const li=document.createElement('li')
        li.textContent=(b.invoiceNo||fileLabel(b))+' · '+(names||'非普通材料')+'（'+kinds+' · ¥ '+yuan(exportableSum(b))+'）'
        ul.append(li)
      }
      warnBox.append(head,ul)
    }
  }
  $('auditStatus').textContent=block||'将导出 '+included.length+' 份明细，合计 ¥ '+yuan(exportTotal)+(nonMatBills.length?'（含 '+nonMatBills.length+' 份非普通材料，请核对）':'')
  $('auditStatus').classList.toggle('batchWarnCell',!block&&nonMatBills.length>0)
  $('download').disabled=!!block
  const frag=document.createDocumentFragment()
  const auditList=[]
  bills.forEach((b,i)=>{
    const excluded=skip.get(b), pending=!excluded&&!b.confirmed
    const filter=$('auditFilter').value
    if(filter==='指南标红'&&!guideRed.has(b)||filter==='临期或超期'&&!deadlines.has(b))return
    if(filter==='标红'&&!b.red.length||filter==='待复核'&&!pending||filter==='缺附件'&&!missing.has(b)||filter==='不导出'&&!excluded)return
    const auditIndex=auditList.length
    auditList.push(b)
    const btn=document.createElement('button'),title=document.createElement('b')
    btn.dataset.auditIndex=String(auditIndex)
    title.textContent=(i+1)+'. '+fileLabel(b)+'　'+(excluded?'不导出 · '+excluded:pending?'待复核':'拟导出 ¥ '+yuan(exportableSum(b)))
    const hasNonMat=!excluded&&nonMaterialRows(b).length>0
    btn.className=b.red.length||hasNonMat?'risk':pending||missing.has(b)?'attention':'clear'
    btn.append(title)
    function line(text,cls=''){
      const el=document.createElement('span');el.textContent=text;el.className=cls;btn.append(el)
    }
    line((b.work.state||states[0])+' · '+kindsOf(b).join('、')+(feeTotal(b)?' · 配送费 ¥ '+yuan(feeTotal(b))+' 已排除':''))
    if(hasNonMat){
      const rows=nonMaterialRows(b)
      const kinds=[...new Set(rows.map(r=>kindOf(r,b.work)))].join('、')
      line('非普通材料（'+kinds+'）：'+rows.map(r=>r.name).filter(Boolean).join('、')+' — 已纳入本次导出，请按规定复核','red bold')
    }
    for(const reason of b.red)line(reason,'red')
    if(b.guide.deadline)line(b.guide.deadline,b.guide.overdue?'red':b.guide.dueSoon?'warn':'')
    for(const msg of b.guide.tips)line(msg,'warn')
    for(const msg of b.guide.extra)line('组内提示 · '+msg)
    if(b.nearby)line(b.nearby,'warn')
    if(missing.has(b))line('附件待核对　'+missingDocs(b).join('、'),'warn')
    if(b.work.paid&&cents(b.work.paid)!==signedFen(b.total))line('实付金额与票面合计不同，请核对退款或垫付。','warn')
    if(b.work.reason&&b.work.state==='已退回')line('退回原因　'+b.work.reason,'warn')
    if(b.work.note)line('处理意见　'+b.work.note)
    btn.onclick=()=>{
      $('auditDialog').close()
      $('filter').checked=$('redFilter').checked=false
      show(b)
    }
    frag.append(btn)
  })
  window._auditBills=auditList
  $('auditRows').replaceChildren(frag.childNodes.length?frag:'没有匹配的发票。')
}
$('auditFilter').onchange=()=>{drawAudit();$('auditRows').scrollTop=0}
$('export').onclick=async()=>{
  await updateDB()
  if(!dbReady||busyImport()||!bills.length)return
  $('auditFilter').value=''
  drawAudit()
  $('auditDialog').showModal()
  $('auditRows').scrollTop=0
  $('auditRows').querySelector('button')?.focus({preventScroll:true})
}
$('closeAudit').onclick=()=>$('auditDialog').close()
