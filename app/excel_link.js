// Excel synchronization (supports legacy .xlsm and generic .xlsx/.xlsm with column mapping).
let excelState={}, excelStamp='', excelTimer, excelBusy=false
const MAP_FIELDS=[
  ['date','日期列（可选）'],
  ['amount','支出 / 金额列（必填）'],
  ['note','备注列（必填，用于写入票号标记）'],
  ['status','发票状态列（可选，留空自动追加到表尾）'],
  ['reimbursable','是否报销列（可选）'],
  ['category','类别列（可选）'],
  ['person','人员列（可选）'],
  ['fund','经费号列（可选）'],
  ['project','项目 / 课题列（可选）']
]
function excelNote(text,bad=false){
  $('excelStatus').textContent=text
  $('excelStatus').classList.toggle('red',bad)
  $('excelHome').textContent=bad?'清单待同步':excelState.enabled?'清单已关联':'关联 Excel 清单'
  $('excelHome').classList.toggle('red',bad)
  $('excelHome').title=text
}
function queueExcel(delay){
  clearTimeout(excelTimer)
  excelTimer=setTimeout(()=>{
    excelTimer=null
    excelAction('auto')
  },delay)
}
function scheduleExcel(){
  const stamp=JSON.stringify(records.map(r=>[r.invoiceNo,r.lastSeen,r.times,r.issueDate,r.fen,r.sellerName,r.work.claim,r.work.state,r.claimOnly,r.credit,r.items?.map(i=>i.name)]))
  if(excelStamp===stamp)return
  excelStamp=stamp
  queueExcel(550)
}
function renderMappingUI(data){
  const box=$('excelMappingBox')
  if(!box)return
  const sheets=data.sheets||[]
  const show=!!data.path&&!data.enabled&&(data.needsMapping||box.dataset.editing==='1')
  box.hidden=!show
  if($('excelEditMap'))$('excelEditMap').hidden=!data.path||data.enabled||!sheets.length||show
  if(!show)return
  const sel=$('excelMapSheet')
  sel.replaceChildren()
  for(const s of sheets)sel.add(new Option(s.name+(s.legacy?'（原版模板）':''),s.name))
  const activeName=data.mapping?.sheet||sheets[0]?.name||''
  if(activeName)sel.value=activeName
  function drawCols(){
    const sheet=sheets.find(s=>s.name===sel.value)||sheets[0]
    if(!sheet)return
    const saved=data.mapping?.sheet===sheet.name?data.mapping:null
    $('excelMapHeaderRow').value=String(saved?.headerRow??sheet.headerRow??1)
    const grid=$('excelMapCols')
    grid.replaceChildren()
    const colEntries=Object.entries(sheet.headers||{})
    const suggested=saved?.cols||sheet.suggested||{}
    for(const [key,title] of MAP_FIELDS){
      const label=document.createElement('label')
      label.textContent=title
      const input=document.createElement('select')
      input.id='xlmap-'+key
      input.add(new Option(key==='amount'||key==='note'?'请选择列':'不映射 / 自动',''))
      const seen=new Set()
      for(const [col,text] of colEntries){
        seen.add(col)
        input.add(new Option(col+' 列 · '+text,col))
      }
      // Offer extra letter columns for status column or headers beyond detected cells.
      for(const col of ['A','B','C','D','E','F','G','H','I','J','K','L','M','N','O','P']){
        if(!seen.has(col))input.add(new Option(col+' 列',col))
      }
      if(suggested[key]&&![...input.options].some(o=>o.value===suggested[key])){
        input.add(new Option(suggested[key]+' 列',suggested[key]))
      }
      input.value=suggested[key]||''
      label.append(input)
      grid.append(label)
    }
  }
  sel.onchange=drawCols
  drawCols()
}
function drawExcel(data){
  const rows=data.lines||[]
  const byNo=new Map(records.map(r=>[r.invoiceNo,r]))
  $('excelPath').textContent=data.path||'请选择本机的课题组报销清单（支持 .xlsx 与 .xlsm），或一键生成空白通用清单'
  $('excelEnable').hidden=!data.path||data.enabled||!!data.needsMapping
  $('excelOff').hidden=!data.path
  $('excelSync').hidden=!data.enabled
  $('excelPick').hidden=!!data.enabled
  if($('excelCreateBlank'))$('excelCreateBlank').hidden=!!data.enabled
  $('excelTable').hidden=!rows.length
  $('excelSave').hidden=!data.enabled||!rows.length
  $('excelSave').disabled=true
  $('excelEnable').disabled=!!data.removed
  renderMappingUI(data)
  const mapInfo=data.mapping?`工作表：${data.mapping.sheet}（第 ${data.mapping.headerRow} 行表头）　·　`:''
  $('excelSummary').textContent=!data.path||data.needsMapping?'':mapInfo+data.count+' 张不同票号　·　已收票 '+data.received+' 张　·　关联支出 '+data.linked+' 笔　·　待选 '+rows.filter(r=>r.choices.length).length+' 笔'
  const body=$('excelRows')
  body.replaceChildren()
  const picks=[]
  function validate(){
    const selected=picks.filter(s=>s.value)
    const numbers=selected.map(s=>s.value).filter(n=>n!=='unlink')
    for(const s of picks)for(const o of s.options)
      o.disabled=!!o.value&&o.value!=='unlink'&&o.value!==s.value&&numbers.includes(o.value)
    $('excelSave').disabled=!selected.length||new Set(numbers).size!==numbers.length
  }
  function description(no){
    const r=byNo.get(no)
    return r?[no,r.issueDate,r.sellerName||r.sellerId,r.items?.map(i=>i.name).join('、'),r.work.state].filter(Boolean).join(' · '):no
  }
  for(const row of rows){
    const tr=body.insertRow()
    const detail=[row.person,row.category,row.fund,row.project,row.note].filter(Boolean).join(' · ')
    for(const text of [row.index,row.day||'—',yuan(row.fen),detail||'—',row.status])tr.insertCell().textContent=text
    const cell=tr.insertCell()
    if(row.no)cell.append(element('div',description(row.no)))
    if(row.reason)cell.append(element('div',row.reason,'red'))
    if(!row.no&&!row.reason&&!row.choices.length)cell.textContent='暂无同额可选原票'
    if(!data.enabled||(!row.choices.length&&!row.tagged))continue
    const s=element('select')
    s.setAttribute('aria-label','第 '+row.index+' 行关联票号')
    s.dataset.index=row.index
    s.add(new Option(row.tagged?'保留当前关联':row.choices.length+' 张同额候选，请选择',''))
    if(row.tagged)s.add(new Option('取消关联，暂停本行自动配对','unlink'))
    for(const no of row.choices)s.add(new Option(description(no),no))
    s.onchange=()=>{s.title=s.selectedOptions[0].text;validate()}
    picks.push(s)
    cell.append(s)
  }
}
async function excelAction(action,selection,extra={}){
  if(excelBusy||busyImport()||dbPending){
    if(action==='auto'){
      queueExcel(1200)
    }else alert('请等待导入或同步完成。')
    return
  }
  excelBusy=true
  const dlg=$('excelDialog')
  if(action!=='auto')excelNote(action==='pick'?'请在本机窗口选择工作簿…':action==='create_blank'?'请选择新空白清单的保存位置…':'正在核对清单…')
  try{
    const data=await api('/excel',{action,version:excelState.version,selection,...extra})
    if(data.cancelled){excelNote('已取消操作。');return}
    if(action==='auto'&&dlg.open){
      if(data.written)excelNote('台账已同步，请刷新后再配对。')
      return
    }
    if($('excelMappingBox')&&action!=='configure')$('excelMappingBox').dataset.editing='0'
    if($('excelMappingBox')&&action==='configure')$('excelMappingBox').dataset.editing='0'
    excelState=data
    if(action!=='auto')drawExcel(data)
    if(data.needsMapping){
      excelNote('检测到通用工作簿，请先确认下方工作表与列映射并保存。')
      return
    }
    if(data.removed&&!data.enabled){
      excelNote('跟踪页含其他票号，请先将旧页改名保留，再刷新。',true)
      return
    }
    if(!data.enabled){
      excelNote(data.path?'当前为预览，启用后写入此文件。':'未启用自动同步。')
      return
    }
    const state=data.changed?'清单有待写入的变化，请点“立即同步”。':
      data.written?'已写入清单，原文件已备份。':'清单与台账一致，无需重写。'
    const hint=data.lines?.length===0&&data.count?'暂无支出，请先在 Excel 录入支出并保存关闭，再点“立即同步”。':''
    excelNote(state+hint,!!data.changed)
  }catch(e){
    excelNote(e.message,true)
    $('excelOff').hidden=false
    $('excelPick').hidden=false
    $('excelSave').disabled=true
    if(action==='auto')message('Excel 清单未同步，发票仍保存在本机。'+e.message)
  }finally{excelBusy=false}
}
async function openExcel(){
  if(busyImport()||dbPending||excelBusy)return alert('请等待导入或同步完成。')
  // Flush a queued automatic write before presenting the matching controls.
  const pending=!!excelTimer
  clearTimeout(excelTimer)
  excelTimer=null
  await updateDB()
  if(!dbReady){excelStamp='';return}
  const flush=pending||!!excelTimer
  clearTimeout(excelTimer)
  excelTimer=null
  $('excelDialog').showModal()
  drawExcel({})
  await excelAction(flush?'sync':'preview')
}
$('excelHome').onclick=$('excelLedger').onclick=openExcel
$('excelClose').onclick=()=>$('excelDialog').close()
$('excelRefresh').onclick=()=>excelAction('preview')
$('excelPick').onclick=()=>excelAction('pick')
if($('excelCreateBlank'))$('excelCreateBlank').onclick=()=>excelAction('create_blank')
if($('excelEditMap'))$('excelEditMap').onclick=()=>{
  $('excelMappingBox').dataset.editing='1'
  renderMappingUI(excelState)
}
if($('excelApplyMap'))$('excelApplyMap').onclick=()=>{
  const sheet=$('excelMapSheet').value
  const headerRow=Number($('excelMapHeaderRow').value||1)
  const cols={}
  for(const [key] of MAP_FIELDS){
    const val=$('xlmap-'+key)?.value||''
    if(val)cols[key]=val
  }
  const sheetObj=(excelState.sheets||[]).find(s=>s.name===sheet)
  const legacy=!!(sheetObj?.legacy&&headerRow===5&&cols.amount==='C'&&cols.note==='E')
  excelAction('configure',undefined,{mapping:{sheet,headerRow,legacy,cols}})
}
$('excelEnable').onclick=()=>{
  if(confirm('确认将本机台账的 '+excelState.count+' 张发票同步到此清单，并在今后导入或更改状态时自动更新？请确认文件的共享范围。'))excelAction('enable')
}
$('excelSync').onclick=()=>excelAction('sync')
$('excelOff').onclick=()=>{
  if(confirm('断开关联后，清单保留现有内容，停止自动更新。'))excelAction('off')
}
$('excelSave').onclick=()=>{
  const changes={}
  for(const s of $('excelRows').querySelectorAll('select'))if(s.value)changes[s.dataset.index]=s.value==='unlink'?'':s.value
  if(confirm('确认更新 '+Object.keys(changes).length+' 行的票号关联？请核对金额、销售方、日期和备注。'))excelAction('match',changes)
}
