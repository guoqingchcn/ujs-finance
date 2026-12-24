// The workspace stays mounted when navigating, so a batch or draft survives a visit to the ledger.
function go(view){
  toggleMenu(false)
  document.body.dataset.screen=view
  for(const key of ['home','materials','claims'])$(key+'View').hidden=view!==key
  for(const b of document.querySelectorAll('header [data-view]'))b.setAttribute('aria-current',b.dataset.view===view?'page':'false')
  message()
  if(view!=='materials')refreshPortal()
}
for(const b of document.querySelectorAll('[data-view]'))b.onclick=()=>go(b.dataset.view)
$('openLedger').onclick=()=>openLedger()
$('allReturns').onclick=()=>openLedger('已退回')
$('ledgerForm').onclick=()=>{$('historyDialog').close();go('claims')}
$('workImport').onclick=()=>{
  if(!confirm('切换到报销单登记页面？本窗口未保存的修改会丢失。'))return
  $('workDialog').close()
  $('historyDialog').close()
  go('claims')
  $('claimFile').click()
}
function element(tag,text,cls=''){
  const el=document.createElement(tag)
  el.className=cls
  if(text!==undefined)el.textContent=text
  return el
}
function action(text,fn,cls='link'){
  const b=element('button',text,cls)
  b.onclick=fn
  return b
}
function refreshPortal(){
  const stats=$('homeStats'),returns=$('returns'),grid=$('claimsGrid')
  stats.replaceChildren()
  for(const name of ['台账发票','待提交','已提交','已退回']){
    const filter=name==='台账发票'?'':name
    const btn=action('',()=>openLedger(filter),'')
    btn.append(element('span',name),element('b',records.filter(r=>!filter||r.work.state===filter).length,filter==='已退回'?'red':''))
    stats.append(btn)
  }
  returns.replaceChildren()
  const groups=new Map()
  for(const r of records){
    const w=r.work
    if(w.claim){
      if(!groups.has(w.claim))groups.set(w.claim,[])
      groups.get(w.claim).push(r)
    }
    if(w.state==='已退回'&&returns.childElementCount<3){
      const line=element('div',undefined,'recordLine')
      const reason=element('span',w.reason||'请核对退单意见')
      reason.title=reason.textContent
      line.append(action(w.claim||r.invoiceNo,()=>openWork(r)),reason,
        action('重新提交　→',()=>resubmit(w.claim||'',r.invoiceNo)))
      returns.append(line)
    }
  }
  if(!returns.childElementCount)returns.append(element('p','暂无退回发票。收到退单后，可在「报销单登记」中登记退回原因。','emptyNote'))
  grid.replaceChildren()
  for(const [no,group] of groups){
    const line=element('div',undefined,'recordLine')
    const states=[...new Set(group.map(r=>r.work.state))].join('、')
    const desc=element('span',group.length+' 张 · ¥ '+yuan(group.reduce((s,r)=>s+r.fen,0))+' · '+states)
    line.append(element('b',no),desc,action('更新状态',()=>manage(no,group)),action('重新提交',()=>resubmit(no)))
    grid.append(line)
  }
  if(!groups.size)grid.append(element('p','还没有登记过的报销单。导入校方报销单 PDF 或手动登记后，可在这里追踪进度与更新状态。','emptyNote'))
}
async function loadChanges(no){
  $('changeBox').open=false
  $('changes').textContent='正在读取…'
  $('changes').dataset.no=no
  try{
    const logs=await api('/changes',{invoiceNo:no})
    if($('changes').dataset.no!==no)return
    $('changes').replaceChildren(...logs.map(({stamp,before,after})=>{
      const label=w=>[w.claim,w.state].filter(Boolean).join(' · ')||'待整理'
      const entry=element('p',stamp.replace('T',' ')+'　'+label(before)+' → '+label(after))
      if(after.reason||after.note)entry.append(element('small',[after.reason,after.note].filter(Boolean).join(' / ')))
      return entry
    }))
    if(!logs.length)$('changes').textContent='暂无变更记录'
  }catch(e){$('changes').textContent=e.message}
}
async function deleteInvoice(r){
  if(busyImport()||dbPending||exporting)return alert('请先暂停并停止剩余导入，或等待当前操作完成。')
  if(!confirm('将发票 '+r.invoiceNo+' 的 '+r.times+' 次录入及登记信息移入回收站？本批同号发票会同时移除，原文件不受影响。'))return
  try{
    await nameSaves
    await api('/recycle',{action:'delete',invoiceNo:r.invoiceNo,times:r.times})
    bills=bills.filter(b=>b.invoiceNo!==r.invoiceNo)
    if(active?.invoiceNo===r.invoiceNo)show(bills.find(visible)||null)
    await updateDB()
    if(claimDraft)matchClaim()
  }catch(e){alert(e.message)}
}
async function trash(data={}){
  try{
    const rows=await api('/recycle',data)
    if(data.action){await updateDB();if(claimDraft)matchClaim()}
    $('trashRows').replaceChildren(...rows.map(r=>{
      const line=element('div',undefined,'recordLine')
      line.append(element('b',r.invoice),element('span',r.stamp.replace('T',' ')),action('恢复',()=>trash({action:'restore',id:r.id})))
      return line
    }))
    if(!rows.length)$('trashRows').textContent='回收站为空'
    if(!$('trashDialog').open)$('trashDialog').showModal()
  }catch(e){alert(e.message)}
}
$('openTrash').onclick=()=>trash()
$('closeTrash').onclick=()=>$('trashDialog').close()

let claimDraft=null, replacement='', pdfURL='', requestId=0
const claimFields=[['claim','流程单号'],['submitted','申请日期','date'],['project','课题名称'],['fund','经费编号'],['owner','项目负责人'],['handler','经办人（按报销人预填）'],['state','本机报销状态'],['reason','退回原因']]
for(const [key,title,type] of claimFields){
  const label=element('label',title)
  const input=element(key==='state'?'select':'input')
  if(key==='state')for(const s of ['已提交','已退回','待提交','已报销'])input.add(new Option(s))
  else input.type=type||'text'
  input.id='apply-'+key
  label.append(input)
  $('claimFields').append(label)
}
function claimMessage(value,warning=false){
  $('claimMessage').textContent=value
  $('claimMessage').className=warning?'red':''
}
function clearClaim(){
  requestId++
  if(pdfURL)URL.revokeObjectURL(pdfURL)
  pdfURL=''
  window._claimPdfFile=null
  claimDraft=null
  $('showForm').hidden=$('quickLookClaim').hidden=$('claimEditor').hidden=true
  if($('claimFilterBar'))$('claimFilterBar').hidden=true
  $('claimTitle').textContent=''
}
function resubmit(claim,invoice=''){
  if(!confirmIfDraft())return
  go('claims')
  clearClaim()
  replacement=claim
  $('claimsView').scrollTop=0
  claimMessage('原记录 '+(claim||invoice)+'。请选择修正后从校方系统下载的申请单，或点击“手动新建申请单”勾选发票重提。')
  $('claimFile').click()
}
function manage(no,group){
  if(!confirmIfDraft())return
  clearClaim()
  replacement=''
  const first=group[0].work
  const state=group.some(r=>r.work.state==='已退回')?'已提交':'已退回'
  const draft={...first,claim:no,state,reason:'',existing:true,rows:group.map(r=>({invoiceNo:r.invoiceNo,issueDate:r.issueDate,fen:r.fen}))}
  showClaim(draft,'更新已登记申请单')
  claimMessage('此处只变更所选发票的状态。需要修改单号或申请信息时，请重新导入 PDF 或手动新建申请单。')
}
function confirmIfDraft(){return !claimDraft||confirm('放弃当前未保存的申请单预览？')}
$('pickClaim').onclick=()=>$('claimFile').click()
$('manualClaim').onclick=async()=>{
  if(!confirmIfDraft())return
  clearClaim()
  const id=requestId
  claimMessage('正在读取本机台账…')
  await updateDB()
  if(id!==requestId)return
  if(!dbReady)return claimMessage('本机台账未同步，请稍后重试。',true)
  const eligible=records.filter(r=>noOK(r.invoiceNo)&&validDate(r.issueDate)&&r.fen>0&&!r.credit&&!['已报销','已红冲'].includes(r.work.state))
  if(!eligible.length)return claimMessage('本机台账暂无可关联的有效发票（已报销、已红冲、负数或缺少有效日期的发票不可批量登记）。请先导入或录入发票。',true)
  if($('claimLedgerFilter'))$('claimLedgerFilter').value=''
  if($('claimStateFilter'))$('claimStateFilter').value=''
  if($('claimOnlyUnclaimed'))$('claimOnlyUnclaimed').setAttribute('aria-pressed','false')
  const rows=eligible.map(r=>({
    invoiceNo:r.invoiceNo,issueDate:r.issueDate,fen:r.fen,ticket:r.ticket||'',
    sellerName:r.sellerName||r.sellerId||'',project:r.work.project||'',fund:r.work.fund||'',
    choice:false
  }))
  showClaim({
    claim:'',submitted:localISO(),project:$('project')?.value||'',fund:'',owner:'',handler:'',
    state:'已提交',reason:'',manual:true,rows
  },'手动新建申请单（从本机台账勾选）')
  claimMessage('请填写报销单号、申请日期等信息，并在下方筛选勾选要批量登记的发票。可与 PDF 导入一样记录变更日志与退单重提。')
}
$('showForm').onclick=()=>{if(pdfURL)window.open(pdfURL,'_blank','noopener')}
$('claimFile').onchange=async e=>{
  const file=e.target.files[0];e.target.value=''
  if(!file||!confirmIfDraft())return
  clearClaim()
  const id=requestId
  claimMessage('正在本机读取申请单…')
  try{
    const draft=await (await post('/application',file)).json()
    await updateDB()
    if(id!==requestId)return
    if(!dbReady)throw Error('本机台账未同步，请稍后重试。')
    pdfURL=URL.createObjectURL(file)
    window._claimPdfFile=file
    $('showForm').hidden=$('quickLookClaim').hidden=false
    showClaim({...draft,state:'已提交'},file.name)
    claimMessage('已识别 '+draft.rows.length+' 张发票，合计 ¥ '+yuan(draft.total)+'。请核实经办人和状态。审批通过不代表已经到账。')
  }catch(e){if(id===requestId)claimMessage(e.message,true)}
}
function showClaim(data,title){
  claimDraft=data
  $('claimEditor').hidden=false
  if($('claimFilterBar'))$('claimFilterBar').hidden=!data.manual
  $('claimTitle').textContent=title
  $('claimsView').scrollTop=0
  $('createClaim').checked=false
  for(const [k] of claimFields){
    const f=$('apply-'+k)
    f.value=data[k]||''
    f.disabled=!!data.existing&&!['state','reason'].includes(k)
  }
  matchClaim()
}
function claimRowVisible(row,r){
  if(!claimDraft?.manual)return true
  const q=($('claimLedgerFilter')?.value||'').trim().toUpperCase()
  const st=$('claimStateFilter')?.value||''
  const onlyUnclaimed=$('claimOnlyUnclaimed')?.getAttribute('aria-pressed')==='true'
  const prevState=r?.work?.state||'待整理', prevClaim=r?.work?.claim||''
  if(st&&prevState!==st)return false
  if(onlyUnclaimed&&prevClaim)return false
  if(!q)return true
  const hay=[row.invoiceNo,row.issueDate,row.sellerName,r?.sellerId,r?.sellerName,prevClaim,prevState,r?.work?.project,r?.work?.fund,r?.work?.handler].filter(Boolean).join(' ').toUpperCase()
  return hay.includes(q)
}
function matchClaim(){
  if(!claimDraft)return
  const state=$('apply-state').value
  $('apply-reason').parentElement.hidden=state!=='已退回'
  const known=new Map(records.map(r=>[r.invoiceNo,r]))
  const numbers=new Set(claimDraft.rows.map(r=>r.invoiceNo))
  const source=replacement||$('apply-claim').value.trim()
  const omitted=claimDraft.manual?[]:records.filter(r=>source&&r.work.claim===source&&!numbers.has(r.invoiceNo))
  let missing=0,blocked=0,changed=0,shownCount=0
  const frag=document.createDocumentFragment()
  for(const row of claimDraft.rows){
    const r=known.get(row.invoiceNo)
    const previous=r?.work.state||'待整理',previousClaim=r?.work.claim||''
    const mismatch=r&&(r.issueDate!==row.issueDate||r.fen!==row.fen)
    const protectedRow=r&&(r.credit||['已报销','已红冲'].includes(previous))
    const newClaim=r&&previousClaim&&previousClaim!==$('apply-claim').value.trim()
    const disabled=!!(protectedRow||mismatch||(!r&&(state!=='已提交'||!$('createClaim').checked||claimDraft.existing||claimDraft.manual)))
    if(!r)missing++
    if(newClaim)changed++
    if(mismatch||protectedRow)blocked++
    const visibleRow=claimRowVisible(row,r)
    Object.assign(row,{previous,previousClaim,exists:!!r,disabled,visibleRow})
    if(!visibleRow){
      row.pick=null
      continue
    }
    shownCount++
    const tr=element('tr'),pick=element('input')
    pick.type='checkbox';pick.setAttribute('aria-label','选择 '+row.invoiceNo)
    pick.disabled=disabled
    pick.checked=!disabled&&(row.choice??(!claimDraft.manual&&(!newClaim||previous==='已退回'||previousClaim===replacement)))
    row.choice=pick.checked
    pick.onchange=()=>{row.choice=pick.checked;updateSelection()}
    row.pick=pick
    tr.insertCell().append(pick)
    const extraInfo=claimDraft.manual&&r?(r.sellerName||r.sellerId||''):''
    const noCell=tr.insertCell()
    noCell.textContent=row.invoiceNo
    if(extraInfo){
      noCell.title=extraInfo
      const sub=element('small',' '+extraInfo)
      sub.style.display='block'
      noCell.append(sub)
    }
    for(const value of [row.issueDate,yuan(row.fen),r?(previousClaim||'—')+' / '+previous:'—'])tr.insertCell().textContent=value
    const result=tr.insertCell()
    result.textContent=mismatch?'日期或金额不符':protectedRow?'状态受保护':!r?'缺少原票':newClaim?'原单号不同':r.claimOnly?'已登记，待补原票':'已匹配'
    result.className=mismatch||protectedRow?'red':!r||newClaim||r.claimOnly?'warn':'good'
    frag.append(tr)
  }
  $('matchRows').replaceChildren(frag)
  $('matchStats').textContent=claimDraft.manual
    ?'台账可选 '+numbers.size+' 张 · 当前显示 '+shownCount+' 张'
    :'共 '+numbers.size+' 张 · 可匹配 '+(numbers.size-missing-blocked)+' 张 · 未入账 '+missing+' 张 · 不可更新 '+blocked+' 张'
  $('createLabel').hidden=claimDraft.existing||claimDraft.manual||state!=='已提交'||!missing
  $('matchWarning').textContent=[omitted.length?'原单中另有 '+omitted.length+' 张发票未出现在本次明细中，保留原状态。':'',changed&&!claimDraft.manual?'存在不同单号，确认前请核实关联。':'',missing?'未入账条目只登记票号、日期和金额，后续请导入原票。':''].filter(Boolean).join(' ')
  updateSelection()
}
function updateSelection(){
  const selected=claimDraft.rows.filter(r=>!r.disabled&&(r.pick?r.pick.checked:!!r.choice))
  const visibleSelectable=claimDraft.rows.filter(r=>r.visibleRow&&r.pick&&!r.pick.disabled)
  $('claimSelected').textContent='已选 '+selected.length+' 张 · ¥ '+yuan(selected.reduce((s,r)=>s+r.fen,0))
  $('saveClaim').disabled=!selected.length
  $('checkMatches').checked=!!visibleSelectable.length&&visibleSelectable.every(r=>r.pick.checked)
}
$('checkMatches').onchange=e=>{
  for(const r of claimDraft.rows)if(r.visibleRow&&r.pick&&!r.pick.disabled)r.choice=r.pick.checked=e.target.checked
  updateSelection()
}
if($('claimLedgerFilter'))$('claimLedgerFilter').oninput=matchClaim
if($('claimStateFilter'))$('claimStateFilter').onchange=matchClaim
if($('claimOnlyUnclaimed'))$('claimOnlyUnclaimed').onclick=()=>{
  const btn=$('claimOnlyUnclaimed')
  const next=btn.getAttribute('aria-pressed')!=='true'
  btn.setAttribute('aria-pressed',String(next))
  btn.classList.toggle('primary',next)
  matchClaim()
}
$('apply-state').onchange=$('apply-claim').onchange=$('createClaim').onchange=matchClaim
$('saveClaim').onclick=async()=>{
  if(busyImport()||dbPending||!dbReady)return alert('请先完成发票导入和台账同步。')
  const meta=Object.fromEntries(claimFields.map(([k])=>[k,$('apply-'+k).value.trim()]))
  const rows=claimDraft.rows.filter(r=>!r.disabled&&(r.pick?r.pick.checked:!!r.choice)).map(({pick,disabled,visibleRow,choice,sellerName,project,fund,...r})=>r)
  if(!meta.claim||(!meta.submitted&&!claimDraft.existing)||!rows.length)return alert('请填写单号、申请日期并选择发票。')
  if(meta.state==='已退回'&&!meta.reason)return alert('请填写退回原因。')
  const replace=rows.filter(r=>r.previousClaim&&r.previousClaim!==meta.claim)
  const prompt='确认将 '+rows.length+' 张发票在本机登记为“'+meta.state+'”？'+
   (replace.length?'其中 '+replace.length+' 张将转入新单号 '+meta.claim+'。':'')+
   (claimDraft.existing?'':'将按预览更新所选发票的申请信息。')+'未选中的发票保持原状态。'
  if(!confirm(prompt))return
  $('saveClaim').disabled=true
  try{
    const result=await api('/apply',{...meta,rows,statusOnly:!!claimDraft.existing,create:$('createClaim').checked,replace:!!replace.length})
    for(const b of bills)if(rows.some(r=>r.invoiceNo===b.invoiceNo))b.confirmed=b.checked=false
    clearClaim()
    replacement=''
    await updateDB()
    if(active)draw()
    claimMessage('已更新 '+result.updated+' 张，其中新增 '+result.created+' 张。内容相同未重复写入 '+result.unchanged+' 张。')
    $('claimsView').scrollTop=0
  }catch(e){alert(e.message);await updateDB();matchClaim()}
}
go('home')
